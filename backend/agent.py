"""
AnoDe - Backend Agent (multi-agent anomaly hunt)

An ADK agent, wrapped with AG-UI middleware, that runs a live anomaly hunt:
an Analyst flags suspicious readings in a made-up dataset and a Reviewer
confirms, challenges or dismisses each flag. At the end the confirmed findings
are scored against the dataset's hidden answer key.
"""

import json
import os
from dataclasses import asdict, dataclass, field, fields
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from google.adk.agents import LlmAgent
from google.adk.tools import FunctionTool, ToolContext

from config.personalities import (
    ANALYST_PERSONALITIES,
    REVIEWER_PERSONALITIES,
)
from config.scenarios import (
    SCENARIOS,
    SEVERITIES,
    flatline_runs,
    generate_series,
    get_scenario,
    robust_scores,
    score_findings,
    seasonal_scores,
)

load_dotenv()  # reads backend/.env if present

MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
STATE_KEY = "investigation"


# ============================================================================
# INVESTIGATION STATE (shared between tools within one ADK session)
# ============================================================================

@dataclass
class InvestigationState:
    """One anomaly hunt, as stored in the ADK session under STATE_KEY."""

    scenario_id: str = "night_logins"
    analyst_personality: str = "statistician"
    reviewer_personality: str = "runbook_reader"
    status: str = "setup"  # setup -> ready -> investigating -> closed
    current_round: int = 0
    max_rounds: int = 10
    rounds: list = field(default_factory=list)
    findings: list = field(default_factory=list)   # flags the reviewer confirmed
    dismissed: list = field(default_factory=list)  # flags the reviewer dismissed
    close_reason: Optional[str] = None
    scorecard: Optional[dict] = None

    @classmethod
    def from_session(cls, saved: Optional[dict]) -> "InvestigationState":
        if not saved:
            return cls()
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in json.loads(json.dumps(saved)).items() if k in known})

    def to_session(self) -> dict:
        # Plain JSON types only: the session store and the AG-UI stream both need them.
        return json.loads(json.dumps(asdict(self)))


def _load_state(tool_context: Optional[ToolContext]) -> InvestigationState:
    if tool_context is None:
        raise ValueError("The hunt tools need the ADK ToolContext to find their session")
    return InvestigationState.from_session(tool_context.state.get(STATE_KEY))


def _save_state(tool_context: ToolContext, state: InvestigationState):
    tool_context.state[STATE_KEY] = state.to_session()


def _close(state: InvestigationState, reason: str):
    state.status = "closed"
    state.close_reason = reason
    state.scorecard = score_findings(get_scenario(state.scenario_id), state.findings, state.dismissed)


def _valid_ids(scenario_id: str) -> set[str]:
    return {p["id"] for p in generate_series(get_scenario(scenario_id))}


# ============================================================================
# INVESTIGATION TOOLS
# ============================================================================

def configure_investigation(
    scenario_id: str = "night_logins",
    analyst_personality: str = "statistician",
    reviewer_personality: str = "runbook_reader",
    tool_context: Optional[ToolContext] = None,
) -> dict:
    """
    Configure the hunt: which dataset, which analyst, which reviewer.

    Args:
        scenario_id: night_logins, checkout_latency or cold_storage
        analyst_personality: alarm_bell, statistician, hunch_player or baseline_keeper
        reviewer_personality: hard_skeptic, runbook_reader, weary_on_call or big_picture_lead

    Returns:
        Configuration summary
    """
    if scenario_id not in SCENARIOS:
        return {"error": f"Unknown scenario. Pick one of {list(SCENARIOS)}"}
    if analyst_personality not in ANALYST_PERSONALITIES:
        return {"error": f"Unknown analyst. Pick one of {list(ANALYST_PERSONALITIES)}"}
    if reviewer_personality not in REVIEWER_PERSONALITIES:
        return {"error": f"Unknown reviewer. Pick one of {list(REVIEWER_PERSONALITIES)}"}

    scenario = get_scenario(scenario_id)
    analyst_p = ANALYST_PERSONALITIES[analyst_personality]
    reviewer_p = REVIEWER_PERSONALITIES[reviewer_personality]
    _load_state(tool_context)  # checks the context; a new setup replaces any old hunt
    state = InvestigationState(
        scenario_id=scenario_id,
        analyst_personality=analyst_personality,
        reviewer_personality=reviewer_personality,
        max_rounds=scenario["max_rounds"],
        status="ready",
    )
    _save_state(tool_context, state)

    ds = scenario["dataset"]
    return {
        "status": "configured",
        "scenario": {
            "id": scenario_id,
            "title": scenario["title"],
            "dataset": ds["name"],
            "unit": ds["unit"],
            "points": ds["points"],
            "max_rounds": scenario["max_rounds"],
        },
        "analyst": {"name": analyst_p["name"], "emoji": analyst_p["emoji"]},
        "reviewer": {"name": reviewer_p["name"], "emoji": reviewer_p["emoji"]},
        "reviewer_briefing": scenario["reviewer_context"],
    }


