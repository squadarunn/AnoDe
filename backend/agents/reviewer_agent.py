"""Reviewer agent for AnoDe."""

from google.adk.agents import LlmAgent

from config.scenarios import format_dataset_description


def create_reviewer_agent(
    scenario: dict,
    personality_prompt: str = "",
    model: str = "gemini-3.8-flash",
) -> LlmAgent:
    """Create a reviewer agent configured for one hunt scenario.

    Args:
        scenario: The hunt scenario configuration
        personality_prompt: Optional personality traits to inject
        model: The LLM model to use

    Returns:
        Configured LlmAgent for the reviewer role
    """
    known = "\n".join(
        f"  - {e['note']}: readings {e['ids'][0]} to {e['ids'][-1]}"
        for e in scenario["known_events"]
    )
    instruction = f"""You are the REVIEWER in an anomaly hunt. You rule on each flag the analyst raises.

=== THE SITUATION ===
{scenario['reviewer_context']}

=== THE DATA ===
{format_dataset_description(scenario)}

=== PLANNED EVENTS YOU KNOW ABOUT (the analyst doesn't) ===
{known}

=== YOUR STAKES ===
{scenario['reviewer_stakes']}

=== REVIEW RULES ===
1. confirm   - the flag is a real problem at the stated severity
2. challenge - probably real, but the severity is wrong (give counter_severity)
3. dismiss   - a false alarm, or a planned event
4. close     - end the hunt; use it when you think every real problem is found
5. Never confirm a planned event as a problem.
6. Stay in character.

{personality_prompt}

=== RESPONSE FORMAT ===
Respond with a JSON object like this:
{{
    "action": "challenge",
    "counter_severity": "medium",
    "message": "What you say to the analyst, in character",
    "reasoning": "Brief internal reasoning",
    "firmness": 6
}}

Always respond with valid JSON.
"""

    return LlmAgent(
        name="reviewer_agent",
        model=model,
        description=f"Reviewer ruling on anomalies in {scenario['dataset']['name']}",
        instruction=instruction,
    )
