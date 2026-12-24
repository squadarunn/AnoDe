"""Orchestrator that runs a hunt between separate analyst and reviewer agents.

agent.py has one agent play both roles through tools (best for the live UI).
This module is the other way to run it: two independent agents, each with its
own instructions and memory, passing turns through the orchestrator. Use it for
headless runs and batch comparisons of personalities.

    cd backend
    python -m agents.orchestrator --scenario cold_storage --analyst hunch_player --reviewer hard_skeptic
"""

import asyncio
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Generator, Literal, Optional

from google.adk.runners import InMemoryRunner
from google.genai import types

from config.personalities import get_personality_prompt
from config.scenarios import (
    SEVERITIES,
    flatline_runs,
    generate_series,
    robust_scores,
    score_findings,
    seasonal_scores,
)

from .analyst_agent import create_analyst_agent
from .reviewer_agent import create_reviewer_agent


# ============================================================================
# HUNT STATE
# ============================================================================

@dataclass
class HuntRound:
    """One flag and its verdict."""
    round_number: int
    record_ids: list[str] = field(default_factory=list)
    severity: Optional[str] = None
    kind: str = ""
    analyst_message: str = ""
    analyst_reasoning: str = ""
    reviewer_action: Optional[str] = None  # "confirm", "challenge", "dismiss", "close"
    counter_severity: Optional[str] = None
    reviewer_message: str = ""
    reviewer_reasoning: str = ""
    timestamp: datetime = field(default_factory=datetime.now)


@dataclass
class HuntState:
    """Full state of the hunt."""
    scenario_id: str
    status: Literal["ongoing", "closed_by_reviewer", "analyst_done", "out_of_rounds"] = "ongoing"
    rounds: list[HuntRound] = field(default_factory=list)
    max_rounds: int = 10

    @property
    def round_count(self) -> int:
        return len(self.rounds)

    @property
    def is_complete(self) -> bool:
        return self.status != "ongoing"

    @property
    def findings(self) -> list[dict]:
        return [self._as_flag(r) for r in self.rounds if r.reviewer_action == "confirm"]

    @property
    def dismissed(self) -> list[dict]:
        return [self._as_flag(r) for r in self.rounds if r.reviewer_action == "dismiss"]

    @staticmethod
    def _as_flag(r: HuntRound) -> dict:
        return {"round": r.round_number, "record_ids": r.record_ids,
                "severity": r.severity, "kind": r.kind}

    def get_hunt_history(self) -> str:
        """Format the hunt history for agent context."""
        if not self.rounds:
            return "No flags yet. This is the opening round."
        lines = []
        for r in self.rounds:
            ids = ", ".join(r.record_ids[:6]) + (" ..." if len(r.record_ids) > 6 else "")
            lines.append(f"Round {r.round_number}:")
            if r.record_ids:
                lines.append(f"  Analyst flagged [{ids}] as {r.kind}, severity {r.severity}")
                lines.append(f"  Analyst said: \"{r.analyst_message}\"")
            if r.reviewer_action:
                verdict = {
                    "confirm": "CONFIRMED",
                    "challenge": f"challenged, suggests {r.counter_severity}",
                    "dismiss": "dismissed as a false alarm",
                    "close": "closed the case",
                }.get(r.reviewer_action, r.reviewer_action)
                lines.append(f"  Reviewer {verdict}")
                if r.reviewer_message:
                    lines.append(f"  Reviewer said: \"{r.reviewer_message}\"")
            lines.append("")
        return "\n".join(lines)


# ============================================================================
# RESPONSE PARSERS
# ============================================================================

def _extract_json(text: str) -> Optional[dict]:
    if "{" not in text or "}" not in text:
        return None
    try:
        data = json.loads(text[text.find("{"): text.rfind("}") + 1])
        return data if isinstance(data, dict) else None
    except (json.JSONDecodeError, ValueError):
        return None


