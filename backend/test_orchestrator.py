"""Two-agent orchestrator, with scripted replies in place of Gemini."""

import json

from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.genai import types

from agents.orchestrator import (
    InvestigationOrchestrator,
    parse_analyst_response,
    parse_reviewer_response,
)
from config.scenarios import get_scenario

ANALYST_SCRIPT = [
    {"record_ids": ["s070", "s071", "s072", "s073"], "severity": "high", "kind": "spike",
     "message": "Freezer warmed by 8 degrees in 40 minutes."},
    {"record_ids": ["s036", "s037", "s038"], "severity": "medium", "kind": "spike",
     "message": "Another warm bump at 6 AM."},
    {"record_ids": [f"s{i:03d}" for i in range(100, 116)], "severity": "medium", "kind": "flatline",
     "message": "Sixteen identical readings. The sensor looks stuck."},
    {"record_ids": [], "done": True, "message": "That covers it."},
]
REVIEWER_SCRIPT = [
    {"action": "confirm", "message": "Door left open. Real."},
    {"action": "dismiss", "message": "That's the defrost cycle."},
    {"action": "confirm", "message": "Good catch."},
]


class ScriptedModel(BaseLlm):
    """Replies with the next scripted line for whichever agent is asking."""

    model: str = "scripted"

    async def generate_content_async(self, llm_request, stream=False):
        instruction = str(llm_request.config.system_instruction or "")
        script = ANALYST_SCRIPT if "You are the ANALYST" in instruction else REVIEWER_SCRIPT
        turn = sum(1 for c in llm_request.contents if c.role == "model")
        reply = json.dumps(script[min(turn, len(script) - 1)])
        yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text=reply)]))


def test_two_agent_hunt_runs_end_to_end_and_scores():
    orchestrator = InvestigationOrchestrator(
        get_scenario("cold_storage"), "hunch_player", "runbook_reader", model=ScriptedModel())
    events = list(orchestrator.run_hunt_sync())
    kinds = [e["type"] for e in events]
    assert kinds == ["start", "flag", "verdict", "flag", "verdict", "flag", "verdict", "analyst_done", "end"]
    card = events[-1]["scorecard"]
    assert card["caught"] == 2 and card["planted"] == 2
    assert card["precision_pct"] == 100.0 and card["recall_pct"] == 100.0
    assert card["good_dismissals"] == 1
    assert events[-1]["status"] == "analyst_done"


def test_parsers_drop_unknown_ids_and_fall_back_safely():
    flag = parse_analyst_response('{"record_ids": ["s070", "zz1"], "severity": "SEVERE"}', {"s070"})
    assert flag["record_ids"] == ["s070"] and flag["severity"] == "medium"
    loose = parse_analyst_response("I think s070 and s071 are off", {"s070", "s071"})
    assert loose["record_ids"] == ["s070", "s071"]
    assert parse_reviewer_response('{"action": "challenge"}')["action"] == "dismiss"
    assert parse_reviewer_response("I'll challenge that, it's low at most")["counter_severity"] == "low"
