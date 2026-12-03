import { Check, CircleDashed, CircleSlash, LoaderCircle, X } from "lucide-react";
import { useEffect, useState } from "react";
import type { AgentTask, GenerationRun, TaskStatus } from "../api/types";

const PHASE_INFO: Record<string, { label: string; hint: string }> = {
  concept: { label: "Concept", hint: "Sets the direction" },
  plan: { label: "Plan", hint: "Leads set the structure" },
  sections: { label: "Sections", hint: "Agents work in parallel" },
  build: { label: "Build", hint: "Specialists work in parallel" },
  review: { label: "Review", hint: "Finds contradictions" },
  revision: { label: "Revise", hint: "Fixes flagged parts" },
  merge: { label: "Merge", hint: "Assembles the document" },
  fix: { label: "Fix", hint: "Errors go back to their author" },
  package: { label: "Package", hint: "Writes the project or build" },
  playtest: { label: "Play-test", hint: "A bot plays every level" },
  analysis: { label: "Analyse", hint: "Reads the numbers" },
  balance: { label: "Balance", hint: "Fixes go to code agents" },
  retest: { label: "Re-test", hint: "The bot plays again" },
  report: { label: "Report", hint: "Before and after" },
  write: { label: "Store page", hint: "Describes the release" },
  verify: { label: "Verify", hint: "Final engine check" },
  draw: { label: "Draw", hint: "Artists work in parallel" },
  gdd: { label: "Design", hint: "Design document agents" },
  world: { label: "World", hint: "Level and character designers" },
  code: { label: "Code", hint: "Programmers" },
  art: { label: "Art", hint: "Artists" },
  check: { label: "Check", hint: "Godot renders and plays it" },
};

const RUN_TITLES: Record<string, string> = {
  gdd: "Design document",
  design: "World & characters",
  code: "Godot project",
  test: "Play-test & balance",
  build: "Release build",
  art: "Art",
  change_plan: "Change plan",
  change: "Change",
};

/** Phases in the order the run's tasks use them. */
function phasesOf(run: GenerationRun) {
  const keys = [...new Set(run.tasks.map((t) => t.phase))];
  return keys.map((key) => ({ key, ...(PHASE_INFO[key] ?? { label: key, hint: "" }) }));
}

export function isRunActive(run: GenerationRun | null): boolean {
  return run !== null && (run.status === "queued" || run.status === "running");
}

/** Current time, ticking while `live` is true. */
function useNow(live: boolean): number {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (!live) return;
    const timer = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(timer);
  }, [live]);
  return now;
}

function seconds(from: string | null, to: string | null, now: number): number | null {
  if (!from) return null;
  return ((to ? Date.parse(to) : now) - Date.parse(from)) / 1000;
}

function formatSeconds(value: number): string {
  return value < 60 ? `${value.toFixed(1)}s` : `${Math.floor(value / 60)}m ${Math.round(value % 60)}s`;
}

function shortModel(model: string): string {
  return model
    .split(",")
    .map((m) => m.trim().split("/").pop())
    .join(", ");
}

function TaskIcon({ status }: { status: TaskStatus }) {
  switch (status) {
    case "completed":
      return <Check size={14} strokeWidth={2.75} />;
    case "running":
      return <LoaderCircle size={14} className="spin" />;
    case "failed":
      return <X size={14} strokeWidth={2.75} />;
    case "skipped":
      return <CircleSlash size={14} />;
    default:
      return <CircleDashed size={14} />;
  }
}

function TaskCard({ task, now }: { task: AgentTask; now: number }) {
  const duration = seconds(task.started_at, task.finished_at, now);
  return (
    <div className={`task task-${task.status}`}>
      <div className="task-top">
        <span className="task-icon">
          <TaskIcon status={task.status} />
        </span>
        <span className="task-label">{task.label}</span>
        {duration !== null && <span className="task-time">{formatSeconds(duration)}</span>}
      </div>
      <div className="task-agent">{task.agent}</div>
      {(task.model || task.attempts > 1) && (
        <div className="task-meta">
          {task.model && (
            <span className="model-chip" title={`${task.provider ?? ""} · ${task.model}`}>
              {shortModel(task.model)}
            </span>
          )}
          {task.attempts > 1 && (
            <span className="tries" title="Attempts, including retries and fallbacks to other models">
              {task.attempts} tries
            </span>
          )}
        </div>
      )}
      {task.error && <p className="task-error">{task.error}</p>}
    </div>
  );
}

export function AgentBoard({ run }: { run: GenerationRun }) {
  const active = isRunActive(run);
  const now = useNow(active);
  const done = run.tasks.filter((t) => t.status === "completed").length;
  const tokens = run.tasks.reduce((sum, t) => sum + t.tokens, 0);
  const elapsed = seconds(run.started_at, run.finished_at, now);

  return (
    <section className="card agent-board">
      <header className="board-header">
        <div className="board-title">
          <h2 className="card-title">Agent team</h2>
          <span className="board-run">
            {RUN_TITLES[run.kind] ?? run.kind} · Run #{run.number}
          </span>
          {active && <span className="live-pill">Live</span>}
        </div>
        <div className="board-stats">
          <span>
            {done}/{run.tasks.length} tasks
          </span>
          {elapsed !== null && <span>{formatSeconds(elapsed)}</span>}
          <span>{tokens.toLocaleString()} tokens</span>
        </div>
      </header>

      {run.status === "failed" && run.error && <div className="alert alert-danger">{run.error}</div>}

      <div className="phases">
        {phasesOf(run).map((phase) => {
          const tasks = run.tasks.filter((t) => t.phase === phase.key);
          if (tasks.length === 0) return null;
          return (
            <div className="phase" key={phase.key}>
              <div className="phase-label">
                <span>{phase.label}</span>
                <small>{phase.hint}</small>
              </div>
              <div className="phase-tasks">
                {tasks.map((task) => (
                  <TaskCard key={task.key} task={task} now={now} />
                ))}
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
