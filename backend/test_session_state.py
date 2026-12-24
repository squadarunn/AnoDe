"""Session ownership through the real ADK runner and registered tools."""

import asyncio
import json

from google.adk.agents import LlmAgent
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.adk.runners import InMemoryRunner
from google.genai import types

import agent


class ScriptedToolModel(BaseLlm):
    """Stands in for Gemini.

    Each user message reads "tool_name {json args}". The model answers with
    that one tool call, then with a short text once the tool has replied.
    """

    model: str = "scripted-tools"

    async def generate_content_async(self, llm_request, stream=False):
        last = llm_request.contents[-1]
        tool_replied = any(p.function_response for p in last.parts)
        if tool_replied:
            part = types.Part(text="ok")
        else:
            name, _, raw_args = last.parts[0].text.partition(" ")
            part = types.Part(function_call=types.FunctionCall(name=name, args=json.loads(raw_args or "{}")))
        yield LlmResponse(content=types.Content(role="model", parts=[part]))


async def call_tool(runner, session_id, tool, **args):
    """Send one tool request through the runner and return the tool's answer."""
    prompt = types.Content(role="user", parts=[types.Part(text=f"{tool} {json.dumps(args)}")])
    answers = [
        part.function_response.response
        async for event in runner.run_async(user_id="hunt_user", session_id=session_id, new_message=prompt)
        for part in (event.content.parts if event.content else [])
        if part.function_response
    ]
    assert len(answers) == 1, answers
    return answers[0]


def make_agent(name):
    return LlmAgent(name=name, model=ScriptedToolModel(), tools=agent.anomaly_agent.tools)


def test_interleaved_sessions_keep_their_own_flags_and_findings():
    async def run():
        async with InMemoryRunner(agent=make_agent("HuntSessionTest"), app_name="anomaly_test") as runner:
            for session_id in ("shop", "freezer", "new"):
                await runner.session_service.create_session(
                    app_name="anomaly_test", user_id="hunt_user", session_id=session_id)
            await call_tool(runner, "shop", "configure_investigation", scenario_id="checkout_latency")
            await call_tool(runner, "shop", "start_investigation")
            await call_tool(runner, "shop", "analyst_flag_anomaly", record_ids=["m098"],
                         severity="high", kind="spike", message="shop flag")
            await call_tool(runner, "freezer", "configure_investigation",
                         scenario_id="cold_storage", analyst_personality="hunch_player")
            fresh = await call_tool(runner, "new", "get_investigation_state")
            assert fresh["status"] == "setup" and fresh["rounds"] == []
            assert "error" in await call_tool(runner, "new", "reviewer_respond", action="confirm")

            shop = await call_tool(runner, "shop", "get_investigation_state")
            assert shop["status"] == "investigating"
            assert shop["rounds"][0]["record_ids"] == ["m098"]
            await call_tool(runner, "freezer", "start_investigation")
            await call_tool(runner, "freezer", "analyst_flag_anomaly",
                         record_ids=[f"s{i:03d}" for i in range(100, 116)],
                         severity="medium", kind="flatline", message="stuck sensor")
            confirmed = await call_tool(runner, "shop", "reviewer_respond", action="confirm")
            assert confirmed["finding_number"] == 1
            freezer = await call_tool(runner, "freezer", "get_investigation_state")
            assert freezer["status"] == "investigating" and freezer["findings"] == []
            assert len(freezer["rounds"]) == 1

            await call_tool(runner, "freezer", "configure_investigation")
            shop = await call_tool(runner, "shop", "get_investigation_state")
            assert shop["findings"][0]["record_ids"] == ["m098"]
            assert len(shop["rounds"]) == 2

    asyncio.run(run())


def test_a_hunt_carries_on_after_its_session_is_saved_and_reloaded():
    async def run():
        hunt_agent = make_agent("HuntPersistenceTest")
        async with InMemoryRunner(agent=hunt_agent, app_name="anomaly_test") as runner:
            await runner.session_service.create_session(
                app_name="anomaly_test", user_id="hunt_user", session_id="shop")
            await call_tool(runner, "shop", "configure_investigation", scenario_id="checkout_latency")
            await call_tool(runner, "shop", "start_investigation")
            await call_tool(runner, "shop", "analyst_flag_anomaly", record_ids=["m130"],
                         severity="medium", kind="drop", message="gap")
            stored = await runner.session_service.get_session(
                app_name="anomaly_test", user_id="hunt_user", session_id="shop")
            saved_state = json.loads(json.dumps(stored.state))

        async with InMemoryRunner(agent=hunt_agent, app_name="anomaly_test") as restored:
            await restored.session_service.create_session(
                app_name="anomaly_test", user_id="hunt_user", session_id="shop", state=saved_state)
            current = await call_tool(restored, "shop", "get_investigation_state")
            assert current["rounds"][0]["record_ids"] == ["m130"]
            result = await call_tool(restored, "shop", "reviewer_respond", action="close")
            assert result["scorecard"]["caught"] == 0   # closed before confirming
            assert result["outcome"] == "CASE_CLOSED"

    asyncio.run(run())
