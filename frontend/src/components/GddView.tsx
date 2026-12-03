import { ChevronRight, Download, FileText, Sparkles } from "lucide-react";
import type { DesignDocument, GddContent } from "../api/types";
import { downloadFile, GDD_SECTIONS, gddToMarkdown, parseSwatch, slugify } from "../lib/gdd";
import { timeAgo } from "../lib/format";
import { useHashTab } from "../lib/useHashTab";
import { Block, Bullets, Chips, Fact, ItemCards, named, Tabs } from "./DocParts";

type Tab = "overview" | keyof GddContent["sections"] | "review";

export const GDD_TABS: { key: Tab; label: string }[] = [
  { key: "overview", label: "Overview" },
  ...Object.entries(GDD_SECTIONS).map(([key, label]) => ({ key: key as Tab, label })),
  { key: "review", label: "Review" },
];
function Overview({ content }: { content: GddContent }) {
  const c = content.concept;
  return (
    <>
      <p className="gdd-pitch">{c.pitch}</p>
      <div className="facts">
        <Fact label="Perspective">{c.perspective}</Fact>
        <Fact label="Audience">{c.target_audience}</Fact>
        <Fact label="Core fantasy">{c.core_fantasy}</Fact>
        <Fact label="Setting">{c.setting}</Fact>
        <Fact label="Hook">{c.unique_hook}</Fact>
      </div>
      <Block title="Design pillars">
        <ol className="pillars">
          {c.design_pillars.map((pillar, i) => (
            <li key={i}>
              <span className="pillar-num">{i + 1}</span>
              <span>{pillar}</span>
            </li>
          ))}
        </ol>
      </Block>
    </>
  );
}

