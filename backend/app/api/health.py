from __future__ import annotations

from fastapi import APIRouter, Request
from sqlalchemy import text

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
def health(request: Request) -> dict:
    s = request.app.state.settings
    try:
        with request.app.state.session_factory() as sess:
            sess.execute(text("SELECT 1"))
        db = "ok"
    except Exception:  # noqa: BLE001
        db = "error"
    cp = "ok" if request.app.state.runner.check_checkpoints() else "error"
    return {
        "status": "ok" if db == "ok" and cp == "ok" else "degraded",
        "db": db,
        "checkpoints": cp,
        "llm_configured": s.llm_configured,
        "llm_mode": s.llm_mode,
        "tracing": s.tracing_enabled,
    }
