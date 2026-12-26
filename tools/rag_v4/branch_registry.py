"""Resolve branch status from the existing registry and captured canonical pages.

The current ``branches`` collection denotes operating branches unless a record
explicitly says otherwise. Upcoming/historical records are never promoted by
the passage of an opening date. This module does not change business hours.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
from pathlib import Path
from urllib.parse import unquote, urlsplit


def canonical(value):
    p = urlsplit(value or "")
    return "https://" + p.netloc.lower().removeprefix("www.") + unquote(p.path).rstrip("/") + "/"


def date_value(value):
    if not isinstance(value, str):
        return None
    try:
        return dt.date.fromisoformat(value[:10])
    except ValueError:
        return None


def default_registry_path():
    root = Path(os.environ.get("YESVISA_REPO_DIR", Path(__file__).resolve().parents[2]))
    return Path(os.environ.get("YESVISA_BRANCH_REGISTRY", root / "datasets/knowledge.json"))


class BranchRegistry:
    def __init__(self, path=None):
        self.path = Path(path) if path else default_registry_path()
        raw = self.path.read_bytes()
        self.sha256 = hashlib.sha256(raw).hexdigest()
        self.data = json.loads(raw)
        self.records, self.by_url, self.announcements = {}, {}, {}
        self.current_ids = set()
        self.as_of = (self.data.get("branch_directory_status") or {}).get("as_of")
        for collection in ("branches", "upcoming_branches"):
            for record in self.data.get(collection, []):
                ident = record.get("id")
                url = canonical(record.get("canonical_url") or record.get("source_url"))
                if not ident or not url.startswith("https://yesvisa.org/chain-store/") or canonical(ident) != url:
                    raise ValueError("Branch registry needs existing IDs and official canonical URLs")
                if ident in self.records or url in self.by_url:
                    raise ValueError("Duplicate branch ID or canonical URL in registry")
                self.records[ident], self.by_url[url] = record, ident
                if collection == "branches":
                    self.current_ids.add(ident)
                if record.get("announcement_url"):
                    self.announcements[canonical(record["announcement_url"])] = ident
        if not self.current_ids:
            raise ValueError("Current branch registry is empty")

    def status(self, ident):
        record = self.records[ident]
        status_keys = ("status", "operating_status", "branch_status", "lifecycle_status")
        if any(k in record and record[k] is not None and not isinstance(record[k], str) for k in status_keys):
            return "unverified"
        states = [record[k].strip().lower() for k in status_keys if isinstance(record.get(k), str)]
        negative = [s for s in states if s not in {"operating", "operational", "open", "active"}]
        if negative:
            return "planned" if negative[0] in {"planned", "coming_soon", "pending"} else negative[0]
        if any(record.get(k) is False for k in ("eligible_for_routing", "eligible_for_current_service_recommendations", "is_current")):
            return "unverified"
        if record.get("record_type") == "historical_snapshot":
            return "historical"
        return "operating" if ident in self.current_ids else "planned"

    @property
    def operating_ids(self):
        return {ident for ident in self.records if self.status(ident) == "operating"}

    def branch_id(self, url):
        normalized = canonical(url)
        # The existing English branch URL is a source alias, never a new entity ID.
        normalized = normalized.replace("https://yesvisa.org/en/chain-store/", "https://yesvisa.org/chain-store/", 1)
        return self.by_url.get(normalized)

    def source_checks(self, ident, row):
        record = self.records[ident]
        url = row.get("canonical_url") or row.get("final_url") or row.get("source_url")
        final = row.get("final_url") or row.get("source_url")
        failures = []
        if self.branch_id(url) != ident or canonical(url) != canonical(final):
            failures.append("branch_canonical_mismatch")
        if row.get("http_status") != 200 or not row.get("complete") or not row.get("body_extracted"):
            failures.append("branch_source_incomplete")
        robots = row.get("robots") or []
        robots = [robots] if isinstance(robots, str) else robots
        robots = " ".join(robots + [row.get("response_headers", {}).get("X-Robots-Tag", "")])
        if "noindex" in robots.lower():
            failures.append("branch_source_noindex")
        captured = date_value(row.get("requested_at"))
        verified = date_value(record.get("last_verified") or record.get("hours_verified_on") or self.as_of)
        if captured is None or (verified is not None and captured < verified):
            failures.append("branch_source_before_status_verification")
        if row.get("is_current") is False or row.get("record_type") == "historical_snapshot":
            failures.append("branch_source_historical")
        if any(row.get(k) is False for k in ("eligible_for_routing", "eligible_for_current_service_recommendations")):
            failures.append("branch_source_routing_disabled")
        for key in ("operating_status", "branch_status", "lifecycle_status"):
            if key in row and row[key] not in ("operating", "operational", "open", "active", "published", None):
                failures.append("branch_source_status_not_operating")
                break
        return failures

    def page_policy(self, row, is_post=False):
        url = row.get("canonical_url") or row.get("final_url") or row.get("source_url")
        normalized = canonical(url)
        ident = self.branch_id(url)
        if normalized in self.announcements:
            return {"branch_id": self.announcements[normalized], "operating_status": "historical_reference", "eligible_for_routing": False, "historical_reference": True, "exclude_reasons": []}
        path = urlsplit(normalized).path
        is_branch_page = path.rstrip("/").count("/") == (3 if path.startswith("/en/") else 2) and "/chain-store/" in path
        if not ident and not is_branch_page:
            return None
        failures = self.source_checks(ident, row) if ident else ["branch_not_in_registry"]
        if is_post:
            failures.append("branch_source_is_article")
        state = self.status(ident) if ident else "unverified"
        # Keep stale/unknown branch captures in the exclusion report, not runtime
        # chunks: the existing runtime examines all Xinpu rows for planned status.
        return {"branch_id": ident, "operating_status": state, "eligible_for_routing": state == "operating" and not failures, "historical_reference": False, "exclude_reasons": failures}

    def provenance(self):
        return {"registry_file": self.path.name, "registry_sha256": self.sha256, "status_as_of": self.as_of}
