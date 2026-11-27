from __future__ import annotations

import base64

from fastapi import APIRouter, File, Form, Request, UploadFile
from pydantic import BaseModel, Field

from app.api.errors import ApiError
from app.services.inbox import InboxService, InboxView, demo_messages

router = APIRouter(prefix="/api/inbox", tags=["inbox"])

MAX_UPLOAD_BYTES = 4_000_000


class InboundMessage(BaseModel):
    source: str = Field(default="web", pattern="^(email|whatsapp|web)$")
    sender: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1)


def _svc(request: Request) -> InboxService:
    app = request.app
    if getattr(app.state, "inbox", None) is None:  # apps built with an injected runner never ran the lifespan
        app.state.inbox = InboxService(app.state.session_factory, app.state.runner, app.state.settings)
    return app.state.inbox


@router.get("", response_model=InboxView)
def view(request: Request) -> InboxView:
    return _svc(request).view()


@router.post("/messages", status_code=202)
def receive(body: InboundMessage, request: Request) -> dict[str, int]:
    max_chars = request.app.state.settings.max_input_chars
    if len(body.body) > max_chars:
        raise ApiError(413, "PAYLOAD_TOO_LARGE", f"message exceeds {max_chars} characters", {"max_chars": max_chars})
    return {"id": _svc(request).enqueue(body.source, body.sender, body.body)}


@router.post("/messages/upload", status_code=202)
async def receive_file(
    request: Request,
    file: UploadFile = File(...),
    sender: str = Form("unknown sender"),
    source: str = Form("whatsapp"),
    caption: str = Form(""),
) -> dict[str, int]:
    """A photo of an order (read by the vision model) or a voice note (transcribed first)."""
    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise ApiError(413, "PAYLOAD_TOO_LARGE", f"file exceeds {MAX_UPLOAD_BYTES} bytes")
    ctype = file.content_type or ""
    settings = request.app.state.settings
    if ctype.startswith("image/"):
        if settings.agent_engine != "openai-agents":
            raise ApiError(422, "UNSUPPORTED_ATTACHMENT", "Photos need AGENT_ENGINE=openai-agents")
        if not settings.llm_configured or settings.llm_mode == "fake":
            raise ApiError(422, "UNSUPPORTED_ATTACHMENT", "Photos need a real model (OPENAI_API_KEY)")
        url = f"data:{ctype};base64,{base64.b64encode(data).decode()}"
        return {"id": _svc(request).enqueue(source, sender, caption.strip(), attachment="image", image_data_url=url)}
    if ctype.startswith("audio/") or (file.filename or "").lower().endswith((".mp3", ".m4a", ".wav", ".ogg", ".webm")):
        from app.services.transcribe import transcribe  # noqa: PLC0415

        text = transcribe(settings, data, file.filename or "voice-note.m4a")
        return {"id": _svc(request).enqueue("voice", sender, text, attachment="audio")}
    raise ApiError(422, "UNSUPPORTED_ATTACHMENT", "Only images and audio are accepted")


@router.post("/demo", status_code=202)
def load_demo(request: Request) -> dict[str, int]:
    """Drop a realistic batch of messages into the queue."""
    svc = _svc(request)
    ids = [svc.enqueue(src, sender, body) for src, sender, body in demo_messages(request.app.state.settings.llm_mode)]
    return {"queued": len(ids)}


@router.post("/clear")
def clear(request: Request) -> dict[str, int]:
    return {"deleted": _svc(request).clear()}
