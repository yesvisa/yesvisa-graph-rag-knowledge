"""Minimal deployable LINE webhook for the YesVisa retrieval service.

The adapter never generates unsupported facts and has no outbound messaging in
dry-run mode. See README.md for the explicit production configuration boundary.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import importlib
import inspect
import json
import logging
import os
import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import httpx
from fastapi import FastAPI, HTTPException, Request

try:
    from yesvisa_line_guidance import departure_from_postback, guidance, line_text_message, quick_reply_actions
except ImportError:
    from .yesvisa_line_guidance import departure_from_postback, guidance, line_text_message, quick_reply_actions

LOGGER = logging.getLogger("yesvisa.line")
REPLY_ENDPOINT = "https://api.line.me/v2/bot/message/reply"
MAX_BODY_BYTES = 1_000_000
MAX_QUERY_CHARS = 2_000
HUMAN_PATTERN = re.compile(
    r"人工|真人|客服人員|客訴|投訴|退款|保證|一定.{0,12}(拿到|過件|登機)|"
    r"(我的|本人|訂單|案件).{0,12}(進度|編號|查詢|退款)|"
    r"(已經|已).{0,6}(送件|付款)|照片.{0,6}(合格|能用)|"
    r"(這張|這份).{0,6}(照片|文件)|(改|更換).{0,8}(取件|門市)"
)
HUMAN_TEXT = (
    "這個問題需要客服依您的個別情況確認。請在此對話補充需求與預計出發日期，"
    "並等候客服回覆。請勿傳送完整證件號碼；這則自動回覆不代表案件已受理或已轉接。\n"
    "門市與聯絡方式：https://yesvisa.org/chain-store/"
)
NO_EVIDENCE_TEXT = (
    "目前沒有足夠的官網資料可直接回答這個問題。請補充要辦理的證件、所在縣市或預計出發日期，"
    "也可以請客服協助確認。\n官網：https://yesvisa.org/"
)


@dataclass(frozen=True)
class Settings:
    channel_secret: str = ""
    channel_access_token: str = ""
    destination: str = ""
    live: bool = False
    database_path: str = "/tmp/yesvisa-line/events.sqlite3"
    rag_url: str = ""
    rag_callable: str = ""
    rag_http_token: str = ""
    retrieval_timeout_seconds: float = 8.0
    min_score: float = 0.0
    channel_id: str = ""
    pilot_code: str = ""
    staff_assist: bool = False
    direct_customers: bool = False

    @property
    def credentials_configured(self) -> bool:
        return bool(self.channel_secret and (self.channel_access_token or self.channel_id))

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            channel_secret=os.environ.get("LINE_CHANNEL_SECRET", ""),
            channel_access_token=os.environ.get("LINE_CHANNEL_ACCESS_TOKEN", ""),
            destination=os.environ.get("LINE_BOT_DESTINATION", ""),
            live=os.environ.get("LINE_LIVE_ENABLED", "false").lower() == "true",
            database_path=os.environ.get("LINE_EVENTS_DB", "/tmp/yesvisa-line/events.sqlite3"),
            rag_url=os.environ.get("YESVISA_RAG_URL", ""),
            rag_callable=os.environ.get("YESVISA_RAG_CALLABLE", ""),
            rag_http_token=os.environ.get("YESVISA_RAG_HTTP_TOKEN", ""),
            retrieval_timeout_seconds=float(os.environ.get("RAG_TIMEOUT_SECONDS", "8")),
            min_score=float(os.environ.get("RAG_MIN_SCORE", "0")),
            channel_id=os.environ.get("LINE_CHANNEL_ID", "").strip(),
            pilot_code=os.environ.get("LINE_PILOT_CODE", "").strip(),
            direct_customers=os.environ.get("LINE_REPLY_AUDIENCE") == "direct",
            staff_assist=os.environ.get("LINE_REPLY_AUDIENCE", "staff" if
                os.environ.get("SPACE_ID") == "yesvisa/yesvisa-gemini-rag" else "normal") == "staff",
        )


def valid_signature(raw: bytes, signature: str, channel_secret: str) -> bool:
    """Verify raw bytes BEFORE parsing or changing the webhook body."""
    if not channel_secret or not signature:
        return False
    expected = base64.b64encode(
        hmac.new(channel_secret.encode("utf-8"), raw, hashlib.sha256).digest()
    ).decode("ascii")
    return hmac.compare_digest(expected, signature)


class EventStore:
    """Persistent deduplication; stores hashed IDs and status, never messages/tokens.

    A 'sending' entry is deliberately never retried automatically: an outbound
    timeout has an unknown delivery outcome. Retrieval failures can be retried.
    """

    def __init__(self, path: str):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute(
                "CREATE TABLE IF NOT EXISTS line_events ("
                "event_hash TEXT PRIMARY KEY, state TEXT NOT NULL, updated REAL NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS line_conversations ("
                "user_hash TEXT PRIMARY KEY, pilot INTEGER DEFAULT 0, held INTEGER DEFAULT 0)"
            )

            db.execute("CREATE TABLE IF NOT EXISTS line_steps (user_hash TEXT PRIMARY KEY, step TEXT, expires REAL)")

    def step(self, key):
        with self._connection() as db:
            row = db.execute("SELECT step FROM line_steps WHERE user_hash=? AND expires>?", (key,time.time())).fetchone()
        return row[0] if row else ""

    def set_step(self, key, step):
        with self._connection() as db:
            db.execute("DELETE FROM line_steps WHERE expires<=? OR user_hash=?", (time.time(),key))
            if step:
                db.execute("INSERT INTO line_steps VALUES (?,?,?)", (key,step,time.time()+3600))

    def conversation(self, key: str) -> tuple[bool, bool]:
        with self._connection() as db:
            row = db.execute("SELECT pilot, held FROM line_conversations WHERE user_hash=?", (key,)).fetchone()
        return tuple(map(bool, row)) if row else (False, False)

    def enroll(self, key: str, *, single: bool = True) -> bool:
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT user_hash FROM line_conversations WHERE pilot=1 LIMIT 1").fetchone()
            if single and existing and existing[0] != key:
                return False
            db.execute("INSERT INTO line_conversations(user_hash,pilot) VALUES(?,1) "
                       "ON CONFLICT(user_hash) DO UPDATE SET pilot=1", (key,))
            return True

    def set_hold(self, key: str, held: bool) -> None:
        with self._connection() as db:
            db.execute("INSERT INTO line_conversations(user_hash,held) VALUES(?,?) "
                       "ON CONFLICT(user_hash) DO UPDATE SET held=excluded.held", (key, int(held)))

    def _connection(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=5)

    @staticmethod
    def _key(event_id: str) -> str:
        return hashlib.sha256(event_id.encode("utf-8")).hexdigest()

    def claim(self, event_id: str) -> bool:
        now = time.time()
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM line_events WHERE updated < ?", (now - 7 * 86400,))
            key = self._key(event_id)
            row = db.execute("SELECT state, updated FROM line_events WHERE event_hash = ?", (key,)).fetchone()
            if row and not (row[0] == "retryable" or (row[0] == "retrieving" and row[1] < now - 30)):
                return False
            db.execute(
                "INSERT INTO line_events VALUES (?, 'retrieving', ?) "
                "ON CONFLICT(event_hash) DO UPDATE SET state='retrieving', updated=excluded.updated",
                (key, now),
            )
            return True

    def finish(self, event_id: str, state: str) -> None:
        with self._connection() as db:
            db.execute("UPDATE line_events SET state=?, updated=? WHERE event_hash=?", (state, time.time(), self._key(event_id)))


def _official_url(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = urlparse(value)
        trusted = (
            parsed.scheme == "https"
            and parsed.hostname in {"yesvisa.org", "www.yesvisa.org"}
            and not parsed.username
            and not parsed.password
            and parsed.port in {None, 443}
        )
    except ValueError:
        return None
    return value if trusted else None


def _excerpt(text: str, budget: int = 1100) -> str:
    text = text.strip()
    if len(text) <= budget:
        return text
    prefix = text[:budget]
    # Finish at a sentence or paragraph boundary, preserving the original words.
    boundary = max(prefix.rfind("。"), prefix.rfind("！"), prefix.rfind("？"), prefix.rfind("\n"))
    if boundary >= budget // 2:
        prefix = prefix[: boundary + 1]
    return prefix.rstrip() + "\n（節錄；完整條件請見原文）"


def build_reply(query: str, hits: list[dict[str, Any]], min_score: float = 0.0) -> dict[str, Any]:
    """Only explicitly eligible first-party text may become an answer."""
    if needs_human(query):
        return {"text": HUMAN_TEXT, "kind": "human_required", "source_ids": []}
    for hit in hits:
        url = _official_url(hit.get("source_url"))
        text = hit.get("text", "")
        if hit.get("requires_human"):
            return {"text": HUMAN_TEXT, "kind": "human_required", "source_ids": []}
        if hit.get("answer_eligible") is not True or not url or not isinstance(text, str) or not text.strip():
            continue
        try:
            score = float(hit.get("score", 0))
        except (TypeError, ValueError):
            continue
        if score < min_score:
            continue
        if hit.get("operating_status") == "planned":
            # The retriever may index a future branch, but it cannot route current
            # walk-in service to it unless this is specifically an opening query.
            if not re.search(r"開幕|開業|何時開|什麼時候開", query):
                continue
        return {
            "text": "新中旅快簽官網資料（節錄）：\n" + _excerpt(text) + "\n\n來源：" + url,
            "kind": "source_excerpt",
            "source_ids": [str(hit.get("id", ""))],
        }
    return {"text": NO_EVIDENCE_TEXT, "kind": "insufficient_evidence", "source_ids": []}


def needs_human(query: str) -> bool:
    if HUMAN_PATTERN.search(query):
        return True
    q = query.lower()
    if re.search(r"12\s*(?:h|小時)|十二小時|明早.{0,12}(飛機|飛|出發)", q):
        return True
    friday = bool(re.search(r"週五|周五|星期五|禮拜五", q))
    next_day = bool(re.search(r"24\s*小時|24\s*h|二十四小時|1\s*天|一天|隔天|次日|翌日", q))
    saturday_pickup = bool(re.search(r"週六|周六|星期六|禮拜六", q)) and bool(re.search(r"取件|拿到|拿證|領件", q))
    return friday and (next_day or saturday_pickup)


def staff_draft(query: str, answer: dict[str, Any]) -> dict[str, Any]:
    """A suggestion is returned to the employee's own LINE conversation."""
    if answer["kind"] == "source_excerpt":
        body = answer["text"].removeprefix("新中旅快簽官網資料（節錄）：\n")
    elif answer["kind"] == "human_required":
        if re.search(r"急件|12\s*(?:h|小時)|十二小時|明早|24\s*(?:h|小時)", query, re.I):
            body = "您好，急件要看文件是否齊備及當天的收件情況。請問您預計哪天、幾點出發，方便到哪間門市？"
        else:
            body = "您好，我來協助您確認。請問您要洽詢哪項服務？如果已經送件，也請告訴我受理的門市。"
    else:
        body = "您好，我可以幫您確認。請問您要辦理哪一種證件？"
    return {**answer, "text": "【給同事的草稿】\n\n" + body}


