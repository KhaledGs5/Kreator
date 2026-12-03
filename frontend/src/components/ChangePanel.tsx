import { ArrowRight, Check, Clock, LoaderCircle, MessageSquareText, RotateCcw, Sparkles, TriangleAlert, Undo2, X } from "lucide-react";
import { useState, type FormEvent } from "react";
import type { ChangeRequest, ChangeTask } from "../api/types";
import { timeAgo } from "../lib/format";

const EXAMPLES = [
  "Make the zombies 20% slower at night",
  "You win after 5 nights instead of 7",
  "Give the player a red jacket",
  "Add more medkits to the first level",
  "Add a new enemy that spits acid",
  "Add a rooftop level at the end",
  "Remove the hospital level",
  "Redraw everything in a darker comic style",
];

const STATUS: Record<ChangeRequest["status"], { label: string; tone: string }> = {
  queued: { label: "Waiting", tone: "muted" },
  planning: { label: "Planning", tone: "accent" },
  proposed: { label: "Ready to apply", tone: "accent" },
  unclear: { label: "Needs detail", tone: "warn" },
  applying: { label: "Applying", tone: "accent" },
  applied: { label: "Applied", tone: "good" },
  failed: { label: "Not applied", tone: "bad" },
  discarded: { label: "Discarded", tone: "muted" },
  undone: { label: "Undone", tone: "muted" },
  reverted: { label: "Undone", tone: "muted" },
};

const ACTION: Record<ChangeTask["action"], string> = { create: "New", edit: "Edit", delete: "Remove" };

interface Props {
  changes: ChangeRequest[];
  onPlan: (request: string) => Promise<void>;
  onApply: (change: ChangeRequest) => Promise<void>;
  onDiscard: (change: ChangeRequest) => Promise<void>;
  onUndo: (change: ChangeRequest) => Promise<void>;
}

/** "Enemy Programmer ×4, Player Programmer" */
function agentCounts(agents: string[]): string {
  const counts = new Map<string, number>();
  for (const agent of agents) counts.set(agent, (counts.get(agent) ?? 0) + 1);
  return [...counts].map(([agent, n]) => (n > 1 ? `${agent} ×${n}` : agent)).join(", ");
}

