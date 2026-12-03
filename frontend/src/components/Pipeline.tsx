import { Check, LoaderCircle } from "lucide-react";
import type { ProjectStatus } from "../api/types";
import { STAGES, stageStates } from "../lib/catalog";

/** Compact segmented bar for project cards. */
export function PipelineBar({ status }: { status: ProjectStatus }) {
  const states = stageStates(status);
  const done = states.filter((s) => s === "done").length;
  return (
    <div className="pipeline-bar" aria-label={`${done} of ${STAGES.length} stages complete`}>
      {states.map((state, i) => (
        <span key={STAGES[i].key} className={`pipeline-seg seg-${state}`} title={STAGES[i].label} />
      ))}
    </div>
  );
}

/** Full vertical timeline of the agent pipeline. */
export function PipelineTimeline({ status, art }: { status: ProjectStatus; art?: { done?: boolean; running?: boolean } }) {
  const states = stageStates(status, art);
  return (
    <ol className="timeline">
      {STAGES.map((stage, i) => {
        const state = states[i];
        const Icon = stage.icon;
        return (
          <li key={stage.key} className={`timeline-step step-${state}`}>
            <span className="timeline-node">
              {state === "done" ? (
                <Check size={16} strokeWidth={2.5} />
              ) : state === "active" ? (
                <LoaderCircle size={16} className="spin" />
              ) : (
                <Icon size={16} />
              )}
            </span>
            <div className="timeline-content">
              <div className="timeline-title">
                <span>{stage.label}</span>
                <span className="timeline-agent">{stage.agent}</span>
              </div>
              <p>{stage.description}</p>
            </div>
          </li>
        );
      })}
    </ol>
  );
}
