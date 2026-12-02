"""OCPP message viewer routes."""
import logging
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.responses import StreamingResponse

from shared import api, templates, CORE_API, CORE_API_KEY

logger = logging.getLogger(__name__)
router = APIRouter()


def _direction_for_ui(direction: str | None) -> str:
    """Map DB direction to the global viewer labels (to/from)."""
    if direction in ("out", "to"):
        return "to"
    return "from"


def _messages_to_events(messages: list) -> list:
    """Shape raw ocpp_messages rows for templates/static/ocpp.js."""
    events = []
    for msg in messages:
        events.append({
            "type": msg.get("action") or "unknown",
            "timestamp": msg.get("time"),
            "charge_point": msg.get("charge_point"),
            "direction": _direction_for_ui(msg.get("direction")),
            "data": msg.get("payload") or {},
            "response": msg.get("response"),
            "message_id": msg.get("message_id"),
            "latency_ms": msg.get("latency_ms"),
            "ocpp_version": msg.get("ocpp_version"),
        })
    return events


@router.get("/ocpp", response_class=HTMLResponse)
async def ocpp_page(request: Request):
    """OCPP protocol message viewer."""
    try:
        data = await api("/chargers?limit=200")
        chargers = data.get("chargers", [])
    except Exception as e:
        logger.error("Failed to load chargers for OCPP viewer: %s", e)
        chargers = []

    return templates.TemplateResponse(request, "ocpp.html", context={
        "chargers": chargers,
    })


@router.get("/partials/ocpp-messages", response_class=JSONResponse)
async def ocpp_messages_partial(
    request: Request, limit: int = 200, cp_id: str = None
):
    """Recent OCPP frames from Core ocpp.ocpp_messages (server-side key)."""
    limit = max(1, min(int(limit or 200), 500))
    qs = f"?limit={limit}"
    if cp_id:
        qs += f"&charge_point={quote(cp_id, safe='')}"

    try:
        data = await api(f"/ocpp-messages{qs}")
        messages = data.get("messages", [])
    except Exception as e:
        logger.error("Failed to fetch OCPP messages from Core API: %s", e)
        return JSONResponse(
            {"events": [], "messages": [], "error": "Failed to load OCPP messages."},
            status_code=502,
        )

    return JSONResponse({
        "messages": messages,
        "events": _messages_to_events(messages),
        "count": len(messages),
    })


@router.get("/api/events/stream")
async def events_stream_proxy(request: Request):
    """Proxy SSE stream from OCPP Core to the browser (avoids CORS/port issues)."""
    headers = {"X-API-Key": CORE_API_KEY} if CORE_API_KEY else {}

    async def stream():
        async with httpx.AsyncClient(timeout=None) as client:
            async with client.stream(
                "GET", f"{CORE_API}/api/v1/events/stream", headers=headers
            ) as resp:
                async for chunk in resp.aiter_bytes():
                    yield chunk

    return StreamingResponse(stream(), media_type="text/event-stream")