function ChangeCard({ change, latestApplied, onApply, onDiscard, onUndo }: {
  change: ChangeRequest;
  latestApplied: boolean;
  onApply: () => void;
  onDiscard: () => void;
  onUndo: () => void;
}) {
  const status = STATUS[change.status];
  const working = change.status === "planning" || change.status === "applying";
  return (
    <div className={`change change-${change.status}`}>
      <div className="change-head">
        <MessageSquareText size={15} className="muted" />
        <span className="change-request">“{change.request}”</span>
        <span className={`change-status tone-${status.tone}`}>
          {working && <LoaderCircle size={12} className="spin" />}
          {change.status === "queued" && <Clock size={12} />}
          {change.status === "queued" && change.queued_action === "apply" ? "Waiting to apply" : status.label}
        </span>
      </div>

      {change.status === "queued" && (
        <p className="muted small">Starts as soon as the agents finish their current job.</p>
      )}
      {change.auto_apply && ["planning", "proposed", "applying"].includes(change.status) && (
        <p className="muted small">
          {change.revert_of ? "Reversing an earlier change while keeping later ones" : "The game changed since this plan, so it's being planned again"}; it applies automatically.
        </p>
      )}

      {change.plan && change.plan.summary && <p className="change-summary">{change.plan.summary}</p>}

      {change.status === "unclear" && change.plan?.question && (
        <p className="change-question">
          <TriangleAlert size={14} /> {change.plan.question}
        </p>
      )}

      {change.plan && change.plan.tasks.length > 0 && ["proposed", "applying"].includes(change.status) && (
        <ol className="change-tasks">
          {change.plan.tasks.map((task) => (
            <li key={task.target}>
              <span className={`change-action action-${task.action}`}>{ACTION[task.action] ?? task.action}</span>
              <span className="change-agent">{task.agent}</span>
              <ArrowRight size={12} className="muted" />
              <span>{task.instruction}</span>
            </li>
          ))}
        </ol>
      )}

      {change.status === "applied" && change.result && (
        <p className="change-done">
          <Check size={14} /> Changed by {agentCounts(change.result.changed.map((c) => c.agent))}
          {change.result.fix_rounds > 0 && ` · ${change.result.fix_rounds} automatic fix round${change.result.fix_rounds > 1 ? "s" : ""}`}
          {" · saved as "}
          {Object.entries(change.result.versions).map(([kind, v]) => `${kind} v${v}`).join(", ") || "project settings"}
        </p>
      )}
      {change.status === "applied" && change.result?.auto && change.result.auto.length > 0 && (
        <p className="muted small">Kept consistent automatically: {change.result.auto.slice(0, 6).join("; ")}
          {change.result.auto.length > 6 && ` and ${change.result.auto.length - 6} more`}</p>
      )}

      {change.status === "failed" && change.error && <p className="change-error">{change.error}</p>}

      <div className="change-foot">
        <span className="muted small">{timeAgo(change.created_at)}</span>
        <div className="change-actions">
          {change.status === "proposed" && (
            <>
              <button className="button button-ghost" onClick={onDiscard}>
                <X size={15} /> Discard
              </button>
              <button className="button button-primary" onClick={onApply}>
                <Sparkles size={15} /> Apply change
              </button>
            </>
          )}
          {(change.status === "unclear" || change.status === "queued") && (
            <button className="button button-ghost" onClick={onDiscard}>
              <X size={15} /> Discard
            </button>
          )}
          {change.status === "applied" && (
            <button
              className="button button-secondary"
              onClick={onUndo}
              title={latestApplied ? "Restore the game exactly as it was before" : "Reverse this change and keep the later ones"}
            >
              <Undo2 size={15} /> Undo
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

export function ChangePanel({ changes, onPlan, onApply, onDiscard, onUndo }: Props) {
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const latestApplied = changes.find((c) => c.status === "applied")?.id;
  const visible = changes.filter((c) => !["discarded"].includes(c.status)).slice(0, 10);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (text.trim().length < 3) return;
    setSending(true);
    try {
      await onPlan(text.trim());
      setText("");
    } finally {
      setSending(false);
    }
  }

  return (
    <section className="card change-panel">
      <h2 className="card-title">Change your game</h2>
      <p className="muted change-intro">
        Describe any change in your own words: edit, add or remove levels, enemies, characters, items, art, rules or
        the store page. The Change Router works out which agents own each part and shows you the plan; nothing
        changes until you apply it. Changes queue up while the agents are busy, and any applied change can be undone.
      </p>
      <form className="change-form" onSubmit={submit}>
        <textarea
          className="input"
          rows={2}
          placeholder="e.g. Make the zombies slower at night, and give the player more health"
          value={text}
          onChange={(e) => setText(e.target.value)}
          disabled={sending}
        />
        <button className="button button-primary" type="submit" disabled={sending || text.trim().length < 3}>
          {sending ? <LoaderCircle size={16} className="spin" /> : <RotateCcw size={16} />} Plan change
        </button>
      </form>
      <div className="examples">
        {EXAMPLES.map((example) => (
          <button key={example} type="button" className="chip" onClick={() => setText(example)}>
            {example}
          </button>
        ))}
      </div>

      {visible.length > 0 && (
        <div className="change-list">
          {visible.map((change) => (
            <ChangeCard
              key={change.id}
              change={change}
              latestApplied={change.id === latestApplied}
              onApply={() => onApply(change)}
              onDiscard={() => onDiscard(change)}
              onUndo={() => onUndo(change)}
            />
          ))}
        </div>
      )}
    </section>
  );
}
