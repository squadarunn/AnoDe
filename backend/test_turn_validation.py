"""Turn rules for the hunt tools, run against a real ADK ToolContext."""

import json

import pytest
from google.adk.agents.invocation_context import InvocationContext
from google.adk.sessions import InMemorySessionService, Session
from google.adk.tools import ToolContext

import agent


def make_tool_context(session_id="hunt"):
    """A real ToolContext over an in-memory session, without a model."""
    session = Session(app_name="anode_test", user_id="tester", id=session_id)
    invocation = InvocationContext(
        invocation_id=f"inv-{session_id}",
        agent=agent.anomaly_agent,
        session=session,
        session_service=InMemorySessionService(),
    )
    return ToolContext(invocation)


@pytest.fixture
def hunt():
    ctx = make_tool_context()
    agent.configure_investigation(scenario_id="checkout_latency", tool_context=ctx)
    agent.start_investigation(tool_context=ctx)
    return ctx


def snapshot(ctx):
    return json.dumps(ctx.state.to_dict(), sort_keys=True)


def refused_without_change(ctx, call):
    """The call must answer with an error and leave the stored hunt exactly as it was."""
    before = snapshot(ctx)
    assert "error" in call()
    assert snapshot(ctx) == before


def flag(hunt, ids=("m097",), severity="high", kind="spike"):
    return agent.analyst_flag_anomaly(list(ids), severity, kind, "flag", tool_context=hunt)


@pytest.mark.parametrize("action", ["confirm", "challenge", "dismiss", "close"])
def test_reviewer_cannot_rule_without_a_pending_flag(hunt, action):
    refused_without_change(hunt, lambda: agent.reviewer_respond(action, counter_severity="low", tool_context=hunt))


@pytest.mark.parametrize("ids", [[], ["x999"], ["m097", "m999"], "m097", [97]])
def test_invalid_reading_ids_never_enter_history(hunt, ids):
    refused_without_change(hunt, lambda: agent.analyst_flag_anomaly(ids, "high", "spike", "f", tool_context=hunt))


@pytest.mark.parametrize("severity", ["", "severe", "HIGH", None])
def test_invalid_severity_is_refused(hunt, severity):
    refused_without_change(hunt, lambda: flag(hunt, severity=severity))


def test_analyst_cannot_overwrite_a_pending_flag(hunt):
    flag(hunt)
    refused_without_change(hunt, lambda: flag(hunt, ids=["m130"], severity="medium", kind="drop"))


@pytest.mark.parametrize("action, counter", [
    ("unknown", None), ("challenge", None), ("challenge", "huge"), ("challenge", "high"),
])
def test_invalid_verdict_leaves_flag_pending(hunt, action, counter):
    flag(hunt)  # severity high, so a "high" challenge is no change
    refused_without_change(hunt, lambda: agent.reviewer_respond(action, counter_severity=counter, tool_context=hunt))


def test_reviewer_cannot_rule_twice(hunt):
    flag(hunt)
    agent.reviewer_respond("dismiss", tool_context=hunt)
    refused_without_change(hunt, lambda: agent.reviewer_respond("confirm", tool_context=hunt))


def test_confirmed_readings_cannot_be_flagged_again(hunt):
    flag(hunt)
    agent.reviewer_respond("confirm", tool_context=hunt)
    refused_without_change(hunt, lambda: flag(hunt))


def test_full_hunt_scores_against_the_answer_key(hunt):
    assert flag(hunt)["status"] == "flag_raised"
    assert agent.reviewer_respond("confirm", tool_context=hunt)["finding_number"] == 1
    flag(hunt, ids=[f"m{i:03d}" for i in range(60, 70)], severity="medium")       # flash sale
    assert agent.reviewer_respond("dismiss", tool_context=hunt)["action"] == "dismiss"
    flag(hunt, ids=[f"m{i:03d}" for i in range(155, 180)], severity="high", kind="drift")
    assert agent.reviewer_respond("challenge", counter_severity="critical", tool_context=hunt)["counter_severity"] == "critical"
    flag(hunt, ids=[f"m{i:03d}" for i in range(155, 180)], severity="critical", kind="drift")
    agent.reviewer_respond("confirm", tool_context=hunt)
    flag(hunt, ids=["m130"], severity="medium", kind="drop")
    result = agent.reviewer_respond("close", tool_context=hunt)

    assert result["outcome"] == "CASE_CLOSED"
    card = result["scorecard"]
    assert card["planted"] == 3 and card["caught"] == 2
    assert card["missed"][0]["first_id"] == "m130"   # flagged, but the reviewer closed first
    assert card["precision_pct"] == 100.0
    assert card["recall_pct"] == 66.7
    assert card["severity_matches"] == 2
    assert card["good_dismissals"] == 1
    state = agent.get_investigation_state(tool_context=hunt)
    assert state["status"] == "closed" and len(state["findings"]) == 2
    assert len(state["rounds"]) == 10


def test_running_out_of_rounds_closes_the_case(hunt):
    for i in range(10):
        flag(hunt, ids=[f"m{i:03d}"], severity="low", kind="other")
        result = agent.reviewer_respond("dismiss", tool_context=hunt)
    assert result["close_reason"] == "out_of_rounds"
    assert result["scorecard"]["caught"] == 0
    refused_without_change(hunt, lambda: flag(hunt))


def test_series_stats_never_leak_the_answer_key(hunt):
    stats = agent.get_series_stats(tool_context=hunt)
    assert stats["most_extreme"][0]["id"] in {"m097", "m098", "m099"}
    text = str(stats) + str(agent.get_available_scenarios(tool_context=hunt))
    assert "planted" not in text and "Payment provider" not in text
