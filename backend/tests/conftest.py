from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.agent.runner import AgentRunner
from app.config import Settings
from app.llm import HashEmbeddings
from app.database import init_db, make_engine, make_session_factory
from app.main import create_app
from scripts.seed import seed_database
from tests.fakes import ScriptedChatModel


# 2026-11-25 is a Wednesday: "el viernes" / "Friday" must resolve to 2026-11-27.
FROZEN_TODAY = date(2026, 11, 25)


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        _env_file=None,
        database_path=str(tmp_path / "app.db"),
        checkpoint_path=str(tmp_path / "checkpoints.db"),
        openai_api_key="",
        openai_model="",
        max_input_chars=4000,
    )


@pytest.fixture
def session_factory(settings):
    engine = make_engine(settings.database_path)
    init_db(engine)
    sf = make_session_factory(engine)
    with sf() as s:
        seed_database(s, HashEmbeddings())
    yield sf
    engine.dispose()


@pytest.fixture
def session(session_factory):
    with session_factory() as s:
        yield s


ENGINES = ["langgraph", "openai-agents"]


@pytest.fixture(params=ENGINES)
def engine(request) -> str:
    """Every test that builds a runner runs against BOTH orchestrators with the same scripted model."""
    return request.param


@pytest.fixture
def make_runner(settings, session_factory, engine):
    """Factory: make_runner(fake) -> runner (LangGraph or Agents SDK) on this test's temp DB + checkpoint file."""
    created: list = []

    def _make(fake: ScriptedChatModel):
        if engine == "openai-agents":
            from app.agent_sdk.bridge import BridgeModel
            from app.agent_sdk.runner import SdkAgentRunner

            r = SdkAgentRunner(settings, session_factory, lambda: BridgeModel(fake), today=lambda: FROZEN_TODAY)
        else:
            r = AgentRunner(settings, session_factory, lambda: fake, today=lambda: FROZEN_TODAY)
        created.append(r)
        return r

    yield _make
    for r in created:
        r.close()


@pytest.fixture
def make_client(settings, session_factory, make_runner):
    def _make(fake: ScriptedChatModel) -> TestClient:
        runner = make_runner(fake)
        app = create_app(settings=settings, session_factory=session_factory, runner=runner)
        return TestClient(app)

    return _make


@pytest.fixture
def break_tools(monkeypatch, engine):
    """break_tools(names, error) makes those lookups raise (names=None: all). Engine-aware, call BEFORE make_runner."""

    def _apply(names: set[str] | None = None, error: str = "db hiccup") -> None:
        if engine == "openai-agents":
            import app.agent_sdk.runner as sdk_runner

            real_make = sdk_runner.make_lookups

            def patched(*a, **k):
                out = {}
                for name, (fn, schema) in real_make(*a, **k).items():
                    if names is None or name in names:
                        def boom(*_a, _e=error, **_k):
                            raise RuntimeError(_e)
                        out[name] = (boom, schema)
                    else:
                        out[name] = (fn, schema)
                return out

            monkeypatch.setattr(sdk_runner, "make_lookups", patched)
        else:
            import app.agent.nodes as nodes

            real = nodes.run_tool

            def flaky(tool, args, *a, **k):
                if names is None or tool.name in names:
                    raise RuntimeError(error)
                return real(tool, args, *a, **k)

            monkeypatch.setattr(nodes, "run_tool", flaky)

    return _apply