class Retriever:
    def __init__(self, settings: Settings, supplied: Callable[..., Any] | None = None):
        self.settings = settings
        self.callable = supplied
        if supplied is None and settings.rag_callable:
            module, attribute = settings.rag_callable.split(":", 1)
            self.callable = getattr(importlib.import_module(module), attribute)

    @property
    def configured(self) -> bool:
        return self.callable is not None or bool(self.settings.rag_url)

    async def search(self, query: str) -> list[dict[str, Any]]:
        if self.callable is not None:
            if inspect.iscoroutinefunction(self.callable):
                result = await self.callable(query, top_k=3)
            else:
                result = await asyncio.to_thread(self.callable, query, top_k=3)
        elif self.settings.rag_url:
            async with httpx.AsyncClient(timeout=self.settings.retrieval_timeout_seconds) as client:
                headers = {"Authorization": "Bearer " + self.settings.rag_http_token} if self.settings.rag_http_token else {}
                response = await client.post(self.settings.rag_url, headers=headers, json={"query": query, "top_k": 3})
                response.raise_for_status()
                result = response.json()
        else:
            raise RuntimeError("Retrieval service is not configured")
        if isinstance(result, dict):
            result = result.get("hits", result.get("results", []))
        if not isinstance(result, list):
            raise ValueError("Retriever result must be a list or a hits/results object")
        return [item for item in result if isinstance(item, dict)]