def parse_analyst_response(response_text: str, valid_ids: set[str]) -> dict:
    """Parse the analyst's reply into a flag. Unknown ids are dropped."""
    data = _extract_json(response_text) or {}
    ids = data.get("record_ids")
    if not isinstance(ids, list):
        ids = re.findall(r"\b[a-z]\d{3}\b", response_text)
    ids = [i for i in dict.fromkeys(str(x) for x in ids) if i in valid_ids]
    severity = str(data.get("severity", "medium")).lower()
    return {
        "record_ids": ids,
        "severity": severity if severity in SEVERITIES else "medium",
        "kind": str(data.get("kind", "other")),
        "message": str(data.get("message", response_text[:500])),
        "reasoning": str(data.get("reasoning", "")),
        "done": bool(data.get("done", False)),
    }


def parse_reviewer_response(response_text: str) -> dict:
    """Parse the reviewer's reply into a verdict."""
    data = _extract_json(response_text)
    if data is not None:
        action = str(data.get("action", "dismiss")).lower()
        counter = data.get("counter_severity")
    else:
        lower = response_text.lower()
        action = next((a for a in ("close", "confirm", "challenge", "dismiss") if a in lower), "dismiss")
        counter = next((s for s in SEVERITIES if s in lower), None)
        data = {}
    if action not in ("confirm", "challenge", "dismiss", "close"):
        action = "dismiss"
    if action == "challenge" and counter not in SEVERITIES:
        action = "dismiss"
    return {
        "action": action,
        "counter_severity": counter if action == "challenge" else None,
        "message": str(data.get("message", response_text[:500])),
        "reasoning": str(data.get("reasoning", "")),
    }


# ============================================================================
# HUNT ORCHESTRATOR
# ============================================================================

