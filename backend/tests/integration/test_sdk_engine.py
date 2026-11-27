"""Agents SDK engine specifics (the shared behaviour is covered by the engine-parametrized tests)."""
from __future__ import annotations

import sqlite3
import threading
from decimal import Decimal

from sqlalchemy import func, select

from app.agent_sdk.bridge import BridgeModel
from app.agent_sdk.runner import SdkAgentRunner
from app.domain.models import Order
from app.domain.schemas import ApprovalDecision, ExecutionStatus
from tests.conftest import FROZEN_TODAY
from tests.fakes import ScriptedChatModel, lookup_turn
from tests.integration.test_agent_flow import SPANISH_MESSAGE, spanish_request


def _runner(settings, sf, **kw):
    fake = ScriptedChatModel(structured=[spanish_request()], tool_turns=[lookup_turn("Distribuidora Norte", ["Brasil", "Colombia", "Etiopía"])])
    return SdkAgentRunner(settings, sf, lambda: BridgeModel(fake), today=lambda: FROZEN_TODAY, **kw)


def _count(sf):
    with sf() as s:
        return s.scalar(select(func.count()).select_from(Order))


def test_state_survives_a_new_runner_on_the_same_file(settings, session_factory):
    a = _runner(settings, session_factory)
    r = a.run(SPANISH_MESSAGE)
    a.close()
    b = _runner(settings, session_factory)
    again = b.get(r.execution_id)
    assert again.status == ExecutionStatus.AWAITING_APPROVAL
    assert again.proposal.final_payable_amount == Decimal("666.00")
    assert [e.seq for e in again.events] == list(range(1, len(again.events) + 1))
    b.close()


def test_two_workers_approving_the_same_proposal_create_one_order(settings, session_factory):
    a, b = _runner(settings, session_factory), _runner(settings, session_factory)  # two "processes", one store
    r = a.run(SPANISH_MESSAGE)
    d = ApprovalDecision(execution_id=r.execution_id, proposal_id=r.proposal.proposal_id, proposal_version=1, decision="APPROVE")
    results: list = []
    errors: list = []

    def go(runner):
        try:
            results.append(runner.resume_decision(r.execution_id, d))
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    ts = [threading.Thread(target=go, args=(x,)) for x in (a, b)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert _count(session_factory) == 1  # unique execution_id: the second write is idempotent
    assert all(x.status == ExecutionStatus.COMPLETED for x in results), (results, errors)
    a.close()
    b.close()


def test_no_langchain_langgraph_or_langsmith_is_imported_by_the_sdk_engine():
    import subprocess
    import sys

    code = (
        "import sys, app.main, app.agent_sdk.runner;"
        "bad=sorted({m.split('.')[0] for m in sys.modules if m.split('.')[0] in ('langgraph','langsmith','langchain','langchain_core','langchain_openai')});"
        "print('BAD:'+','.join(bad))"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip() == "BAD:"


def test_executions_table_is_the_only_checkpoint(settings, session_factory):
    r = _runner(settings, session_factory)
    r.run(SPANISH_MESSAGE)
    con = sqlite3.connect(settings.checkpoint_path)
    tables = {t[0] for t in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "sdk_executions" in tables and "checkpoints" not in tables
    r.close()
