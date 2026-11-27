from __future__ import annotations

from tests.fakes import SPANISH_MESSAGE, ScriptedChatModel, spanish_request


def test_health_without_llm_key(make_client):
    r = make_client(ScriptedChatModel()).get("/api/health")
    assert r.status_code == 200
    assert r.json() == {
        "status": "ok", "db": "ok", "checkpoints": "ok", "llm_configured": False, "llm_mode": "openai", "engine": "openai-agents", "tracing": False,
        "autopilot": False,
    }


def test_empty_message_422(make_client):
    c = make_client(ScriptedChatModel())
    for payload in ({"message": ""}, {"message": "   \n "}, {}):
        r = c.post("/api/agent/run", json=payload)
        assert r.status_code == 422
        e = r.json()["error"]
        assert e["code"] == "VALIDATION_ERROR" and e["correlation_id"]


def test_too_long_message_413(make_client):
    c = make_client(ScriptedChatModel())
    r = c.post("/api/agent/run", json={"message": "x" * 4001})
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"
    ok = c.post("/api/agent/run", json={"message": "x" * 4000})  # boundary: accepted by the API...
    assert ok.status_code != 413  # (the fake queue is empty so the run itself fails; irrelevant here)


def test_unknown_execution_404_shape(make_client):
    r = make_client(ScriptedChatModel()).get("/api/agent/does-not-exist")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "EXECUTION_NOT_FOUND"


def test_correlation_id_is_echoed(make_client):
    r = make_client(ScriptedChatModel()).get("/api/health", headers={"X-Correlation-ID": "abc-123"})
    assert r.headers["X-Correlation-ID"] == "abc-123"


def test_unknown_route_uses_error_shape(make_client):
    r = make_client(ScriptedChatModel()).get("/api/nope")
    assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"


def test_internal_error_is_generic_500(make_client, monkeypatch):
    c = make_client(ScriptedChatModel(structured=[spanish_request()]))

    def boom(*a, **k):
        raise RuntimeError("secret internals sk-abc12345678")

    monkeypatch.setattr(c.app.state.runner, "get", boom)
    r = c.get("/api/agent/x")
    assert r.status_code == 500
    assert r.json()["error"]["code"] == "INTERNAL_ERROR"
    assert "secret" not in r.text and r.headers["X-Correlation-ID"]


def test_cors_allows_local_frontend(make_client):
    r = make_client(ScriptedChatModel()).get("/api/health", headers={"Origin": "http://localhost:5173"})
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_response_shape_on_run(make_client):
    c = make_client(ScriptedChatModel(structured=[spanish_request()]))
    body = c.post("/api/agent/run", json={"message": SPANISH_MESSAGE}).json()
    assert set(body) >= {"execution_id", "status", "message", "proposal", "order", "events", "metrics", "error"}