class InvestigationOrchestrator:
    """Runs a hunt between an analyst agent and a reviewer agent."""

    def __init__(
        self,
        scenario: dict,
        analyst_personality: str = "",
        reviewer_personality: str = "",
        max_rounds: Optional[int] = None,
        model: Any = "gemini-3.8-flash",
    ):
        """model can be a model name or an ADK BaseLlm (tests pass a scripted one)."""
        self.scenario = scenario
        self.max_rounds = max_rounds or scenario["max_rounds"]
        self.points = robust_scores(generate_series(scenario))
        self.valid_ids = {p["id"] for p in self.points}

        self.analyst_agent = create_analyst_agent(
            scenario, get_personality_prompt("analyst", analyst_personality), model)
        self.reviewer_agent = create_reviewer_agent(
            scenario, get_personality_prompt("reviewer", reviewer_personality), model)

        self.analyst_runner = InMemoryRunner(agent=self.analyst_agent, app_name="hunt_analyst")
        self.reviewer_runner = InMemoryRunner(agent=self.reviewer_agent, app_name="hunt_reviewer")
        self.analyst_session_id = "analyst_session"
        self.reviewer_session_id = "reviewer_session"

        self.state = HuntState(scenario_id=scenario["id"], max_rounds=self.max_rounds)

    def _data_table(self) -> str:
        extreme = sorted(self.points, key=lambda p: abs(p["robust_z"]), reverse=True)[:10]
        runs = flatline_runs(self.points)
        seasonal = ""
        if self.scenario["dataset"].get("daily_cycle"):
            odd = sorted(seasonal_scores(self.points, 24, weekend_from=5), key=lambda p: abs(p["seasonal_z"]), reverse=True)[:10]
            seasonal = "\nMost unusual for the time of day: " + ", ".join(
                f"{p['id']}={p['value']} (usual {p['same_slot_median']}, z {p['seasonal_z']})" for p in odd)
        values = " ".join(f"{p['id']}={p['value']}" for p in self.points)
        return (
            "Most extreme readings (robust z): "
            + ", ".join(f"{p['id']}={p['value']} (z {p['robust_z']})" for p in extreme)
            + seasonal
            + f"\nRuns of identical readings: {runs or 'none'}"
            + f"\nAll readings: {values}"
        )

    async def _run_agent(self, runner: InMemoryRunner, session_id: str, prompt: str) -> str:
        """Run an agent once and return its final text."""
        session = await runner.session_service.get_session(
            app_name=runner.app_name, user_id="hunt", session_id=session_id)
        if session is None:
            await runner.session_service.create_session(
                app_name=runner.app_name, user_id="hunt", session_id=session_id)
        content = types.Content(role="user", parts=[types.Part(text=prompt)])
        text = ""
        async for event in runner.run_async(user_id="hunt", session_id=session_id, new_message=content):
            if event.is_final_response() and event.content and event.content.parts:
                text = (event.content.parts[0].text or "").strip()
        return text

    async def _get_analyst_flag(self) -> dict:
        prompt = f"""
=== HUNT STATUS ===
Round {self.state.round_count + 1} of {self.max_rounds}

=== DATA ===
{self._data_table()}

=== HISTORY ===
{self.state.get_hunt_history()}

=== YOUR TURN ===
Flag the next finding, or set "done": true if you think everything is covered.
"""
        reply = await self._run_agent(self.analyst_runner, self.analyst_session_id, prompt)
        return parse_analyst_response(reply, self.valid_ids)

    async def _get_reviewer_verdict(self, flag: dict) -> dict:
        prompt = f"""
=== HUNT STATUS ===
Round {self.state.round_count} of {self.max_rounds}

=== DATA ===
{self._data_table()}

=== HISTORY ===
{self.state.get_hunt_history()}

=== THE ANALYST'S CURRENT FLAG ===
Readings: {flag['record_ids']}
Kind: {flag['kind']} · Severity: {flag['severity']}
What they said: "{flag['message']}"

=== YOUR TURN ===
Rule on this flag: confirm, challenge (with counter_severity), dismiss, or close.
"""
        reply = await self._run_agent(self.reviewer_runner, self.reviewer_session_id, prompt)
        return parse_reviewer_response(reply)

    async def run(self) -> list[dict]:
        """Run the whole hunt and return the events in order."""
        events = [{"type": "start", "scenario": self.scenario["title"], "max_rounds": self.max_rounds}]
        while not self.state.is_complete:
            flag = await self._get_analyst_flag()
            if flag["done"] or not flag["record_ids"]:
                self.state.status = "analyst_done"
                events.append({"type": "analyst_done", "message": flag["message"]})
                break
            r = HuntRound(
                round_number=self.state.round_count + 1,
                record_ids=flag["record_ids"], severity=flag["severity"], kind=flag["kind"],
                analyst_message=flag["message"], analyst_reasoning=flag["reasoning"],
            )
            self.state.rounds.append(r)
            events.append({"type": "flag", "round": r.round_number, **flag})

            verdict = await self._get_reviewer_verdict(flag)
            r.reviewer_action = verdict["action"]
            r.counter_severity = verdict["counter_severity"]
            r.reviewer_message = verdict["message"]
            r.reviewer_reasoning = verdict["reasoning"]
            events.append({"type": "verdict", "round": r.round_number, **verdict})

            if verdict["action"] == "close":
                self.state.status = "closed_by_reviewer"
            elif self.state.round_count >= self.max_rounds:
                self.state.status = "out_of_rounds"

        events.append({"type": "end", **self.get_summary()})
        return events

    def run_hunt_sync(self) -> Generator[dict, None, None]:
        """Run the whole hunt synchronously, yielding events."""
        yield from asyncio.run(self.run())

    def get_summary(self) -> dict:
        return {
            "scenario": self.scenario["title"],
            "status": self.state.status,
            "rounds": self.state.round_count,
            "findings": self.state.findings,
            "scorecard": score_findings(self.scenario, self.state.findings, self.state.dismissed),
        }


if __name__ == "__main__":
    import argparse
    import os

    from dotenv import load_dotenv

    from config.scenarios import get_scenario

    load_dotenv()
    parser = argparse.ArgumentParser(description="Run one headless anomaly hunt")
    parser.add_argument("--scenario", default="checkout_latency")
    parser.add_argument("--analyst", default="statistician")
    parser.add_argument("--reviewer", default="runbook_reader")
    args = parser.parse_args()

    orchestrator = InvestigationOrchestrator(
        get_scenario(args.scenario), args.analyst, args.reviewer,
        model=os.getenv("GEMINI_MODEL", "gemini-3.8-flash"),
    )
    for event in orchestrator.run_hunt_sync():
        print(json.dumps(event, default=str))
