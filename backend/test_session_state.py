"""Session ownership through the real ADK runner and registered tools."""

import asyncio
import json

from google.adk.agents import LlmAgent
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.adk.runners import InMemoryRunner
from google.genai import types

import agent


class ToolCallModel(BaseLlm):
    """Stands in for Gemini: turns a JSON user message into one tool call."""

    model: str = "test-tool-calls"

    async def generate_content_async(self, llm_request, stream=False):
        latest = llm_request.contents[-1]
        if any(part.function_response for part in latest.parts):
            content = types.Content(role="model", parts=[types.Part(text="Done")])
        else:
            request = json.loads(latest.parts[0].text)
            content = types.Content(role="model", parts=[types.Part(
                function_call=types.FunctionCall(name=request["name"], args=request["args"])
            )])
        yield LlmResponse(content=content)


async def invoke(runner, session_id, name, **args):
    message = types.Content(role="user", parts=[types.Part(text=json.dumps({"name": name, "args": args}))])
    responses = []
    async for event in runner.run_async(user_id="hunt_user", session_id=session_id, new_message=message):
        for part in event.content.parts if event.content else []:
            if part.function_response:
                responses.append(part.function_response.response)
    assert len(responses) == 1
    return responses[0]


def make_agent(name):
    return LlmAgent(name=name, model=ToolCallModel(), tools=agent.anomaly_agent.tools)


def test_interleaved_sessions_keep_their_own_flags_and_findings():
    async def run():
        async with InMemoryRunner(agent=make_agent("HuntSessionTest"), app_name="anomaly_test") as runner:
            for session_id in ("shop", "freezer", "new"):
                await runner.session_service.create_session(
                    app_name="anomaly_test", user_id="hunt_user", session_id=session_id)
            await invoke(runner, "shop", "configure_investigation", scenario_id="checkout_latency")
            await invoke(runner, "shop", "start_investigation")
            await invoke(runner, "shop", "analyst_flag_anomaly", record_ids=["m098"],
                         severity="high", kind="spike", message="shop flag")
            await invoke(runner, "freezer", "configure_investigation",
                         scenario_id="cold_storage", analyst_personality="hunch_player")
            fresh = await invoke(runner, "new", "get_investigation_state")
            assert fresh["status"] == "setup" and fresh["rounds"] == []
            assert "error" in await invoke(runner, "new", "reviewer_respond", action="confirm")

            shop = await invoke(runner, "shop", "get_investigation_state")
            assert shop["status"] == "investigating"
            assert shop["rounds"][0]["record_ids"] == ["m098"]
            await invoke(runner, "freezer", "start_investigation")
            await invoke(runner, "freezer", "analyst_flag_anomaly",
                         record_ids=[f"s{i:03d}" for i in range(100, 116)],
                         severity="medium", kind="flatline", message="stuck sensor")
            confirmed = await invoke(runner, "shop", "reviewer_respond", action="confirm")
            assert confirmed["finding_number"] == 1
            freezer = await invoke(runner, "freezer", "get_investigation_state")
            assert freezer["status"] == "investigating" and freezer["findings"] == []
            assert len(freezer["rounds"]) == 1

            await invoke(runner, "freezer", "configure_investigation")
            shop = await invoke(runner, "shop", "get_investigation_state")
            assert shop["findings"][0]["record_ids"] == ["m098"]
            assert len(shop["rounds"]) == 2

    asyncio.run(run())


def test_session_state_survives_restoring_a_json_snapshot_in_a_new_runner():
    async def run():
        hunt_agent = make_agent("HuntPersistenceTest")
        async with InMemoryRunner(agent=hunt_agent, app_name="anomaly_test") as runner:
            await runner.session_service.create_session(
                app_name="anomaly_test", user_id="hunt_user", session_id="shop")
            await invoke(runner, "shop", "configure_investigation", scenario_id="checkout_latency")
            await invoke(runner, "shop", "start_investigation")
            await invoke(runner, "shop", "analyst_flag_anomaly", record_ids=["m130"],
                         severity="medium", kind="drop", message="gap")
            stored = await runner.session_service.get_session(
                app_name="anomaly_test", user_id="hunt_user", session_id="shop")
            saved_state = json.loads(json.dumps(stored.state))

        async with InMemoryRunner(agent=hunt_agent, app_name="anomaly_test") as restored:
            await restored.session_service.create_session(
                app_name="anomaly_test", user_id="hunt_user", session_id="shop", state=saved_state)
            current = await invoke(restored, "shop", "get_investigation_state")
            assert current["rounds"][0]["record_ids"] == ["m130"]
            result = await invoke(restored, "shop", "reviewer_respond", action="close")
            assert result["scorecard"]["caught"] == 0   # closed before confirming
            assert result["outcome"] == "CASE_CLOSED"

    asyncio.run(run())
