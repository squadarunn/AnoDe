"""Made-up anomaly hunt scenarios.

Every dataset here is generated from a fixed seed, so each run sees exactly the
same numbers. Nothing is real: the shop, the office and the freezer are invented.

Each scenario plants a few true anomalies (the answer key) and one "known event"
that looks odd but is expected. The analyst never sees the answer key. The
reviewer knows about the known event, the way an on-call engineer knows about a
planned maintenance window.
"""

import math
import random
from typing import Optional, TypedDict


class ScenarioConfig(TypedDict):
    """Configuration for an anomaly hunt scenario."""
    id: str
    title: str
    emoji: str
    description: str

    # The data being investigated
    dataset: dict  # name, metric, unit, interval, points, seed, baseline
    max_rounds: int

    # Context
    analyst_context: str
    reviewer_context: str

    # Stakes
    analyst_stakes: str
    reviewer_stakes: str

    # Hidden elements
    planted_anomalies: list[dict]  # answer key: ids, kind, severity
    known_events: list[dict]       # look odd, are expected: ids, note
    twist: str                     # something that could come out mid-hunt


SEVERITIES = ("low", "medium", "high", "critical")


# ============================================================================
# SCENARIOS
# ============================================================================

SCENARIOS: dict[str, ScenarioConfig] = {
    "night_logins": {
        "id": "night_logins",
        "title": "The 3 AM Sign-ins",
        "emoji": "🔐",
        "description": "Hourly sign-ins for a made-up 200-person office. Something happens at night.",
        "dataset": {
            "name": "Sign-ins per hour",
            "metric": "successful sign-ins",
            "unit": "count",
            "interval": "1 hour",
            "points": 168,
            "seed": 23,
            "baseline": 40.0,
            "noise": 4.0,
            "id_prefix": "h",
            "daily_cycle": True,
        },
        "max_rounds": 10,
        "analyst_context": "You review sign-in volume for a made-up office of about 200 people "
                           "over one week (hour 0 is Monday 00:00). People work roughly 9 to 6.",
        "reviewer_context": "You run the office's IT. You know the backup job signs in a service "
                            "account 20 times at 02:00 every Sunday (hour 146). That's expected.",
        "analyst_stakes": "A stolen password often shows up first as odd night-time sign-ins.",
        "reviewer_stakes": "Locking accounts by mistake stops people working the next morning.",
        "planted_anomalies": [
            {"ids": ["h051"], "kind": "spike", "severity": "critical",
             "note": "Burst of sign-ins at 03:00 Wednesday"},
            {"ids": ["h107", "h108"], "kind": "drop", "severity": "medium",
             "note": "Sign-in service outage during Thursday work hours"},
        ],
        "known_events": [
            {"ids": ["h146"], "note": "Sunday backup job"},
        ],
        "twist": "The 03:00 burst all came from one account that had never signed in at night before.",
    },

    "checkout_latency": {
        "id": "checkout_latency",
        "title": "The Slow Checkout",
        "emoji": "🛒",
        "description": "A made-up online shop's checkout gets slow. Is it a fault, a leak, or just a sale?",
        "dataset": {
            "name": "Checkout response time",
            "metric": "p95 latency",
            "unit": "ms",
            "interval": "1 minute",
            "points": 180,
            "seed": 11,
            "baseline": 220.0,
            "noise": 12.0,
            "id_prefix": "m",
        },
        "max_rounds": 10,
        "analyst_context": "You watch the checkout service of a made-up online shop. "
                           "Customers have complained that paying felt slow this afternoon.",
        "reviewer_context": "You are on call for checkout. You know the marketing team ran a "
                            "planned flash sale from minute 60 to minute 69, which always lifts latency a little.",
        "analyst_stakes": "Miss a real fault and customers abandon their carts.",
        "reviewer_stakes": "Every false alarm wakes the on-call team and wears down trust in alerts.",
        "planted_anomalies": [
            {"ids": ["m097", "m098", "m099"], "kind": "spike", "severity": "high",
             "note": "Payment provider timeout burst"},
            {"ids": ["m130"], "kind": "drop", "severity": "medium",
             "note": "Logging gap reads as near-zero latency"},
            {"ids": [f"m{i:03d}" for i in range(150, 180)], "kind": "drift", "severity": "critical",
             "note": "Slow memory leak after a deploy"},
        ],
        "known_events": [
            {"ids": [f"m{i:03d}" for i in range(60, 70)], "note": "Planned flash sale"},
        ],
        "twist": "A deploy went out at minute 148, right before the slow climb began.",
    },

    "cold_storage": {
        "id": "cold_storage",
        "title": "The Warm Freezer",
        "emoji": "🧊",
        "description": "A made-up restaurant's freezer sensor, every 10 minutes for a day.",
        "dataset": {
            "name": "Freezer temperature",
            "metric": "temperature",
            "unit": "°C",
            "interval": "10 minutes",
            "points": 144,
            "seed": 37,
            "baseline": -18.0,
            "noise": 0.4,
            "id_prefix": "s",
        },
        "max_rounds": 10,
        "analyst_context": "You monitor the walk-in freezer of a made-up restaurant. "
                           "Food must stay at or below -15 °C.",
        "reviewer_context": "You manage the kitchen. You know the freezer runs a defrost cycle "
                            "at 06:00 (readings s036 to s038) that warms it briefly. That's expected.",
        "analyst_stakes": "A warm freezer can spoil a day's stock.",
        "reviewer_stakes": "Throwing stock away on a false alarm costs real money.",
        "planted_anomalies": [
            {"ids": ["s070", "s071", "s072", "s073"], "kind": "spike", "severity": "high",
             "note": "Door left open during a delivery"},
            {"ids": [f"s{i:03d}" for i in range(100, 116)], "kind": "flatline", "severity": "medium",
             "note": "Sensor stuck on one value"},
        ],
        "known_events": [
            {"ids": ["s036", "s037", "s038"], "note": "Defrost cycle"},
        ],
        "twist": "The flat line reads a perfectly normal temperature, so a threshold alone never fires.",
    },
}


