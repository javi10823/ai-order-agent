"""Graph assembly (PLAN section 7)."""
from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from app.agent.nodes import make_nodes
from app.agent.state import AgentDeps, AgentState
from app.domain.schemas import ExecutionStatus


def _failed(state: AgentState) -> bool:
    return state.get("status") == ExecutionStatus.FAILED or state.get("error") is not None


def route_after_validate_input(state: AgentState) -> str:
    return END if _failed(state) else "interpret"


def route_after_interpret(state: AgentState) -> str:
    return END if _failed(state) else "resolve"


def route_after_resolve(state: AgentState) -> str:
    return END if _failed(state) else "validate"


def route_after_validate(state: AgentState) -> str:
    if _failed(state):
        return END
    return "clarify" if state.get("validation_errors") else "build_proposal"


def route_after_build_proposal(state: AgentState) -> str:
    return END if _failed(state) else "await_approval"


def route_after_approval(state: AgentState) -> str:
    """The ONLY edge into persist_order: an APPROVE for exactly the current proposal."""
    decision = state.get("approval_decision")
    proposal = state.get("order_proposal")
    if decision is None or proposal is None:
        return END
    if decision.decision == "REJECT":
        return "rejected"
    if (
        decision.decision == "APPROVE"
        and decision.proposal_version == proposal.version
        and decision.proposal_id == proposal.proposal_id
    ):
        return "persist_order"
    return END


def route_after_persist(state: AgentState) -> str:
    if state.get("status") == ExecutionStatus.PROCESSING and state.get("approval_decision") is None:
        return "build_proposal"  # stale: rebuild as version+1 and ask again
    return END


def build_graph(deps: AgentDeps) -> StateGraph:
    n = make_nodes(deps)
    g = StateGraph(AgentState)
    for name, fn in n.items():
        g.add_node(name, fn)
    g.add_edge(START, "validate_input")
    g.add_conditional_edges("validate_input", route_after_validate_input, ["interpret", END])
    g.add_conditional_edges("interpret", route_after_interpret, ["resolve", END])
    g.add_conditional_edges("resolve", route_after_resolve, ["validate", END])
    g.add_conditional_edges("validate", route_after_validate, ["clarify", "build_proposal", END])
    g.add_edge("clarify", "interpret")
    g.add_conditional_edges("build_proposal", route_after_build_proposal, ["await_approval", END])
    g.add_conditional_edges("await_approval", route_after_approval, ["rejected", "persist_order", END])
    g.add_edge("rejected", END)
    g.add_conditional_edges("persist_order", route_after_persist, ["build_proposal", END])
    return g