def start_investigation(tool_context: Optional[ToolContext] = None) -> dict:
    """
    Start the hunt.

    Returns:
        Opening state and the analyst's briefing
    """
    state = _load_state(tool_context)
    if state.status != "ready":
        return {"error": "Please configure the hunt first using configure_investigation"}

    scenario = get_scenario(state.scenario_id)
    state.status = "investigating"
    state.current_round = 1
    _save_state(tool_context, state)

    return {
        "status": "started",
        "round": 1,
        "scenario": scenario["title"],
        "dataset": scenario["dataset"]["name"],
        "analyst_briefing": scenario["analyst_context"],
        "message": f"🔎 THE HUNT BEGINS! Something is hiding in the {scenario['dataset']['name'].lower()}.",
    }


def get_series_stats(top_n: int = 10, tool_context: Optional[ToolContext] = None) -> dict:
    """
    Get the dataset with simple statistics both agents can cite.

    Args:
        top_n: How many of the most extreme readings to list (1-30)

    Returns:
        Median-based scores for the most extreme readings, runs of identical
        readings, and every reading's value
    """
    state = _load_state(tool_context)
    scenario = get_scenario(state.scenario_id)
    scored = robust_scores(generate_series(scenario))
    top_n = max(1, min(int(top_n) if isinstance(top_n, int) else 10, 30))
    extreme = sorted(scored, key=lambda p: abs(p["robust_z"]), reverse=True)[:top_n]
    seasonal = None
    if scenario["dataset"].get("daily_cycle"):
        seasonal = sorted(seasonal_scores(scored, 24, weekend_from=5), key=lambda p: abs(p["seasonal_z"]), reverse=True)[:top_n]
    return {
        "dataset": scenario["dataset"]["name"],
        "unit": scenario["dataset"]["unit"],
        "interval": scenario["dataset"]["interval"],
        "most_extreme": extreme,
        "most_unusual_for_time_of_day": seasonal,
        "identical_runs": flatline_runs(scored),
        "values": [[p["id"], p["value"]] for p in scored],
        "note": "robust_z = distance from the median in MAD units; above 3.5 is worth a look. "
                "It can't see slow drift or a stuck sensor.",
    }


def analyst_flag_anomaly(
    record_ids: list[str],
    severity: str,
    kind: str,
    message: str,
    reasoning: str = "",
    tool_context: Optional[ToolContext] = None,
) -> dict:
    """
    The analyst flags one or more readings as an anomaly.

    Args:
        record_ids: Ids of the readings in this finding, e.g. ["m097", "m098"]
        severity: low, medium, high or critical
        kind: spike, drop, drift, flatline or other
        message: What the analyst says to the reviewer
        reasoning: Internal reasoning for this flag

    Returns:
        Flag details and status
    """
    state = _load_state(tool_context)
    if state.status != "investigating":
        return {"error": "Hunt not in progress"}
    if not isinstance(record_ids, list) or not record_ids or not all(isinstance(r, str) for r in record_ids):
        return {"error": "record_ids must be a non-empty list of reading ids"}
    if len(record_ids) > 60:
        return {"error": "Flag at most 60 readings at a time"}
    unknown = [r for r in record_ids if r not in _valid_ids(state.scenario_id)]
    if unknown:
        return {"error": f"Unknown reading ids: {unknown[:5]}"}
    if severity not in SEVERITIES:
        return {"error": f"Severity must be one of {list(SEVERITIES)}"}
    if state.rounds and state.rounds[-1]["type"] == "analyst_flag":
        return {"error": "Wait for the reviewer to rule on the current flag"}
    already = {r for f in state.findings for r in f["record_ids"]}
    if set(record_ids) <= already:
        return {"error": "Those readings are already in a confirmed finding"}

    analyst_p = ANALYST_PERSONALITIES[state.analyst_personality]
    round_data = {
        "round": state.current_round,
        "type": "analyst_flag",
        "record_ids": list(dict.fromkeys(record_ids)),
        "severity": severity,
        "kind": kind,
        "message": message,
        "reasoning": reasoning,
        "analyst_name": analyst_p["name"],
        "analyst_emoji": analyst_p["emoji"],
    }
    state.rounds.append(round_data)
    _save_state(tool_context, state)

    return {
        "status": "flag_raised",
        "round": state.current_round,
        "record_ids": round_data["record_ids"],
        "severity": severity,
        "kind": kind,
        "message": message,
        "analyst": f"{analyst_p['emoji']} {analyst_p['name']}",
    }