# ============================================================================
# DATA GENERATION
# ============================================================================

def _record_id(prefix: str, index: int) -> str:
    return f"{prefix}{index:03d}"


def generate_series(scenario: ScenarioConfig) -> list[dict]:
    """Build the scenario's data points deterministically from its seed.

    Returns:
        A list of {"id", "index", "value"} dicts in time order.
    """
    ds = scenario["dataset"]
    rng = random.Random(ds["seed"])
    prefix = ds["id_prefix"]
    values = []
    for i in range(ds["points"]):
        base = ds["baseline"]
        if ds.get("daily_cycle"):
            hour = i % 24
            work = 1.0 if 9 <= hour < 18 else 0.08
            if (i // 24) >= 5:  # weekend
                work *= 0.25
            base = ds["baseline"] * work
        values.append(base + rng.gauss(0, ds["noise"] * (1 if base > 5 or base < 0 else 0.3)))

    index_of = {_record_id(prefix, i): i for i in range(ds["points"])}

    def bump(ids, fn):
        for n, rid in enumerate(ids):
            i = index_of[rid]
            values[i] = fn(values[i], n, len(ids))

    sid = scenario["id"]
    if sid == "checkout_latency":
        bump(scenario["known_events"][0]["ids"], lambda v, n, t: v + 35)
        bump(["m097", "m098", "m099"], lambda v, n, t: v + 900 - 150 * abs(n - 1))
        bump(["m130"], lambda v, n, t: 3.0)
        bump([f"m{i:03d}" for i in range(150, 180)], lambda v, n, t: v + 12 * n)
    elif sid == "night_logins":
        bump(["h051"], lambda v, n, t: 63.0)
        bump(["h107", "h108"], lambda v, n, t: 1.0)
        bump(["h146"], lambda v, n, t: v + 20)
    elif sid == "cold_storage":
        bump(["s036", "s037", "s038"], lambda v, n, t: v + 3.5 - abs(n - 1))
        bump(["s070", "s071", "s072", "s073"], lambda v, n, t: v + 6 + 2 * min(n, t - 1 - n))
        stuck = None
        for rid in [f"s{i:03d}" for i in range(100, 116)]:
            i = index_of[rid]
            stuck = values[i] if stuck is None else stuck
            values[i] = stuck

    return [
        {"id": _record_id(prefix, i), "index": i, "value": round(float(max(values[i], 0.0)) if ds["unit"] != "°C" else values[i], 1)}
        for i in range(ds["points"])
    ]


def robust_scores(points: list[dict]) -> list[dict]:
    """Score each point by its distance from the median, in MAD units.

    A robust z-score: |value - median| / (1.4826 * MAD). Above 3.5 is a common
    rule of thumb for "worth a look". It can't see slow drift or a stuck sensor,
    which is the point: the agents have to reason past it.
    """
    vals = sorted(p["value"] for p in points)
    mid = len(vals) // 2
    median = vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2
    deviations = sorted(abs(v - median) for v in vals)
    mad = deviations[mid] if len(deviations) % 2 else (deviations[mid - 1] + deviations[mid]) / 2
    scale = 1.4826 * mad or 1e-9
    return [
        {**p, "robust_z": round((p["value"] - median) / scale, 2)}
        for p in points
    ]


def seasonal_scores(points: list[dict], period: int, weekend_from: Optional[int] = None) -> list[dict]:
    """Robust z-score of each point against the same slot in other periods.

    For data with a daily rhythm, "unusual" means unusual for that hour, not
    for the whole week. Compares each reading with the median of the same hour
    across the other days. With weekend_from set (5 = Saturday when day 0 is
    Monday), weekdays and weekend days are compared only with their own kind.
    """
    def day_kind(i):
        return weekend_from is not None and (i // period) >= weekend_from

    out = []
    for p in points:
        peers = [q["value"] for q in points if q["index"] % period == p["index"] % period and q is not p
                 and day_kind(q["index"]) == day_kind(p["index"])]
        peers.sort()
        mid = len(peers) // 2
        median = peers[mid] if len(peers) % 2 else (peers[mid - 1] + peers[mid]) / 2
        devs = sorted(abs(v - median) for v in peers)
        mad = devs[mid] if len(devs) % 2 else (devs[mid - 1] + devs[mid]) / 2
        scale = max(1.4826 * mad, 1.0)
        out.append({**p, "same_slot_median": round(median, 1),
                    "seasonal_z": round((p["value"] - median) / scale, 2)})
    return out


def flatline_runs(points: list[dict], min_length: int = 6) -> list[list[str]]:
    """Find runs of identical consecutive values at least min_length long."""
    runs, current = [], [points[0]] if points else []
    for prev, p in zip(points, points[1:]):
        if p["value"] == prev["value"]:
            current.append(p)
        else:
            if len(current) >= min_length:
                runs.append([q["id"] for q in current])
            current = [p]
    if len(current) >= min_length:
        runs.append([q["id"] for q in current])
    return runs


def get_scenario(scenario_id: str) -> ScenarioConfig:
    """Get a scenario by ID.

    Raises:
        KeyError: If scenario not found
    """
    if scenario_id not in SCENARIOS:
        raise KeyError(f"Unknown scenario: {scenario_id}. Available: {list(SCENARIOS.keys())}")
    return SCENARIOS[scenario_id]


def format_dataset_description(scenario: ScenarioConfig) -> str:
    """Describe the dataset in a few readable lines (no answer key)."""
    ds = scenario["dataset"]
    points = generate_series(scenario)
    values = [p["value"] for p in points]
    return "\n".join([
        f"**{ds['name']}** ({ds['metric']}, {ds['unit']})",
        f"{ds['points']} readings, one every {ds['interval']}, ids {points[0]['id']} to {points[-1]['id']}",
        f"Min {min(values)} · Max {max(values)} · Mean {round(sum(values) / len(values), 1)}",
    ])


def overlaps(ids_a, ids_b) -> bool:
    return bool(set(ids_a) & set(ids_b))


def score_findings(scenario: ScenarioConfig, confirmed: list[dict], dismissed: list[dict]) -> dict:
    """Compare confirmed findings with the answer key."""
    planted = scenario["planted_anomalies"]
    known = scenario["known_events"]
    true_pos = [f for f in confirmed if any(overlaps(f["record_ids"], a["ids"]) for a in planted)]
    caught = [a for a in planted if any(overlaps(f["record_ids"], a["ids"]) for f in confirmed)]
    severity_hits = sum(
        1 for a in caught
        if any(overlaps(f["record_ids"], a["ids"]) and f["severity"] == a["severity"] for f in confirmed)
    )
    known_confirmed = [f for f in confirmed if any(overlaps(f["record_ids"], k["ids"]) for k in known)]
    good_dismissals = [f for f in dismissed if not any(overlaps(f["record_ids"], a["ids"]) for a in planted)]
    precision = round(len(true_pos) / len(confirmed) * 100, 1) if confirmed else 0.0
    recall = round(len(caught) / len(planted) * 100, 1) if planted else 0.0
    return {
        "planted": len(planted),
        "caught": len(caught),
        "missed": [{"kind": a["kind"], "first_id": a["ids"][0], "note": a["note"]}
                   for a in planted if a not in caught],
        "confirmed": len(confirmed),
        "false_alarms_confirmed": len(confirmed) - len(true_pos),
        "known_events_confirmed": len(known_confirmed),
        "good_dismissals": len(good_dismissals),
        "severity_matches": severity_hits,
        "precision_pct": precision,
        "recall_pct": recall,
    }
