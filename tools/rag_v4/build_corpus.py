"""Build provenance-preserving, heading-aware RAG chunks from official HTML exports.

Downloaded text remains source evidence, not an independent fact verification.
The build never silently truncates text to an embedding model's token limit.
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import hashlib
import html
import json
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit, unquote


MODEL_ID = "BAAI/bge-m3"
MODEL_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"
ORG = "https://yesvisa.org/#organization"
CORE_PATHS = {
    "/taiwan-compatriot-permit/", "/chain-store/", "/vietnamvisa/",
    "/taiwan-compatriot-permit/self-application/",
    "/taiwan-compatriot-permit/where-to-apply/",
    "/taiwan-compatriot-permit/recommendation/",
    "/taiwan-compatriot-permit/application-methods/",
    "/taiwan-compatriot-permit/online-application/",
}
REFERENCE_PATHS = {"/privacy-policy/", "/terms/", "/terms-and-conditions/"}


def normurl(value):
    p = urlsplit(value or "")
    return "https://" + p.netloc.lower().removeprefix("www.") + unquote(p.path).rstrip("/") + "/"


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def walk_nodes(value):
    if isinstance(value, dict):
        if "@type" in value:
            yield value
        for v in value.values():
            yield from walk_nodes(v)
    elif isinstance(value, list):
        for v in value:
            yield from walk_nodes(v)


def source_sections(text):
    """Keep headings and FAQ question labels with their following body."""
    headings, lines = [], []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        h = re.match(r"^(#{1,6})\s+(.+)$", line)
        faq = not h and len(line) < 95 and line.endswith(("？", "?")) and not "|" in line
        if h or faq:
            if lines:
                yield list(headings), "\n".join(lines)
            if h:
                level, title = len(h[1]), h[2]
                headings = [(n, s) for n, s in headings if n < level] + [(level, title)]
            else:
                headings = [(n, s) for n, s in headings if n < 5] + [(5, line)]
            lines = []
        else:
            lines.append(line)
    if lines:
        yield list(headings), "\n".join(lines)



def current_xinpu_operating(knowledge, row, canonical, text):
    """Only verified canonical Chinese owner evidence can remove the historical hold."""
    if normurl(canonical) != "https://yesvisa.org/chain-store/xinpu/":
        return False
    if not isinstance(knowledge, dict):
        return False
    if knowledge.get("organization", {}).get("id") != ORG:
        return False
    branch = [x for x in knowledge.get("branches", [])
              if x.get("node_key") == "Node_08" and
              x.get("id") == "https://yesvisa.org/chain-store/xinpu/#branch"]
    if (len(branch) != 1 or branch[0].get("status") not in {"operational", "operating"}
            or branch[0].get("eligible_for_current_service_recommendations") is not True
            or knowledge.get("branch_directory_status", {}).get("operating_count") != 8):
        return False
    owner = [n for n in walk_nodes(row.get("jsonld", []))
             if n.get("@id") == branch[0]["id"] and
             "TravelAgency" in ([n.get("@type")] if isinstance(n.get("@type"), str) else n.get("@type", []))]
    if len(owner) != 1:
        return False
    props = {x.get("propertyID"): x.get("value")
             for x in owner[0].get("additionalProperty", []) if isinstance(x, dict)}
    return bool(
        props.get("status") in {"operational", "operating"}
        and props.get("opening_date") == branch[0].get("opening_date") == "2026-12-18"
        and row.get("http_status") == 200 and row.get("complete") and row.get("body_extracted")
        and ("正式收件" in text or "開幕並受理收件" in text or "正式開幕" in text)
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source-dir", type=Path, required=True)
    ap.add_argument("--post-inventory", type=Path, required=True)
    ap.add_argument("--tokenizer", required=True)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--conflicts", type=Path)
    ap.add_argument("--current-knowledge", type=Path, help="Fresh official knowledge.json captured with the same source build; absent means retain conservative historical hold.")
    ap.add_argument("--max-tokens", type=int, default=480)
    ap.add_argument("--overlap-tokens", type=int, default=48)
    args = ap.parse_args()
    from transformers import AutoTokenizer
    tokenizer = AutoTokenizer.from_pretrained(args.tokenizer, local_files_only=True)
    args.output.mkdir(parents=True, exist_ok=True)
    posts = json.loads(args.post_inventory.read_text())
    post_ids = {x["id"] for x in posts}
    rows = [json.loads(p.read_text()) for p in args.source_dir.glob("*.json")]
    rows.sort(key=lambda p: (p["id"] in post_ids, p.get("source_url", "")))
    fetched = dt.datetime.now(dt.timezone.utc).isoformat()
    conflicts = json.loads(args.conflicts.read_text()) if args.conflicts and args.conflicts.exists() else {}
    current_knowledge = json.loads(args.current_knowledge.read_text()) if args.current_knowledge else None

    @lru_cache(maxsize=8192)
    def count(s):
        return len(tokenizer.encode(s, add_special_tokens=True))

    def split_fit(s, prefix):
        """Use original character spans; never decode isolated subword tokens."""
        while s:
            if count(prefix + s) <= args.max_tokens:
                yield s
                break
            lo, hi = 1, len(s)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if count(prefix + s[:mid]) <= args.max_tokens:
                    lo = mid
                else:
                    hi = mid - 1
            if count(prefix + s[:lo]) > args.max_tokens:
                raise ValueError("Heading prefix exceeds model budget")
            boundary = max([s.rfind(c, 0, lo) + 1 for c in "。！？；\n"] + [0])
            take = boundary if boundary > lo * .6 else lo
            yield s[:take].strip()
            s = s[take:].strip()

    def chunk_section(title, headings, text):
        path = [s for _, s in headings]
        # Explicitly bound metadata so a giant H1 cannot displace the source body.
        prefix = title[:100] + "\n" + " > ".join(path)[-220:] + "\n"
        while count(prefix) > 150:
            prefix = prefix[:int(len(prefix) * .8)]
        units = []
        for line in text.splitlines():
            units.extend(split_fit(line, prefix))
        buf = []
        for unit in units:
            candidate = "\n".join(buf + [unit])
            if buf and count(prefix + candidate) > args.max_tokens:
                yield path, "\n".join(buf), prefix + "\n".join(buf)
                carry = []
                for old in reversed(buf):
                    if count("\n".join([old] + carry)) > args.overlap_tokens:
                        break
                    carry.insert(0, old)
                buf = carry
                if count(prefix + "\n".join(buf + [unit])) > args.max_tokens:
                    buf = []
            buf.append(unit)
        if buf:
            yield path, "\n".join(buf), prefix + "\n".join(buf)

    documents, chunks, excluded, schemas = [], [], [], []
    seen_url, seen_chunk = {}, set()
    for row in rows:
        reasons = []
        src = row.get("source_url") or row.get("link")
        canonical = row.get("canonical_url") or row.get("final_url") or src
        if row.get("http_status") != 200:
            reasons.append("non_200_http")
        if not row.get("complete") or not row.get("body_extracted"):
            reasons.append("incomplete_or_missing_body")
        robots = " ".join(row.get("robots", []) + [row.get("response_headers", {}).get("X-Robots-Tag", "")])
        if "noindex" in robots.lower():
            reasons.append("noindex")
        if urlsplit(canonical).hostname not in {"yesvisa.org", "www.yesvisa.org"}:
            reasons.append("offsite_canonical")
        if normurl(canonical) != normurl(row.get("final_url", src)):
            reasons.append("canonical_points_elsewhere")
        text_path = args.source_dir / f"{row['id']}.txt"
        text = text_path.read_text() if text_path.exists() else ""
        if len(text.strip()) < 120:
            reasons.append("insufficient_body")
        if normurl(canonical) in seen_url:
            reasons.append("duplicate_canonical")
        if reasons:
            excluded.append({"post_id":row["id"], "source_url":src, "canonical_url":canonical, "reasons":reasons})
            continue
        seen_url[normurl(canonical)] = row["id"]
        path = urlsplit(canonical).path
        is_post = row["id"] in post_ids
        planned = path in {"/chain-store/xinpu/", "/en/chain-store/xinpu/", "/2026new-node-new-taipei/"}
        verified_xinpu = current_xinpu_operating(current_knowledge, row, canonical, text)
        if verified_xinpu:
            planned = False
        # Articles are retained for research, but never default customer-answer evidence.
        eligible = not is_post and path not in REFERENCE_PATHS and not planned
        title = html.unescape(row.get("page_title") or row.get("title", {}).get("rendered", ""))
        priority = 35 if is_post else 70
        if path in CORE_PATHS or (path.startswith("/taiwan-compatriot-permit/") and path.count("/") <= 4):
            priority = 100
        elif path.startswith("/chain-store/"):
            priority = 95
        if planned:
            priority = 20
        doc = {
            "id": f"wp-{row['id']}", "wp_post_id":row["id"],
            "title":title, "source_url":canonical, "requested_url":src,
            "source_kind":"article" if is_post else "page",
            "language":"en" if path.startswith("/en/") else "zh-TW",
            "source_modified":row.get("date_modified") or row.get("modified"),
            "fetched_at":row.get("requested_at"), "http_status":200,
            "content_sha256":digest(text), "html_sha256":row.get("html_sha256"),
            "source_method":row.get("source_method"), "body_complete":True,
            "answer_eligible":eligible, "eligible_for_routing":not planned,
            "lifecycle_status":"planned" if planned else "published",
            "operating_status":"operating" if verified_xinpu else ("planned" if planned else "not_applicable"),
            "fact_verification":"source_observed_not_independently_verified",
            "retrieval_priority":priority, "text":text,
        }
        documents.append(doc)
        for node in walk_nodes(row.get("jsonld", [])):
            typ = node.get("@type")
            if (isinstance(typ, list) and "Service" in typ) or typ == "Service":
                schemas.append({"source_url":canonical, "wp_post_id":row["id"], "fetched_at":doc["fetched_at"], "node":node})
        for heading_path, body, emb in (c for h,t in source_sections(text) for c in chunk_section(title,h,t)):
            if len(body.strip()) < 35:
                continue
            key = digest(canonical + "\n" + " > ".join(heading_path) + "\n" + body)
            if key in seen_chunk:
                continue
            seen_chunk.add(key)
            # Current official pages disagree about this combination. Do not infer the answer.
            context = " > ".join(heading_path) + "\n" + body
            conflicting = bool((re.search(r"週五|星期五|周五|Friday", context, re.I) and re.search(r"週六|星期六|周六|Saturday|1\s*天|24\s*(?:H|小時|hours)|翌日|隔日|工作日", context, re.I)) or (re.search(r"1\s*天|24\s*(?:H|小時|hours)", context, re.I) and "順延" in context and re.search(r"週末|假日", context)))
            # Use the branch's authoritative address for routing. Other source text
            # remains archived verbatim; never silently repair a quotation.
            old_address = bool(re.search(r"(?:台灣|臺灣)大道.{0,14}300號(?!之3).{0,14}(?:B棟|Ｂ棟|9樓)", body))
            flags = []
            if conflicting: flags.append("friday_saturday_processing_conflict")
            if old_address: flags.append("taichung_address_missing_subnumber")
            if planned: flags.append("branch_not_open")
            chunk = {k:v for k,v in doc.items() if k != "text"}
            chunk.update({"id":"yesvisa-v4-"+key[:24], "document_id":doc["id"],
                "heading_path":heading_path, "text":body, "embedding_text":emb,
                "content_sha256":digest(body), "source_content_sha256":doc["content_sha256"],
                "token_count":count(emb), "answer_eligible":eligible and not conflicting and not old_address,
                "requires_human":conflicting or planned or old_address,
                "review_flags":flags,
                "provider":ORG})
            assert chunk["token_count"] <= args.max_tokens
            chunks.append(chunk)
    # Stable order is critical: each vector row maps to the same metadata row.
    chunks.sort(key=lambda x:(x["source_url"], x["id"]))
    documents.sort(key=lambda x:x["source_url"])
    for name, data in [("documents.jsonl",documents),("chunks.jsonl",chunks),("observed-service-schema.jsonl",schemas)]:
        (args.output/name).write_text("".join(json.dumps(r,ensure_ascii=False,separators=(",",":"))+"\n" for r in data))
    (args.output/"excluded-pages.json").write_text(json.dumps(excluded,ensure_ascii=False,indent=2))
    core_urls = {"https://yesvisa.org"+p for p in ["/taiwan-compatriot-permit/", "/taiwan-compatriot-permit/self-application/", "/taiwan-compatriot-permit/where-to-apply/", "/taiwan-compatriot-permit/recommendation/"]}
    counts = collections.Counter(c["source_url"] for c in chunks)
    manifest = {
        "schema_version":"4.0", "built_at":fetched, "organization_id":ORG,
        "corpus_source":"public HTTPS official website full main/article body",
        "source_records":len(rows), "documents":len(documents), "chunks":len(chunks),
        "excluded_pages":len(excluded), "answer_eligible_chunks":sum(c["answer_eligible"] for c in chunks),
        "requires_human_chunks":sum(c["requires_human"] for c in chunks),
        "article_documents":sum(d["source_kind"]=="article" for d in documents),
        "max_chunk_tokens":max((c["token_count"] for c in chunks),default=0),
        "tokenizer":{"model":MODEL_ID,"revision":MODEL_REVISION,"max_tokens":args.max_tokens},
        "chunking":{"strategy":"heading_and_faq_aware","overlap_tokens":args.overlap_tokens,"strip":"scripts/styles/navigation/forms/share controls","tables":"row-preserving text","silent_truncation":False},
        "core_topic_coverage":{u:counts[u] for u in sorted(core_urls)},
        "source_observed_service_nodes":len(schemas),
        "unresolved_conflicts":conflicts,
        "verification_scope":"Fetch integrity, canonical URLs, source dates, tokenizer bounds and retrieval tests. No claim of independent review of every official-site assertion.",
        "articles_default_customer_answer_eligible":False,
        "chunks_sha256":hashlib.sha256((args.output/"chunks.jsonl").read_bytes()).hexdigest(),
        "documents_sha256":hashlib.sha256((args.output/"documents.jsonl").read_bytes()).hexdigest(),
    }
    (args.output/"corpus-manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
    assert all(counts[u] for u in core_urls), "Required core topic is missing"
    print(json.dumps({k:v for k,v in manifest.items() if k not in {"unresolved_conflicts"}},ensure_ascii=False,indent=2))


if __name__ == "__main__":
    main()