def reviewer_respond(
    action: str,
    counter_severity: Optional[str] = None,
    message: str = "",
    reasoning: str = "",
    tool_context: Optional[ToolContext] = None,
) -> dict:
    """
    The reviewer rules on the analyst's current flag.

    Args:
        action: One of 'confirm', 'challenge', 'dismiss', 'close'
            confirm   - it's real; it becomes a finding
            challenge - maybe real, but at a different severity (give counter_severity)
            dismiss   - false alarm
            close     - end the hunt now (the current flag is left unconfirmed)
        counter_severity: If challenging, the severity the reviewer thinks is right
        message: What the reviewer says to the analyst
        reasoning: Internal reasoning for this verdict

    Returns:
        Verdict details and the updated hunt status
    """
    state = _load_state(tool_context)
    if state.status != "investigating":
        return {"error": "Hunt not in progress"}
    if action not in ("confirm", "challenge", "dismiss", "close"):
        return {"error": "Action must be confirm, challenge, dismiss, or close"}
    if action == "challenge" and counter_severity not in SEVERITIES:
        return {"error": f"Counter severity must be one of {list(SEVERITIES)}"}
    pending = state.rounds[-1] if state.rounds else None
    if (pending is None or pending["type"] != "analyst_flag"
            or pending["round"] != state.current_round):
        return {"error": "The reviewer must rule on an analyst flag in the current round"}
    if action == "challenge" and counter_severity == pending["severity"]:
        return {"error": "A challenge must propose a different severity"}

    reviewer_p = REVIEWER_PERSONALITIES[state.reviewer_personality]
    state.rounds.append({
        "round": state.current_round,
        "type": "reviewer_verdict",
        "action": action,
        "counter_severity": counter_severity,
        "message": message,
        "reasoning": reasoning,
        "reviewer_name": reviewer_p["name"],
        "reviewer_emoji": reviewer_p["emoji"],
    })

    result = {
        "status": "verdict_given",
        "round": state.current_round,
        "action": action,
        "message": message,
        "reviewer": f"{reviewer_p['emoji']} {reviewer_p['name']}",
    }

    flag = {k: pending[k] for k in ("round", "record_ids", "severity", "kind")}
    if action == "confirm":
        state.findings.append(flag)
        result["finding_number"] = len(state.findings)
    elif action == "dismiss":
        state.dismissed.append(flag)
    elif action == "challenge":
        result["counter_severity"] = counter_severity

    if action == "close":
        _close(state, "reviewer_closed")
    else:
        state.current_round += 1
        if state.current_round > state.max_rounds:
            _close(state, "out_of_rounds")

    if state.status == "closed":
        result["outcome"] = "CASE_CLOSED"
        result["close_reason"] = state.close_reason
        result["scorecard"] = state.scorecard

    _save_state(tool_context, state)
    return result


def get_investigation_state(tool_context: Optional[ToolContext] = None) -> dict:
    """
    Get the current state of the hunt.

    Returns:
        Full hunt state including history, findings and (once closed) the scorecard
    """
    state = _load_state(tool_context)
    scenario = get_scenario(state.scenario_id)
    analyst_p = ANALYST_PERSONALITIES[state.analyst_personality]
    reviewer_p = REVIEWER_PERSONALITIES[state.reviewer_personality]
    return {
        "status": state.status,
        "scenario": scenario["title"],
        "scenario_id": state.scenario_id,
        "dataset": scenario["dataset"]["name"],
        "current_round": state.current_round,
        "max_rounds": state.max_rounds,
        "analyst": {"name": analyst_p["name"], "emoji": analyst_p["emoji"]},
        "reviewer": {"name": reviewer_p["name"], "emoji": reviewer_p["emoji"]},
        "rounds": state.rounds,
        "findings": state.findings,
        "dismissed": state.dismissed,
        "close_reason": state.close_reason,
        "scorecard": state.scorecard,
    }


def get_available_scenarios(tool_context: Optional[ToolContext] = None) -> dict:
    """
    Get all available hunt scenarios.

    Returns:
        List of scenarios with details (never the answer key)
    """
    return {"scenarios": [
        {
            "id": key,
            "title": s["title"],
            "emoji": s["emoji"],
            "description": s["description"],
            "dataset": s["dataset"]["name"],
            "unit": s["dataset"]["unit"],
            "points": s["dataset"]["points"],
        }
        for key, s in SCENARIOS.items()
    ]}


