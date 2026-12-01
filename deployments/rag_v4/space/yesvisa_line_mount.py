"""Mount the LINE webhook before an existing Gradio 6.31 app at the same URL.

Deploy this file as yesvisa_line_mount.py and app.py as
yesvisa_line_adapter.py next to the existing Space app.py.
"""
from __future__ import annotations

from dataclasses import replace
import logging
import os
from pathlib import Path
import threading

import gradio as gr

try:
    from yesvisa_line_adapter import Settings, create_app
except ImportError:
    from line_adapter.app import Settings, create_app

LOGGER = logging.getLogger("yesvisa.line.mount")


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
    if settings.live and not (settings.channel_secret and settings.channel_access_token):
        LOGGER.warning("LINE live mode requested without complete credentials; adapter remains inactive")
        settings = replace(settings, live=False)
    search_fn = retrieval_search or _vector_search
    status_fn = retrieval_status or _vector_status
    parent = create_app(settings=settings, search=search_fn)

    @parent.get("/line/status")
    async def line_status():
        try:
            vector = status_fn()
        except Exception:
            vector = {"status": "unavailable", "ready": False}
        credentials_ready = bool(settings.channel_secret and settings.channel_access_token)
        state = "awaiting_credentials" if not credentials_ready else ("live" if settings.live else "dry_run")
        return {
            "adapter": "yesvisa-line-rag-v4",
            "state": state,
            "live_requested": requested_live,
            "live_enabled": settings.live,
            "channel_secret_configured": bool(settings.channel_secret),
            "channel_access_token_configured": bool(settings.channel_access_token),
            "webhook_path": "/line/webhook",
            "vector_status": vector.get("status"),
            "vector_ready": bool(vector.get("ready")),
            "ready_for_replies": bool(settings.live and credentials_ready and vector.get("ready")),
            "line_platform_verification": "not_recorded_by_this_status_endpoint",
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