class LineSender:
    def __init__(self, token: str, channel_id: str = "", secret: str = ""):
        self.fixed_token = token
        self.channel_id = channel_id
        self.secret = secret
        self.cached_token = ""
        self.refresh_at = 0.0
        self.token_lock = asyncio.Lock()

    async def auth_headers(self, client: httpx.AsyncClient) -> dict[str, str]:
        if self.fixed_token:
            return {"Authorization": "Bearer " + self.fixed_token}
        async with self.token_lock:
            if not self.cached_token or time.monotonic() >= self.refresh_at:
                response = await client.post("https://api.line.me/oauth2/v3/token", data={
                    "grant_type": "client_credentials", "client_id": self.channel_id,
                    "client_secret": self.secret,
                })
                response.raise_for_status()
                issued = response.json()
                self.refresh_at = time.monotonic() + max(0, int(issued["expires_in"]) - 60)
                self.cached_token = issued["access_token"]
        return {"Authorization": "Bearer " + self.cached_token}

    async def reply(self, reply_token: str, text: str) -> str:
        return await self.reply_message(reply_token, line_text_message(text))

    async def reply_message(self, reply_token: str, message: dict) -> str:
        # No retry here: a timeout can mean the message was already accepted.
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.post(
                REPLY_ENDPOINT,
                headers=await self.auth_headers(client),
                json={"replyToken": reply_token, "messages": [message]},
            )
        if 200 <= response.status_code < 300:
            return "sent"
        if response.status_code == 429:
            return "rate_limited"
        return "rejected"


