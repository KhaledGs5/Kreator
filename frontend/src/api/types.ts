export type GameEngine = "godot" | "unity" | "unreal";
export type Platform = "web" | "desktop" | "mobile";
export type ProjectStatus =
  | "created"
  | "planning"
  | "planned"
  | "designing"
  | "designed"
  | "generating"
  | "generated"
  | "testing"
  | "tested"
  | "building"
  | "completed"
  | "failed";

export interface Project {
  id: string;
  name: string;
  description: string;
  genre: string;
  game_engine: GameEngine;
  platform: Platform;
  status: ProjectStatus;
  /** Every remaining step runs by itself, one after another, until the game is released. */
  autopilot: boolean;
  autopilot_note: string | null;
  created_at: string;
  updated_at: string;
}

export interface AutopilotState {
  autopilot: boolean;
  note: string | null;
  done: number;
  total: number;
  next: string | null;
}

export interface ProjectCreate {
  name: string;
  description: string;
  genre: string;
  game_engine: GameEngine;
  platform: Platform;
}

export type ProjectUpdate = Partial<ProjectCreate>;

export interface ProjectList {
  items: Project[];
  total: number;
}

export type RunStatus = "queued" | "running" | "completed" | "failed";
export type TaskStatus = "pending" | "running" | "completed" | "failed" | "skipped";