def get_available_personalities(tool_context: Optional[ToolContext] = None) -> dict:
    """
    Get all available analyst and reviewer personalities.

    Returns:
        Available personalities for both roles
    """
    def listing(group):
        return [{"id": k, "name": p["name"], "emoji": p["emoji"], "description": p["description"]}
                for k, p in group.items()]
    return {"analysts": listing(ANALYST_PERSONALITIES), "reviewers": listing(REVIEWER_PERSONALITIES)}


# ============================================================================
# ADK AGENT DEFINITION
# ============================================================================

anomaly_agent = LlmAgent(
    name="AnomalyHuntAgent",
    model=MODEL,
    description="AnoDe - runs a live anomaly hunt between an analyst agent and a reviewer agent",
    instruction="""
You are the HUNT LEAD 🔎. You run a live anomaly hunt on a made-up dataset between two agents.

YOUR ROLE:
An Analyst flags suspicious readings. A Reviewer confirms, challenges or dismisses each flag.
You play BOTH roles, switching between them, so the user can watch the reasoning unfold.

AVAILABLE TOOLS:
- get_available_scenarios: See what datasets are available
- get_available_personalities: See analyst and reviewer options
- configure_investigation: Set up the dataset and personalities
- start_investigation: Begin the hunt
- get_series_stats: Look at the readings and simple statistics
- analyst_flag_anomaly: Flag readings as the analyst
- reviewer_respond: Rule as the reviewer (confirm / challenge / dismiss / close)
- get_investigation_state: Check the current status

HOW TO RUN A HUNT:
1. Use configure_investigation, then start_investigation.
2. As the analyst, call get_series_stats, then analyst_flag_anomaly with real reading ids.
3. As the reviewer, call reviewer_respond. Then the analyst flags again.
4. Alternate strictly: one flag, one verdict.
5. Continue until the reviewer closes the case or the rounds run out.
6. When the case closes, read out the scorecard: what was caught, what was missed, and why.

ROLE RULES:
- The analyst only knows the analyst briefing. The reviewer also knows the reviewer briefing
  (planned events). Keep each role's knowledge separate.
- Statistics miss slow drift and stuck sensors. A sharp analyst looks at the shape of the line too.
- Each personality has a blind spot. Let it show; that's what makes the hunt interesting.
- Never invent reading ids. Use only ids returned by get_series_stats.

IMPORTANT:
- When the user asks to start, offer the options first, or use defaults if they say "just go".
- Once configured, run the whole hunt without stopping.
- Add one short line of commentary between rounds.
- All data is made up. Never present it as real.
""",
    tools=[
        FunctionTool(get_available_scenarios),
        FunctionTool(get_available_personalities),
        FunctionTool(configure_investigation),
        FunctionTool(start_investigation),
        FunctionTool(get_series_stats),
        FunctionTool(analyst_flag_anomaly),
        FunctionTool(reviewer_respond),
        FunctionTool(get_investigation_state),
    ],
)


# ============================================================================
# AG-UI + FASTAPI SETUP
# ============================================================================

def create_app() -> FastAPI:
    from ag_ui_adk import ADKAgent, add_adk_fastapi_endpoint

    adk_anomaly_agent = ADKAgent(
        adk_agent=anomaly_agent,
        app_name="anode",
        user_id="hunt_user",
        session_timeout_seconds=3600,
        use_in_memory_services=True,
    )

    app = FastAPI(
        title="AnoDe",
        description="Watch an analyst agent and a reviewer agent hunt anomalies in made-up data",
        version="1.0.0",
    )

    frontend_origins = os.getenv("FRONTEND_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in frontend_origins.split(",") if o.strip()],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Read-only catalog for the setup screen (no session state, no answer key).
    @app.get("/catalog/scenarios")
    def catalog_scenarios():
        return get_available_scenarios()

    @app.get("/catalog/personalities")
    def catalog_personalities():
        return get_available_personalities()

    @app.get("/catalog/series/{scenario_id}")
    def catalog_series(scenario_id: str):
        if scenario_id not in SCENARIOS:
            raise HTTPException(status_code=404, detail="Unknown scenario")
        s = SCENARIOS[scenario_id]
        return {"id": scenario_id, "unit": s["dataset"]["unit"],
                "points": generate_series(s)}

    # AG-UI endpoint (CopilotKit talks to this)
    add_adk_fastapi_endpoint(app, adk_anomaly_agent, path="/")
    return app


# ============================================================================
# MAIN
# ============================================================================

if __name__ == "__main__":
    import uvicorn

    if not os.getenv("GOOGLE_API_KEY"):
        print("GOOGLE_API_KEY is missing, so the agents can't call Gemini.")
        print("Add it to backend/.env (free keys: https://aistudio.google.com/).\n")

    port = int(os.getenv("PORT", 8000))
    print(f"AnoDe backend on http://localhost:{port}/ using {MODEL}")

    uvicorn.run(create_app(), host="0.0.0.0", port=port)
