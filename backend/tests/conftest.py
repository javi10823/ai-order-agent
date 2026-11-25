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


@pytest.fixture
def make_runner(settings, session_factory):
    """Factory: make_runner(fake) -> AgentRunner on this test's temp DB + checkpoint file."""
    created: list[AgentRunner] = []

    def _make(fake: ScriptedChatModel) -> AgentRunner:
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