def create_app(
    settings: Settings | None = None,
    search: Callable[..., Any] | None = None,
    sender: Any | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    if settings.live and not settings.credentials_configured:
        raise RuntimeError("Live mode requires LINE channel secret and channel access token")
    retriever = Retriever(settings, search)
    events = EventStore(settings.database_path)
    sender = sender or LineSender(settings.channel_access_token, settings.channel_id, settings.channel_secret)
    app = FastAPI(title="YesVisa LINE RAG Adapter", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.pilot_reply_accepted = False
    app.state.customer_reply_accepted = False

    @app.get("/healthz")
    async def healthz() -> dict[str, Any]:
        return {"status": "ok", "mode": "live" if settings.live else "dry_run"}

    @app.get("/readyz")
    async def readyz() -> dict[str, Any]:
        ready = bool(settings.channel_secret and retriever.configured)
        if not ready:
            raise HTTPException(503, "Channel verification or retrieval is not configured")
        return {"status": "ready", "mode": "live" if settings.live else "dry_run"}

    @app.post("/line/webhook")
    async def webhook(request: Request) -> dict[str, Any]:
        raw = bytearray()
        async for part in request.stream():
            raw.extend(part)
            if len(raw) > MAX_BODY_BYTES:
                raise HTTPException(413, "Webhook body too large")
        if not settings.channel_secret:
            raise HTTPException(503, "Channel verification is not configured")
        if not valid_signature(bytes(raw), request.headers.get("x-line-signature", ""), settings.channel_secret):
            raise HTTPException(401, "Invalid webhook signature")
        try:
            body = json.loads(raw)
        except (ValueError, UnicodeError):
            raise HTTPException(400, "Invalid webhook JSON") from None
        if not isinstance(body, dict) or not isinstance(body.get("events"), list):
            raise HTTPException(400, "Invalid webhook envelope")
        if settings.destination and body.get("destination") != settings.destination:
            raise HTTPException(403, "Unexpected webhook destination")
        results = []
        for event in body["events"]:
            if not isinstance(event, dict):
                continue
            source = event.get("source", {})
            if event.get("mode") == "standby" or not isinstance(source, dict) or source.get("type") != "user":
                continue
            if event.get("type") == "postback" and settings.direct_customers:
                query = departure_from_postback(event.get("postback"))
            elif event.get("type") == "message":
                message = event.get("message", {})
                if not isinstance(message, dict):
                    continue
                if settings.direct_customers and message.get("type") in {"image","file"}:
                    query = "請客服人員協助確認附件"
                elif message.get("type") == "text":
                    query = message.get("text")
                else:
                    continue
            else:
                continue
            event_id, reply_token = event.get("webhookEventId"), event.get("replyToken")
            if not isinstance(query, str) or not query.strip() or not isinstance(event_id, str) or not isinstance(reply_token, str):
                continue
            user = source.get("userId")
            if not isinstance(user, str) or not user:
                continue
            mode_key = "live:" if settings.live else "test:"
            if settings.staff_assist or (settings.direct_customers and settings.pilot_code):
                if not settings.pilot_code:
                    continue
                mode_key += "staff:" + settings.pilot_code + ":"
            user_key = hmac.new(settings.channel_secret.encode(), (mode_key + user).encode(), hashlib.sha256).hexdigest()
            enrolled, held = events.conversation(user_key)
            pilot_entry = bool(settings.pilot_code and hmac.compare_digest(
                query.strip().encode(), settings.pilot_code.encode()))
            if settings.pilot_code and not settings.direct_customers and not enrolled and not pilot_entry:
                continue
            if len(query) > MAX_QUERY_CHARS:
                query = "請客服人員協助"
            if not events.claim(event_id):
                results.append({"state": "duplicate"})
                continue
            resume = query.strip().upper() in {"恢復AI客服", "恢復 AI 客服"}
            if held and not resume:
                events.finish(event_id, "human_chat")
                results.append({"state": "human_chat"})
                continue
            if pilot_entry:
                if not events.enroll(user_key, single=not (settings.staff_assist or settings.direct_customers)):
                    events.finish(event_id, "ignored")
                    continue
                query = "第一次辦台胞證要準備什麼文件？"
            employee_draft = settings.staff_assist or (settings.direct_customers and
                (pilot_entry or (enrolled and query.startswith("擬稿"))))
            if employee_draft and query.startswith("擬稿"):
                query = query.removeprefix("擬稿").strip(" ：:")
            next_step = None
            try:
                if resume and held:
                    events.set_hold(user_key, False)
                    events.set_step(user_key, "")
                    answer = {"text": "已恢復新中旅快簽 AI 客服。請問您想辦理哪一種證件？",
                              "kind": "resumed", "source_ids": []}
                else:
                    direct = settings.direct_customers and not employee_draft
                    body, hold = None, False
                    if direct:
                        body, next_step, hold = guidance(query, events.step(user_key))
                    if body == "":
                        if hold:
                            events.set_hold(user_key, True)
                        events.finish(event_id, "silent")
                        results.append({"state":"silent"})
                        continue
                    if body is None:
                        hits = [] if needs_human(query) else await asyncio.wait_for(
                            retriever.search(query), timeout=settings.retrieval_timeout_seconds)
                        answer = build_reply(query, hits, settings.min_score)
                        if direct and answer["kind"]=="insufficient_evidence":
                            answer["text"]="我幫您確認。請問您想辦哪種證件，或需要同事協助什麼問題？"
                    else:
                        answer = {"text":body, "kind":"human_required" if hold else "customer_guidance", "source_ids":[]}
                    if employee_draft:
                        answer = staff_draft(query, answer)
                    elif answer["kind"] == "human_required":
                        events.set_hold(user_key, True)
                        answer["text"] += "\n需要再次使用自動客服時，請輸入「恢復AI客服」。"
            except Exception as exc:
                events.finish(event_id, "retryable")
                LOGGER.warning("Retrieval failed: %s", type(exc).__name__)
                raise HTTPException(503, "Retrieval temporarily unavailable") from None
            actions = []
            if settings.direct_customers and not employee_draft:
                actions = quick_reply_actions(query, answer["text"], next_step, answer["kind"])
            outgoing = line_text_message(answer["text"], actions)
            if not settings.live:
                if next_step is not None:
                    events.set_step(user_key,next_step)
                events.finish(event_id, "dry_run")
                results.append({"state": "dry_run", **answer, **({"quickReply": outgoing["quickReply"]} if actions else {})})
                continue
            if answer["kind"] not in {"human_required","resumed"} and events.conversation(user_key)[1]:
                events.finish(event_id, "human_chat")
                results.append({"state": "human_chat"})
                continue
            events.finish(event_id, "sending")
            try:
                if actions and hasattr(sender, "reply_message"):
                    state = await sender.reply_message(reply_token, outgoing)
                else:
                    state = await sender.reply(reply_token, answer["text"])
            except Exception as exc:
                state = "delivery_unknown"
                LOGGER.warning("LINE reply outcome unknown: %s", type(exc).__name__)
            events.finish(event_id, state)
            if settings.direct_customers and not employee_draft and state == "sent":
                app.state.customer_reply_accepted = True
                if next_step is not None:
                    events.set_step(user_key,next_step)
            if pilot_entry and state == "sent" and answer["kind"] == "source_excerpt":
                app.state.pilot_reply_accepted = True
            results.append({"state": state})
        # LINE URL verification uses a signed request with events: [].
        return {"ok": True, "mode": "live" if settings.live else "dry_run", "results": results}

    return app


app = create_app()
