import type { ProjectStatus } from "../api/types";
import { STATUS_LABELS } from "../lib/catalog";

const RUNNING: ProjectStatus[] = ["planning", "designing", "generating", "testing", "building"];

export function StatusBadge({ status }: { status: ProjectStatus }) {
  const tone = status === "completed" ? "success" : status === "failed" ? "danger" : RUNNING.includes(status) ? "accent" : "neutral";
  return (
    <span className={`badge badge-${tone}`}>
      <span className={`badge-dot ${RUNNING.includes(status) ? "pulse" : ""}`} />
      {STATUS_LABELS[status]}
    </span>
  );
}
