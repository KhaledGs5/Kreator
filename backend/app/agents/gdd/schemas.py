"""Output shapes for the GDD agents.

Each agent fills one small, flat schema. Narrow schemas are what make small free
models reliable: they only have to get one section right.
"""

from pydantic import BaseModel, Field


class Concept(BaseModel):
    title: str = Field(description="catchy game title")
    tagline: str = Field(description="one-line hook")
    pitch: str = Field(description="2-3 sentence elevator pitch")
    perspective: str = Field(description="camera/view, e.g. 2D top-down, 2D side-scrolling, 3D third-person")
    target_audience: str = Field(description="who the game is for")
    core_fantasy: str = Field(description="what the player gets to feel or be")
    design_pillars: list[str] = Field(min_length=3, max_length=5, description="short design pillar")
    setting: str = Field(description="where and when the game takes place, 1-2 sentences")
    unique_hook: str = Field(description="what makes this game different")


class NamedItem(BaseModel):
    name: str
    description: str


class Control(BaseModel):
    action: str
    input: str = Field(description="key/button/gesture for the chosen platform")


class Gameplay(BaseModel):
    core_loop: list[str] = Field(min_length=3, max_length=6, description="one step of the moment-to-moment loop")
    mechanics: list[NamedItem] = Field(min_length=3, max_length=8)
    controls: list[Control] = Field(min_length=3, max_length=10)
    player_abilities: list[str] = Field(min_length=2, max_length=8, description="something the player can do")


class Resource(BaseModel):
    resource: str
    source: str = Field(description="how the player gets it")
    use: str = Field(description="what it is spent on")


class Progression(BaseModel):
    session_structure: str = Field(description="what one play session / run / level looks like")
    difficulty_curve: str = Field(description="how challenge ramps up over time")
    progression_systems: list[NamedItem] = Field(min_length=2, max_length=6)
    economy: list[Resource] = Field(max_length=8)
    win_condition: str
    lose_condition: str


class Character(BaseModel):
    name: str
    role: str
    description: str


class Enemy(BaseModel):
    name: str
    behavior: str
    threat: str = Field(description="low, medium, high or boss")


class Narrative(BaseModel):
    story_premise: str = Field(description="2-3 sentences")
    tone: str
    key_characters: list[Character] = Field(min_length=1, max_length=6)
    enemies: list[Enemy] = Field(max_length=8)
    locations: list[NamedItem] = Field(min_length=2, max_length=8)


class ArtAudio(BaseModel):
    art_style: str = Field(description="visual style in 1-2 sentences")
    color_palette: list[str] = Field(min_length=3, max_length=6, description="color name and hex, e.g. 'Ash grey #5B5B5B'")
    visual_references: list[str] = Field(max_length=5, description="existing game or art style it resembles")
    ui_style: str
    music: str = Field(description="music direction")
    sound_effects: list[str] = Field(min_length=3, max_length=10, description="key sound effect")


class Scene(BaseModel):
    name: str
    purpose: str


class Technical(BaseModel):
    engine_notes: str = Field(description="how to approach building this in the chosen engine, 2-3 sentences")
    scenes: list[Scene] = Field(min_length=2, max_length=10)
    core_systems: list[NamedItem] = Field(min_length=3, max_length=10)
    mvp_scope: list[str] = Field(min_length=3, max_length=10, description="feature required for the first playable version")
    stretch_goals: list[str] = Field(max_length=8, description="feature for later")
    risks: list[str] = Field(max_length=6, description="technical or scope risk")


class ReviewIssue(BaseModel):
    section: str = Field(description="section key: gameplay, progression, narrative, art_audio or technical")
    problem: str
    fix: str = Field(description="concrete instruction for the section author")


class Review(BaseModel):
    score: int = Field(ge=1, le=10, description="overall quality and consistency, 1-10")
    summary: str = Field(description="1-2 sentence verdict")
    strengths: list[str] = Field(max_length=4)
    issues: list[ReviewIssue] = Field(max_length=6)
