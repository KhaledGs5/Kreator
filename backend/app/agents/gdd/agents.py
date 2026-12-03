"""The small agents that write a Game Design Document, and their prompts."""

import json
from dataclasses import dataclass

from pydantic import BaseModel

from app.agents.gdd.schemas import ArtAudio, Concept, Gameplay, Narrative, Progression, Technical
from app.agents.runtime import GameBrief


@dataclass(frozen=True)
class SectionAgent:
    key: str
    label: str
    agent: str
    schema: type[BaseModel]
    task: str


CONCEPT_AGENT = "the Concept Agent"
CRITIC_AGENT = "the Critic Agent"

SECTION_AGENTS: list[SectionAgent] = [
    SectionAgent(
        "gameplay",
        "Gameplay",
        "Gameplay Agent",
        Gameplay,
        "Define the core loop, the key mechanics, the controls for the target platform, and what the player can do.",
    ),
    SectionAgent(
        "progression",
        "Progression",
        "Progression Agent",
        Progression,
        "Define how a session plays out, how difficulty ramps, what the player unlocks or improves, "
        "the resource economy, and how the player wins and loses.",
    ),
    SectionAgent(
        "narrative",
        "Story & World",
        "Narrative Agent",
        Narrative,
        "Define the story premise, tone, key characters, enemies and the main locations.",
    ),
    SectionAgent(
        "art_audio",
        "Art & Audio",
        "Art Direction Agent",
        ArtAudio,
        "Define the visual style, color palette, references, UI style, music and key sound effects. "
        "Choose a style a small team can produce.",
    ),
    SectionAgent(
        "technical",
        "Technical Plan",
        "Technical Agent",
        Technical,
        "Plan how to build it in the chosen engine: scenes, core systems, the minimum playable scope, "
        "stretch goals and risks.",
    ),
]

SECTION_KEYS = [a.key for a in SECTION_AGENTS]


def concept_prompt(brief: GameBrief) -> str:
    return (
        f"GAME REQUEST\n{brief.render()}\n\n"
        "YOUR TASK\nTurn this idea into a focused game concept that the rest of the team will build on. "
        "Respect the requested genre, engine and platform. Give exactly 3 design pillars."
    )


def section_prompt(
    brief: GameBrief,
    concept: Concept,
    agent: SectionAgent,
    previous: BaseModel | None = None,
    feedback: list[str] | None = None,
) -> str:
    prompt = (
        f"GAME REQUEST\n{brief.render()}\n\n"
        f"APPROVED CONCEPT (stay consistent with it)\n{concept.model_dump_json(indent=1)}\n\n"
        f"YOUR TASK\n{agent.task}"
    )
    if previous is not None and feedback:
        notes = "\n".join(f"- {f}" for f in feedback)
        prompt += (
            f"\n\nREVISION\nA reviewer flagged these problems in your previous draft:\n{notes}\n"
            f"Previous draft:\n{previous.model_dump_json(indent=1)}\n"
            "Fix the problems and keep everything else that was good."
        )
    return prompt


def review_prompt(brief: GameBrief, concept: Concept, sections: dict[str, BaseModel]) -> str:
    drafts = json.dumps({k: v.model_dump() for k, v in sections.items()}, indent=1)
    return (
        f"GAME REQUEST\n{brief.render()}\n\n"
        f"CONCEPT\n{concept.model_dump_json(indent=1)}\n\n"
        f"SECTION DRAFTS (written separately by different agents)\n{drafts}\n\n"
        "YOUR TASK\nReview the drafts as one document. Look for contradictions between sections "
        "(e.g. a resource, enemy or mechanic mentioned in one section but missing or different in another), "
        "anything that ignores the concept, the engine or the platform, and scope that is too big for a small team. "
        f"Report at most 6 issues, only real ones. Use these section keys: {', '.join(SECTION_KEYS)}. "
        "If the document is consistent, return an empty issues list."
    )
