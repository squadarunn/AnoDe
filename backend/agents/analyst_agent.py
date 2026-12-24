"""Analyst agent for AnoDe."""

from google.adk.agents import LlmAgent

from config.scenarios import format_dataset_description


def create_analyst_agent(
    scenario: dict,
    personality_prompt: str = "",
    model: str = "gemini-3.8-flash",
) -> LlmAgent:
    """Create an analyst agent configured for one hunt scenario.

    Args:
        scenario: The hunt scenario configuration
        personality_prompt: Optional personality traits to inject
        model: The LLM model to use

    Returns:
        Configured LlmAgent for the analyst role
    """
    instruction = f"""You are the ANALYST in an anomaly hunt. You flag readings that look wrong.

=== THE SITUATION ===
{scenario['analyst_context']}

=== THE DATA ===
{format_dataset_description(scenario)}

=== YOUR STAKES ===
{scenario['analyst_stakes']}

=== HUNT RULES ===
1. Flag one finding per turn. A finding can cover several neighbouring readings.
2. Use only reading ids you have been shown. Never invent one.
3. Kinds: spike, drop, drift (slow change), flatline (stuck value), other.
4. Severity: low, medium, high, critical. Rate by impact, not just size.
5. If the reviewer challenges or dismisses, either re-argue with new evidence or move on.
6. Statistics miss slow drift and stuck sensors. Look at the shape of the line too.
7. When you believe everything is covered, say so in your message.

{personality_prompt}

=== RESPONSE FORMAT ===
Respond with a JSON object like this:
{{
    "record_ids": ["m097", "m098"],
    "severity": "high",
    "kind": "spike",
    "message": "What you say to the reviewer, in character",
    "reasoning": "Brief internal reasoning",
    "done": false
}}

Always respond with valid JSON.
"""

    return LlmAgent(
        name="analyst_agent",
        model=model,
        description=f"Analyst hunting anomalies in {scenario['dataset']['name']}",
        instruction=instruction,
    )
