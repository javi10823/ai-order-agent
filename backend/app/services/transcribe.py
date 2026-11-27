"""Voice notes -> text (OpenAI transcription). Only called for an uploaded audio file; needs a real key."""
from __future__ import annotations

from app.api.errors import ApiError
from app.config import Settings

TRANSCRIBE_MODEL = "gpt-4o-mini-transcribe"


def transcribe(settings: Settings, data: bytes, filename: str) -> str:
    if settings.llm_mode == "fake" or not settings.openai_api_key:
        raise ApiError(422, "UNSUPPORTED_ATTACHMENT", "Voice notes need a real OpenAI key")
    from openai import OpenAI  # noqa: PLC0415

    client = OpenAI(api_key=settings.openai_api_key, timeout=settings.llm_timeout_seconds, max_retries=0)
    try:
        res = client.audio.transcriptions.create(model=TRANSCRIBE_MODEL, file=(filename, data))
    except Exception as e:  # noqa: BLE001
        raise ApiError(502, "TRANSCRIPTION_FAILED", "Could not transcribe the voice note") from e
    text = (res.text or "").strip()
    if not text:
        raise ApiError(422, "EMPTY_TRANSCRIPT", "The voice note had no recognizable speech")
    return text
