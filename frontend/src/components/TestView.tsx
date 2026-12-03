import { ArrowRight, Bot, Check, Sparkles, X } from "lucide-react";
import type { BotLevelReport, TestDocument } from "../api/types";
import { timeAgo } from "../lib/format";
import { Block } from "./DocParts";

const OUTCOME_LABELS: Record<string, string> = {
  exited: "Finished",
  won: "Won",
  timeout: "Timed out",
};

function passed(report: BotLevelReport | undefined): boolean {
  return !!report && (report.outcome === "exited" || report.outcome === "won") && !report.objectives_incomplete?.length;
}

function Outcome({ report }: { report?: BotLevelReport }) {
  if (!report) return <span className="muted">—</span>;
  const ok = passed(report);
  return (
    <span className={`outcome-pill ${ok ? "ok" : "bad"}`}>
      {ok ? <Check size={12} strokeWidth={3} /> : <X size={12} strokeWidth={3} />}
      {OUTCOME_LABELS[report.outcome] ?? report.outcome}
    </span>
  );
}

function Delta({ before, after, unit = "", lowerIsBetter = false }: { before?: number; after?: number; unit?: string; lowerIsBetter?: boolean }) {
  if (before === undefined || after === undefined) return <span className="muted">—</span>;
  const fmt = (v: number) => `${Number.isInteger(v) ? v : v.toFixed(1)}${unit}`;
  if (before === after) return <span>{fmt(after)}</span>;
  const better = lowerIsBetter ? after < before : after > before;
  return (
    <span className="delta">
      <span className="muted">{fmt(before)}</span>
      <ArrowRight size={12} />
      <span className={better ? "delta-good" : "delta-bad"}>{fmt(after)}</span>
    </span>
  );
}

export function TestView({ doc }: { doc: TestDocument }) {
  const { content } = doc;
  const { before, after } = content;
  const total = before.levels.length;
  const name = (id: string) => content.level_names[id] ?? id;
  const allPassed = after.levels_passed === total && total > 0;

  return (
    <section className="card gdd">
      <header className="gdd-header">
        <div>
          <span className="card-title gdd-kicker">
            <Bot size={14} /> Play-test · v{doc.version}
          </span>
          <h2 className="gdd-title">
            {after.levels_passed} of {total} levels finished
            {after.levels_passed !== before.levels_passed && <span className="muted"> (was {before.levels_passed})</span>}
          </h2>
          <p className="muted small">
            Tested code v{content.code_version_tested}
            {content.code_version_after !== content.code_version_tested && ` · balanced into v${content.code_version_after}`} ·{" "}
            {timeAgo(doc.created_at)}
          </p>
        </div>
      </header>

      <div className={`check-banner ${allPassed ? "check-pass" : "check-fail"}`}>
        {allPassed ? <Check size={18} /> : <Bot size={18} />}
        <div>
          <strong>{allPassed ? "The test bot finished every level" : "Some levels still need work"}</strong>
          <p>{content.bot}</p>
        </div>
      </div>

      <Block title="Before and after balancing">
        <div className="table-wrap">
          <table className="table results-table">
            <thead>
              <tr>
                <th>Level</th>
                <th>Before</th>
                <th>After</th>
                <th>Time</th>
                <th>Deaths</th>
                <th>Lowest health</th>
                <th>Kills</th>
              </tr>
            </thead>
            <tbody>
              {before.levels.map((b, i) => {
                const a = after.levels[i];
                return (
                  <tr key={b.level}>
                    <td className="strong">{name(b.level)}</td>
                    <td>
                      <Outcome report={b} />
                    </td>
                    <td>
                      <Outcome report={a} />
                    </td>
                    <td>
                      <Delta before={b.seconds} after={a?.seconds} unit="s" lowerIsBetter />
                    </td>
                    <td>
                      <Delta before={b.deaths} after={a?.deaths} lowerIsBetter />
                    </td>
                    <td>
                      <Delta before={b.min_health_pct} after={a?.min_health_pct} unit="%" />
                    </td>
                    <td>
                      {a ? `${a.enemies_killed}/${a.enemies_total}` : "—"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Block>

      {(content.rounds ?? []).map((round) => (
        <Block key={round.round} title={`Round ${round.round} · Testing agent ${round.analysis.score}/10 (${round.analysis.verdict.replace("_", " ")})`}>
          <p className="round-summary">{round.analysis.summary}</p>
          {round.undone_as_worse && (
            <div className="alert alert-warning">
              These fixes made the game worse in the re-test, so they were undone and the earlier version was kept.
            </div>
          )}
          {round.reverted && (
            <div className="alert alert-warning">The fixes from this round broke the engine check, so they were undone.</div>
          )}
          <div className="issues">
            {round.analysis.issues.map((issue, i) => {
              const targets = issue.targets ?? [];
              const fixed = targets.some((t) => round.revised.includes(t)) && ["critical", "major"].includes(issue.severity);
              return (
                <div className="issue" key={i}>
                  <div className="issue-head">
                    <span className={`severity severity-${issue.severity}`}>{issue.severity}</span>
                    <span className="tag">{issue.level === "all" ? "All levels" : name(issue.level)}</span>
                    {targets.map((t) => (
                      <code key={t} className="target-chip">
                        {t}
                      </code>
                    ))}
                    {fixed && (
                      <span className="revised">
                        <Sparkles size={12} /> Fixed
                      </span>
                    )}
                  </div>
                  <p className="strong">{issue.problem}</p>
                  <p className="muted">Evidence: {issue.evidence}</p>
                  <p>Fix: {issue.fix}</p>
                </div>
              );
            })}
          </div>
        </Block>
      ))}
    </section>
  );
}