export interface AgentTask {
  key: string;
  label: string;
  agent: string;
  phase: string;
  position: number;
  status: TaskStatus;
  provider: string | null;
  model: string | null;
  attempts: number;
  tokens: number;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface GenerationRun {
  id: string;
  project_id: string;
  number: number;
  kind: string;
  status: RunStatus;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
  tasks: AgentTask[];
}

export interface NamedItem {
  name: string;
  description: string;
}

export interface GddContent {
  schema_version: number;
  title: string;
  concept: {
    title: string;
    tagline: string;
    pitch: string;
    perspective: string;
    target_audience: string;
    core_fantasy: string;
    design_pillars: string[];
    setting: string;
    unique_hook: string;
  };
  sections: {
    gameplay: {
      core_loop: string[];
      mechanics: NamedItem[];
      controls: { action: string; input: string }[];
      player_abilities: string[];
    };
    progression: {
      session_structure: string;
      difficulty_curve: string;
      progression_systems: NamedItem[];
      economy: { resource: string; source: string; use: string }[];
      win_condition: string;
      lose_condition: string;
    };
    narrative: {
      story_premise: string;
      tone: string;
      key_characters: { name: string; role: string; description: string }[];
      enemies: { name: string; behavior: string; threat: string }[];
      locations: NamedItem[];
    };
    art_audio: {
      art_style: string;
      color_palette: string[];
      visual_references: string[];
      ui_style: string;
      music: string;
      sound_effects: string[];
    };
    technical: {
      engine_notes: string;
      scenes: { name: string; purpose: string }[];
      core_systems: NamedItem[];
      mvp_scope: string[];
      stretch_goals: string[];
      risks: string[];
    };
  };
  review: {
    score: number;
    summary: string;
    strengths: string[];
    issues: { section: string; problem: string; fix: string }[];
  };
  revised_sections: string[];
}

export type ZoneType = "building" | "street" | "open" | "safe_zone" | "hazard" | "water" | "wall" | "objective";
export type PlacementKind = "player_spawn" | "enemy_spawn" | "npc" | "item" | "resource" | "objective" | "exit";

export interface LevelLayout {
  id: string;
  name: string;
  summary: string;
  grid_width: number;
  grid_height: number;
  lighting: string;
  music_mood: string;
  zones: { id: string; name: string; type: ZoneType; x: number; y: number; w: number; h: number }[];
  placements: { kind: PlacementKind; ref: string; x: number; y: number }[];
  objectives: string[];
  pacing: string;
}

export interface WorldLevel {
  id: string;
  name: string;
  purpose: string;
  theme: string;
  difficulty: number;
  unlock: string;
  connects_to: string[];
  key_features: string[];
  layout: LevelLayout;
}

export interface PlayerCharacter {
  id: string;
  name: string;
  description: string;
  appearance: string;
  stats: { name: string; value: number; description: string }[];
  abilities: { id: string; name: string; description: string; input: string; cooldown_seconds: number; cost: string }[];
  starting_inventory: string[];
  animations: string[];
}

export interface EnemySpec {
  id: string;
  name: string;
  description: string;
  appearance: string;
  health: number;
  speed: number;
  behavior: string;
  ai_states: string[];
  attacks: { name: string; description: string; damage: number }[];
  weaknesses: string[];
  drops: string[];
  animations: string[];
}

export interface NpcSpec {
  id: string;
  name: string;
  role: string;
  appearance: string;
  personality: string;
  dialogue: string[];
  interactions: string[];
}

export interface WorldContent {
  schema_version: number;
  gdd_version: number;
  world: { structure: string; navigation: string; levels: WorldLevel[] };
  characters: { player: PlayerCharacter; enemies: EnemySpec[]; npcs: NpcSpec[] };
  review: {
    score: number;
    summary: string;
    strengths: string[];
    issues: { target: string; problem: string; fix: string }[];
  };
  revised: string[];
}

export interface DesignDocument<T = GddContent> {
  id: string;
  project_id: string;
  run_id: string | null;
  kind: "gdd" | "world" | "art" | "code" | "test" | "build";
  version: number;
  content: T;
  created_at: string;
}

export type WorldDocument = DesignDocument<WorldContent>;

export interface CodeContent {
  schema_version: number;
  engine: string;
  engine_version: string;
  gdd_version: number;
  world_version: number;
  files: Record<string, string>;
  generated_files: string[];
  notes: Record<string, string>;
  check: {
    ran: boolean;
    passed: boolean;
    levels_ok: string[];
    errors: string[];
    fix_rounds: number;
    log_tail: string;
  };
  output_dir: string;
}

export type CodeDocument = DesignDocument<CodeContent>;

export interface BotLevelReport {
  level: string;
  outcome: "exited" | "won" | "timeout" | string;
  seconds: number;
  deaths: number;
  damage_taken: number;
  min_health_pct: number;
  enemies_killed: number;
  enemies_total: number;
  items_collected: number;
  items_total: number;
  objectives_total?: number;
  objectives_incomplete?: string[];
  exit_blocked_seconds: number;
  unreachable: string[];
  abilities_used: Record<string, number>;
}

export interface PlaytestSummary {
  ran: boolean;
  finished: boolean;
  levels: BotLevelReport[];
  levels_passed: number;
  deaths: number;
  errors: string[];
}

export interface TestIssue {
  severity: "critical" | "major" | "minor" | string;
  level: string;
  problem: string;
  evidence: string;
  fix: string;
  targets: string[];
}

export interface TestRound {
  round: number;
  analysis: { verdict: string; score: number; summary: string; strengths: string[]; issues: TestIssue[] };
  changes: Record<string, string[]>;
  revised: string[];
  reverted: boolean;
  undone_as_worse?: boolean;
  after: PlaytestSummary;
}

export interface TestContent {
  schema_version: number;
  code_version_tested: number;
  code_version_after: number;
  bot: string;
  level_names: Record<string, string>;
  before: PlaytestSummary;
  after: PlaytestSummary;
  rounds: TestRound[];
  revised: string[];
}

export interface BuildContent {
  schema_version: number;
  code_version: number;
  test_version: number | null;
  store_page: {
    title: string;
    tagline: string;
    short_description: string;
    description: string;
    features: string[];
    how_to_play: string[];
  };
  controls: string;
  verified: boolean;
  screenshots?: Record<string, string>;
  bundle: { path: string; file: string; bytes: number };
  /** A gameplay trailer recorded while the play-test bot plays (MP4), when a window could be opened. */
  trailer?: { path: string; file: string; bytes: number } | null;
  engine_version: string;
}

export interface ArtAsset {
  id: string;
  kind: "tile" | "character" | "item" | "prop";
  name: string;
  /** Drawn assets: an SVG document. */
  svg?: string;
  /** Painted assets: a WebP image (base64), and the prompt it was painted from. */
  webp?: string;
  prompt?: string;
  /** Painted options: which one the critic kept, and why. */
  picked?: string;
  size?: number;
}

export interface ArtContent {
  schema_version: number;
  gdd_version: number;
  world_version: number;
  plan: {
    style_name: string;
    style_summary: string;
    palette: { name: string; hex: string; role: string }[];
    outline_color: string;
    ground_colors: string[];
    rules: string[];
    lighting: { day_light: string; night_light: string; light_color: string };
  };
  assets: ArtAsset[];
  missing: string[];
  review: { score: number; summary: string; strengths: string[]; issues: { asset: string; problem: string; fix: string }[] } | null;
  revised: string[];
  sheet_png: string | null;
  screenshots: Record<string, string>;
}

export type ArtDocument = DesignDocument<ArtContent>;
export type TestDocument = DesignDocument<TestContent>;
export type BuildDocument = DesignDocument<BuildContent>;

export interface Health {
  status: string;
  application: string;
  version: string;
}

export interface ChangeTask {
  target: string;
  action: "create" | "edit" | "delete";
  instruction: string;
  agent: string;
  layer: string;
}

export interface ChangeRequest {
  id: string;
  request: string;
  status:
    | "queued"
    | "planning"
    | "proposed"
    | "unclear"
    | "applying"
    | "applied"
    | "failed"
    | "discarded"
    | "undone"
    | "reverted";
  plan: { understood: boolean; summary: string; question: string; tasks: ChangeTask[] } | null;
  result: {
    changed: { target: string; action: ChangeTask["action"]; agent: string; model: string | null }[];
    versions: Record<string, number>;
    fix_rounds: number;
    /** What code did on its own to keep the game consistent, e.g. "wrote game/enemies/spitter.gd". */
    auto?: string[];
  } | null;
  error: string | null;
  plan_run_id: string | null;
  apply_run_id: string | null;
  base_versions: Record<string, number> | null;
  new_versions: Record<string, number> | null;
  /** While another run is busy: the step this change waits to run. */
  queued_action: "plan" | "apply" | null;
  /** Apply as soon as the plan is ready (re-planned or undo changes). */
  auto_apply: boolean;
  /** Set on a change that undoes an earlier one. */
  revert_of: string | null;
  created_at: string;
  updated_at: string;
}