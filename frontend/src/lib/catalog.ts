import {
  Bug,
  Code,
  Globe,
  Lightbulb,
  Map as MapIcon,
  Palette,
  Monitor,
  Package,
  ScrollText,
  Smartphone,
  Users,
  type LucideIcon,
} from "lucide-react";
import type { GameEngine, Platform, ProjectCreate, ProjectStatus } from "../api/types";

export const ENGINES: { value: GameEngine; label: string; blurb: string }[] = [
  { value: "godot", label: "Godot", blurb: "Open source, great for 2D and lightweight 3D" },
  { value: "unity", label: "Unity", blurb: "Versatile, with a huge ecosystem" },
  { value: "unreal", label: "Unreal", blurb: "High-fidelity 3D worlds" },
];

export const PLATFORMS: { value: Platform; label: string; icon: LucideIcon }[] = [
  { value: "web", label: "Web", icon: Globe },
  { value: "desktop", label: "Desktop", icon: Monitor },
  { value: "mobile", label: "Mobile", icon: Smartphone },
];

export const GENRES = [
  "action",
  "adventure",
  "platformer",
  "puzzle",
  "rpg",
  "roguelike",
  "shooter",
  "simulation",
  "strategy",
  "survival",
  "racing",
  "horror",
];

export const EXAMPLE_IDEAS: (ProjectCreate & { title: string })[] = [
  {
    title: "Zombie survival",
    name: "Last Light",
    genre: "survival",
    game_engine: "godot",
    platform: "desktop",
    description:
      "Create a 2D survival game where a player fights zombies, collects resources, builds shelters and survives increasingly difficult nights.",
  },
  {
    title: "Cozy sky farm",
    name: "Skyfield",
    genre: "simulation",
    game_engine: "godot",
    platform: "web",
    description:
      "A cozy farming game on a floating island where you grow magical crops, befriend wandering spirits and expand your island one season at a time.",
  },
  {
    title: "Spell-rune roguelike",
    name: "Rune Delve",
    genre: "roguelike",
    game_engine: "unity",
    platform: "desktop",
    description:
      "A fast-paced roguelike dungeon crawler with procedurally generated floors, where you combine runes to invent new spells before each boss.",
  },
  {
    title: "Time-rewind puzzler",
    name: "Rewind",
    genre: "puzzle",
    game_engine: "unity",
    platform: "mobile",
    description:
      "A physics puzzle platformer where every room is solved by rewinding time and cooperating with your past selves.",
  },
];

export interface Stage {
  key: string;
  label: string;
  agent: string;
  description: string;
  icon: LucideIcon;
}

/** The agent pipeline every game moves through, in order. */
export const STAGES: Stage[] = [
  { key: "idea", label: "Game Idea", agent: "You", description: "Describe the game you want to make", icon: Lightbulb },
  { key: "planner", label: "Game Design", agent: "Planner Agent", description: "Writes the game design document", icon: ScrollText },
  { key: "world", label: "World", agent: "World Builder Agent", description: "Designs levels, maps and environments", icon: MapIcon },
  { key: "characters", label: "Characters", agent: "Character Agent", description: "Creates characters and abilities", icon: Users },
  { key: "art", label: "Art", agent: "Art team", description: "Draws tiles, characters, items and props", icon: Palette },
  { key: "code", label: "Code", agent: "Code Agent", description: "Generates the game code", icon: Code },
  { key: "testing", label: "Testing", agent: "Testing Agent", description: "Plays the build and detects problems", icon: Bug },
  { key: "build", label: "Build", agent: "Game Builder", description: "Packages the playable game", icon: Package },
];

export type StageState = "done" | "active" | "pending";

/** How far through the pipeline each project status is: stages done, and stages running. */
const PROGRESS: Record<ProjectStatus, { done: number; active: number[] }> = {
  created: { done: 1, active: [] },
  planning: { done: 1, active: [1] },
  planned: { done: 2, active: [] },
  designing: { done: 2, active: [2, 3] },
  designed: { done: 4, active: [] },
  generating: { done: 4, active: [4] },
  generated: { done: 5, active: [] },
  testing: { done: 5, active: [5] },
  tested: { done: 6, active: [] },
  building: { done: 6, active: [6] },
  completed: { done: 7, active: [] },
  failed: { done: 1, active: [] },
};

const ART_INDEX = 4;

/**
 * State of every stage. Art is optional polish with no project status of its own, so it is
 * placed by whether an art pack exists (or an art run is going), not by the status.
 */
export function stageStates(status: ProjectStatus, art: { done?: boolean; running?: boolean } = {}): StageState[] {
  const { done, active } = PROGRESS[status];
  const core: StageState[] = STAGES.filter((s) => s.key !== "art").map((_, i) =>
    i < done ? "done" : active.includes(i) ? "active" : "pending",
  );
  const artState: StageState = art.running ? "active" : art.done ? "done" : "pending";
  return [...core.slice(0, ART_INDEX), artState, ...core.slice(ART_INDEX)];
}

export const STATUS_LABELS: Record<ProjectStatus, string> = {
  created: "Idea ready",
  planning: "Planning",
  planned: "Design ready",
  designing: "Designing",
  designed: "World ready",
  generating: "Generating",
  generated: "Code ready",
  testing: "Testing",
  tested: "Tested",
  building: "Building",
  completed: "Playable",
  failed: "Failed",
};

export function engineLabel(engine: GameEngine): string {
  return ENGINES.find((e) => e.value === engine)?.label ?? engine;
}

export function platformInfo(platform: Platform) {
  return PLATFORMS.find((p) => p.value === platform) ?? PLATFORMS[0];
}
