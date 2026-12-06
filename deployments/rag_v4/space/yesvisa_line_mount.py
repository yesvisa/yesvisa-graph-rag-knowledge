"""Mount the LINE webhook before an existing Gradio 6.31 app at the same URL.

Deploy this file as yesvisa_line_mount.py and app.py as
yesvisa_line_adapter.py next to the existing Space app.py.
"""
from __future__ import annotations

from dataclasses import replace
import asyncio
import logging
import os
from pathlib import Path
import threading
import time

import gradio as gr
import httpx

try:
    from yesvisa_line_adapter import LineSender, Settings, create_app, line_text_message, quick_reply_actions, guidance
except ImportError:
    from line_adapter.app import LineSender, Settings, create_app, line_text_message, quick_reply_actions, guidance

LOGGER = logging.getLogger("yesvisa.line.mount")
WEBHOOK = "https://yesvisa-yesvisa-gemini-rag.hf.space/line/webhook"


async def verify_line(settings, progress):
    """Check only this deployment. The LINE test API does not switch the active URL."""
    sender = LineSender(settings.channel_access_token, settings.channel_id, settings.channel_secret)
    async with httpx.AsyncClient(timeout=15) as client:
        headers = await sender.auth_headers(client)
        bot = await client.get("https://api.line.me/v2/bot/info", headers=headers)
        bot.raise_for_status()
        progress["matched_account"] = bot.json().get("basicId") == "@tho4052o"
        if not progress["matched_account"]:
            return
        examples = []
        for query, step in [("辦台胞證", ""), ("找門市", "departure"), ("台北", "location"), ("台北中山店", "location")]:
            body, next_step, _ = guidance(query, step)
            actions = quick_reply_actions(query, body, next_step, "customer_guidance")
            examples.append(line_text_message(body, actions))
        check = await client.post("https://api.line.me/v2/bot/message/validate/reply",
                                  headers=headers, json={"messages": examples})
        check.raise_for_status()
        progress["reply_format_verified"] = True
        progress["quick_reply_verified"] = True
        result = await client.post("https://api.line.me/v2/bot/channel/webhook/test",
                                   headers=headers, json={"endpoint": WEBHOOK})
        result.raise_for_status()
        verification = result.json()
        progress["webhook_verified"] = verification.get("success") is True and verification.get("statusCode") == 200
        progress["checked_at"] = verification.get("timestamp")
        progress["status_code"] = verification.get("statusCode")


def _vector_search(query: str, top_k: int = 3):
    # Use the same immutable/hash-checked index as the public V4 lookup. Keeping
    # this import lazy preserves existing Space APIs while the model warms up.
    from rag_v4_space import _get_engine
    return _get_engine().search(query, top_k=top_k, include_reference=False)


def _vector_status():
    from rag_v4_space import rag_v4_status
    return rag_v4_status()


def build_space_app(demo, settings=None, retrieval_search=None, retrieval_status=None):
    settings = settings or Settings.from_env()
    requested_live = settings.live
    # An incomplete LINE configuration must not take the existing Gradio app
    # offline. It remains unable to send and the webhook still refuses requests
    # when there is no channel secret.
    if settings.live and not settings.credentials_configured:
        LOGGER.warning("LINE live mode requested without complete credentials; adapter remains inactive")
        settings = replace(settings, live=False)
    search_fn = retrieval_search or _vector_search
    status_fn = retrieval_status or _vector_status
    parent = create_app(settings=settings, search=search_fn)
    verification = {"matched_account": False, "reply_format_verified": False, "webhook_verified": False}

    @parent.get("/line/status")
    async def line_status():
        try:
            vector = status_fn()
        except Exception:
            vector = {"status": "unavailable", "ready": False}
        credentials_ready = settings.credentials_configured
        state = "awaiting_credentials" if not credentials_ready else ("live" if settings.live else "dry_run")
        return {
            "adapter": "yesvisa-line-rag-v4",
            "state": state,
            "live_requested": requested_live,
            "live_enabled": settings.live,
            "channel_secret_configured": bool(settings.channel_secret),
            "channel_access_token_configured": bool(settings.channel_access_token),
            "auth_mode": "fixed_token" if settings.channel_access_token else ("stateless" if settings.channel_id else "unconfigured"),
            "customer_reply_accepted": parent.state.customer_reply_accepted,
            "audience": "customer_direct" if settings.direct_customers else "staff_assist" if settings.staff_assist else ("staff_pilot" if settings.pilot_code else "all"),
            "pilot_reply_accepted": parent.state.pilot_reply_accepted,
            "webhook_path": "/line/webhook",
            "vector_status": vector.get("status"),
            "vector_ready": bool(vector.get("ready")),
            "ready_for_replies": bool(settings.live and credentials_ready and vector.get("ready")
                                      and (not settings.staff_assist or settings.pilot_code)),
            "line_platform_verification": dict(verification),
        }

    # Gradio's supported mount API installs queue/MCP lifespan handlers. Routes
    # registered above are evaluated first; mounting at '/' preserves every
    # original /gradio_api/... URL and the existing UI path.
    port = int(os.environ.get("PORT", os.environ.get("GRADIO_SERVER_PORT", "7860")))
    blocked = [str(Path(settings.database_path).resolve().parent)]
    app = gr.mount_gradio_app(
        parent, demo, path="/", server_name="0.0.0.0", server_port=port,
        ssr_mode=False, mcp_server=True, blocked_paths=blocked,
    )
    if settings.credentials_configured and os.environ.get("SPACE_ID") == "yesvisa/yesvisa-gemini-rag":
        def verify_after_start():
            for delay in (2, 12, 30, 60, 60):
                time.sleep(delay)
                try:
                    asyncio.run(verify_line(settings, verification))
                    if verification["webhook_verified"] or not verification["matched_account"]:
                        break
                except (httpx.HTTPError, KeyError, ValueError) as error:
                    LOGGER.warning("LINE connectivity check: %s", type(error).__name__)
        threading.Thread(target=verify_after_start, name="line-platform-verify", daemon=True).start()
    if settings.channel_secret and os.environ.get("YESVISA_LINE_WARMUP", "true").lower() == "true" and retrieval_search is None:
        def warmup():
            try:
                from rag_v4_space import _get_engine
                _get_engine()
            except Exception as error:
                LOGGER.warning("LINE retrieval warmup failed: %s", type(error).__name__)
        threading.Thread(target=warmup, name="yesvisa-line-rag-warmup", daemon=True).start()
    return app


def launch_with_line(demo):
    import uvicorn
    app = build_space_app(demo)
    port = int(os.environ.get("PORT", os.environ.get("GRADIO_SERVER_PORT", "7860")))
    uvicorn.run(app, host="0.0.0.0", port=port, access_log=False)