function Gameplay({ s }: { s: GddContent["sections"]["gameplay"] }) {
  return (
    <>
      <Block title="Core loop">
        <ol className="loop">
          {s.core_loop.map((step, i) => (
            <li key={i}>
              <span className="loop-step">{step}</span>
              {i < s.core_loop.length - 1 && <ChevronRight size={16} className="loop-arrow" />}
            </li>
          ))}
        </ol>
      </Block>
      <Block title="Mechanics">
        <ItemCards items={named(s.mechanics)} />
      </Block>
      <div className="two-col">
        <Block title="Controls">
          <table className="table">
            <tbody>
              {s.controls.map((c, i) => (
                <tr key={i}>
                  <td>{c.action}</td>
                  <td>
                    <kbd>{c.input}</kbd>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Block>
        <Block title="Player abilities">
          <Bullets items={s.player_abilities} />
        </Block>
      </div>
    </>
  );
}

function Progression({ s }: { s: GddContent["sections"]["progression"] }) {
  return (
    <>
      <div className="two-col">
        <Block title="A session">
          <p>{s.session_structure}</p>
        </Block>
        <Block title="Difficulty curve">
          <p>{s.difficulty_curve}</p>
        </Block>
      </div>
      <Block title="Progression systems">
        <ItemCards items={named(s.progression_systems)} />
      </Block>
      {s.economy.length > 0 && (
        <Block title="Economy">
          <table className="table">
            <thead>
              <tr>
                <th>Resource</th>
                <th>Source</th>
                <th>Spent on</th>
              </tr>
            </thead>
            <tbody>
              {s.economy.map((e, i) => (
                <tr key={i}>
                  <td className="strong">{e.resource}</td>
                  <td>{e.source}</td>
                  <td>{e.use}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Block>
      )}
      <div className="two-col">
        <div className="outcome outcome-win">
          <span className="fact-label">Win</span>
          <p>{s.win_condition}</p>
        </div>
        <div className="outcome outcome-lose">
          <span className="fact-label">Lose</span>
          <p>{s.lose_condition}</p>
        </div>
      </div>
    </>
  );
}

function Narrative({ s }: { s: GddContent["sections"]["narrative"] }) {
  return (
    <>
      <p className="gdd-pitch">{s.story_premise}</p>
      <div className="facts">
        <Fact label="Tone">{s.tone}</Fact>
      </div>
      <Block title="Characters">
        <ItemCards items={s.key_characters.map((c) => ({ title: `${c.name} · ${c.role}`, body: c.description }))} />
      </Block>
      {s.enemies.length > 0 && (
        <Block title="Enemies">
          <ItemCards items={s.enemies.map((e) => ({ title: e.name, body: e.behavior, tag: e.threat }))} />
        </Block>
      )}
      <Block title="Locations">
        <ItemCards items={named(s.locations)} />
      </Block>
    </>
  );
}

function ArtAudio({ s }: { s: GddContent["sections"]["art_audio"] }) {
  return (
    <>
      <p className="gdd-pitch">{s.art_style}</p>
      <Block title="Palette">
        <div className="swatches">
          {s.color_palette.map((entry, i) => {
            const { name, color } = parseSwatch(entry);
            return (
              <div className="swatch" key={i}>
                <span className="swatch-color" style={{ background: color ?? "var(--surface-2)" }} />
                <span className="swatch-name">{name}</span>
                {color && <code>{color.toUpperCase()}</code>}
              </div>
            );
          })}
        </div>
      </Block>
      <div className="two-col">
        <Block title="UI style">
          <p>{s.ui_style}</p>
        </Block>
        <Block title="Music">
          <p>{s.music}</p>
        </Block>
      </div>
      {s.visual_references.length > 0 && (
        <Block title="Visual references">
          <Chips items={s.visual_references} />
        </Block>
      )}
      <Block title="Sound effects">
        <Chips items={s.sound_effects} />
      </Block>
    </>
  );
}

function Technical({ s }: { s: GddContent["sections"]["technical"] }) {
  return (
    <>
      <p className="gdd-pitch">{s.engine_notes}</p>
      <Block title="MVP scope · first playable version">
        <Bullets items={s.mvp_scope} check />
      </Block>
      <Block title="Scenes">
        <ItemCards items={s.scenes.map((sc) => ({ title: sc.name, body: sc.purpose }))} />
      </Block>
      <Block title="Core systems">
        <ItemCards items={named(s.core_systems)} />
      </Block>
      <div className="two-col">
        {s.stretch_goals.length > 0 && (
          <Block title="Stretch goals">
            <Bullets items={s.stretch_goals} />
          </Block>
        )}
        {s.risks.length > 0 && (
          <Block title="Risks">
            <Bullets items={s.risks} />
          </Block>
        )}
      </div>
    </>
  );
}

function Review({ content }: { content: GddContent }) {
  const { review, revised_sections: revised = [] } = content;
  return (
    <>
      <div className="review-head">
        <div className="score">
          <span className="score-value">{review.score}</span>
          <span className="score-max">/10</span>
        </div>
        <div>
          <h4>Critic Agent verdict</h4>
          <p>{review.summary}</p>
        </div>
      </div>
      {review.strengths.length > 0 && (
        <Block title="Strengths">
          <Bullets items={review.strengths} />
        </Block>
      )}
      <Block title={review.issues.length ? "Issues found in the first drafts" : "Issues"}>
        {review.issues.length === 0 ? (
          <p className="muted">No consistency issues found.</p>
        ) : (
          <div className="issues">
            {review.issues.map((issue, i) => (
              <div className="issue" key={i}>
                <div className="issue-head">
                  <span className="tag">{GDD_SECTIONS[issue.section] ?? issue.section}</span>
                  {revised.includes(issue.section) && (
                    <span className="revised">
                      <Sparkles size={12} /> Revised
                    </span>
                  )}
                </div>
                <p className="strong">{issue.problem}</p>
                <p className="muted">{issue.fix}</p>
              </div>
            ))}
          </div>
        )}
      </Block>
    </>
  );
}

const GDD_TAB_KEYS = GDD_TABS.map((t) => t.key);

export function GddView({ doc }: { doc: DesignDocument }) {
  const [tab, setTab] = useHashTab(GDD_TAB_KEYS, "overview");
  const { content } = doc;
  const s = content.sections;
  const filename = `${slugify(content.title)}-gdd-v${doc.version}`;

  return (
    <section className="card gdd">
      <header className="gdd-header">
        <div>
          <span className="card-title gdd-kicker">
            <FileText size={14} /> Game design document · v{doc.version}
          </span>
          <h2 className="gdd-title">{content.concept.title}</h2>
          <p className="gdd-tagline">{content.concept.tagline}</p>
          <p className="muted small">Written {timeAgo(doc.created_at)}</p>
        </div>
        <div className="header-actions">
          <button
            className="button button-secondary"
            onClick={() => downloadFile(`${filename}.md`, gddToMarkdown(doc), "text/markdown")}
          >
            <Download size={16} /> Markdown
          </button>
          <button
            className="button button-ghost"
            onClick={() => downloadFile(`${filename}.json`, JSON.stringify(content, null, 2), "application/json")}
          >
            JSON
          </button>
        </div>
      </header>

      <Tabs tabs={GDD_TABS} value={tab} onChange={setTab} />

      <div className="gdd-body" role="tabpanel">
        {tab === "overview" && <Overview content={content} />}
        {tab === "gameplay" && <Gameplay s={s.gameplay} />}
        {tab === "progression" && <Progression s={s.progression} />}
        {tab === "narrative" && <Narrative s={s.narrative} />}
        {tab === "art_audio" && <ArtAudio s={s.art_audio} />}
        {tab === "technical" && <Technical s={s.technical} />}
        {tab === "review" && <Review content={content} />}
      </div>
    </section>
  );
}