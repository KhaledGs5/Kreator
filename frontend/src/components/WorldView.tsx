import { ChevronRight, Download, Map as MapIcon, Sparkles } from "lucide-react";
import { useMemo, useState } from "react";
import type { EnemySpec, WorldContent, WorldDocument } from "../api/types";
import { timeAgo } from "../lib/format";
import { downloadFile, slugify } from "../lib/gdd";
import { useHashTab } from "../lib/useHashTab";
import { Block, Bullets, Chips, Fact, Tabs } from "./DocParts";
import { LevelMap, MapLegend, PLACEMENT_LABELS } from "./LevelMap";

type Tab = "overview" | "levels" | "player" | "enemies" | "npcs" | "review";

const TABS: { key: Tab; label: string }[] = [
  { key: "overview", label: "Overview" },
  { key: "levels", label: "Levels" },
  { key: "player", label: "Player" },
  { key: "enemies", label: "Enemies" },
  { key: "npcs", label: "NPCs" },
  { key: "review", label: "Review" },
];
const TAB_KEYS = TABS.map((t) => t.key);

/** Display names for every id in the document (levels, characters). */
function nameIndex(content: WorldContent): Record<string, string> {
  const { player, enemies, npcs } = content.characters;
  return Object.fromEntries([
    ...content.world.levels.map((l) => [l.id, l.name]),
    [player.id, player.name],
    ...enemies.map((e) => [e.id, e.name]),
    ...npcs.map((n) => [n.id, n.name]),
    ["player", "Player"],
    ["enemies", "Enemies"],
    ["npcs", "NPCs"],
    ["end", "End of game"],
  ]);
}

function Difficulty({ value }: { value: number }) {
  return (
    <span className="difficulty" title={`Difficulty ${value} of 5`}>
      {[1, 2, 3, 4, 5].map((i) => (
        <span key={i} className={`pip ${i <= value ? "on" : ""}`} />
      ))}
    </span>
  );
}

function Overview({ content }: { content: WorldContent }) {
  const { world, characters } = content;
  return (
    <>
      <div className="facts">
        <Fact label="World structure">{world.structure}</Fact>
        <Fact label="Navigation">{world.navigation}</Fact>
        <Fact label="Cast">
          {characters.player.name} · {characters.enemies.length} enemy types · {characters.npcs.length} NPCs
        </Fact>
      </div>
      <Block title="Level progression">
        <ol className="level-flow">
          {world.levels.map((level, i) => (
            <li key={level.id}>
              <div className="level-card">
                <div className="level-card-top">
                  <span className="fact-label">Level {i + 1}</span>
                  <Difficulty value={level.difficulty} />
                </div>
                <h3>{level.name}</h3>
                <p className="muted">{level.purpose}</p>
                <Chips items={level.key_features} />
              </div>
              {i < world.levels.length - 1 && <ChevronRight size={18} className="loop-arrow" />}
            </li>
          ))}
        </ol>
      </Block>
    </>
  );
}

function Levels({ content, names }: { content: WorldContent; names: Record<string, string> }) {
  const levels = content.world.levels;
  const [selected, setSelected] = useState(0);
  const level = levels[Math.min(selected, levels.length - 1)];
  const layout = level.layout;

  const counts = useMemo(() => {
    const map = new Map<string, { kind: string; ref: string; count: number }>();
    for (const p of layout.placements) {
      const key = `${p.kind}:${p.ref}`;
      const entry = map.get(key) ?? { kind: p.kind, ref: p.ref, count: 0 };
      entry.count += 1;
      map.set(key, entry);
    }
    return [...map.values()];
  }, [layout]);

  return (
    <>
      <div className="segmented level-picker" role="tablist" aria-label="Level">
        {levels.map((l, i) => (
          <button
            key={l.id}
            role="tab"
            aria-selected={i === selected}
            className={`segment ${i === selected ? "selected" : ""}`}
            onClick={() => setSelected(i)}
          >
            {i + 1}. {l.name}
          </button>
        ))}
      </div>

      <div className="level-layout">
        <div>
          <LevelMap layout={layout} names={names} />
          <MapLegend layout={layout} />
        </div>
        <div className="level-details">
          <div className="level-card-top">
            <h3>{level.name}</h3>
            <Difficulty value={level.difficulty} />
          </div>
          <p>{layout.summary}</p>
          <div className="facts facts-tight">
            <Fact label="Grid">
              {layout.grid_width} × {layout.grid_height} tiles
            </Fact>
            <Fact label="Lighting">{layout.lighting}</Fact>
            <Fact label="Music">{layout.music_mood}</Fact>
            <Fact label="Unlocked by">{level.unlock}</Fact>
          </div>
          <Block title="Objectives">
            <Bullets items={layout.objectives} check />
          </Block>
          <Block title="Pacing">
            <p>{layout.pacing}</p>
          </Block>
        </div>
      </div>

      <Block title="What's placed here">
        <div className="placement-list">
          {counts.map((c) => (
            <span key={`${c.kind}:${c.ref}`} className="placement-item">
              <span className={`legend-pin pin-${c.kind}`} />
              <span className="muted">{PLACEMENT_LABELS[c.kind as keyof typeof PLACEMENT_LABELS] ?? c.kind}</span>
              <span className="strong">{names[c.ref] ?? c.ref}</span>
              {c.count > 1 && <span className="muted">×{c.count}</span>}
            </span>
          ))}
        </div>
      </Block>
    </>
  );
}

function Player({ content }: { content: WorldContent }) {
  const p = content.characters.player;
  return (
    <>
      <div>
        <h3 className="character-name">{p.name}</h3>
        <p className="gdd-pitch">{p.description}</p>
        <p className="appearance">{p.appearance}</p>
      </div>
      <Block title="Stats">
        <div className="stat-grid">
          {p.stats.map((s) => (
            <div className="stat" key={s.name} title={s.description}>
              <span className="stat-value">{Number.isInteger(s.value) ? s.value : s.value.toFixed(1)}</span>
              <span className="stat-name">{s.name}</span>
              <span className="stat-desc">{s.description}</span>
            </div>
          ))}
        </div>
      </Block>
      <Block title="Abilities">
        <div className="item-grid">
          {p.abilities.map((a) => (
            <div className="item-card" key={a.id}>
              <div className="item-title">
                <span>{a.name}</span>
                <kbd>{a.input}</kbd>
              </div>
              <p>{a.description}</p>
              <p className="ability-meta">
                {a.cooldown_seconds > 0 ? `${a.cooldown_seconds}s cooldown` : "No cooldown"}
                {a.cost && a.cost.toLowerCase() !== "none" ? ` · costs ${a.cost}` : ""}
              </p>
            </div>
          ))}
        </div>
      </Block>
      <div className="two-col">
        <Block title="Starting inventory">
          {p.starting_inventory.length ? <Chips items={p.starting_inventory} /> : <p className="muted">Nothing</p>}
        </Block>
        <Block title="Animations to create">
          <Chips items={p.animations} />
        </Block>
      </div>
    </>
  );
}

function StatBar({ label, value, max, unit }: { label: string; value: number; max: number; unit?: string }) {
  return (
    <div className="stat-bar">
      <span className="stat-bar-label">{label}</span>
      <span className="stat-bar-track">
        <span className="stat-bar-fill" style={{ width: `${max > 0 ? Math.max(6, (value / max) * 100) : 0}%` }} />
      </span>
      <span className="stat-bar-value">
        {value}
        {unit}
      </span>
    </div>
  );
}

function EnemyCard({ enemy, max }: { enemy: EnemySpec; max: { health: number; speed: number; damage: number } }) {
  const damage = Math.max(0, ...enemy.attacks.map((a) => a.damage));
  return (
    <div className="enemy-card">
      <div>
        <h3>{enemy.name}</h3>
        <p className="muted">{enemy.description}</p>
      </div>
      <div className="stat-bars">
        <StatBar label="Health" value={enemy.health} max={max.health} />
        <StatBar label="Speed" value={enemy.speed} max={max.speed} unit=" t/s" />
        <StatBar label="Damage" value={damage} max={max.damage} />
      </div>
      <p>{enemy.behavior}</p>
      <div className="state-chain" aria-label="AI states">
        {enemy.ai_states.map((state, i) => (
          <span key={`${state}-${i}`} className="state">
            {state}
            {i < enemy.ai_states.length - 1 && <ChevronRight size={12} />}
          </span>
        ))}
      </div>
      <ul className="attack-list">
        {enemy.attacks.map((a) => (
          <li key={a.name}>
            <span className="strong">{a.name}</span> <span className="muted">· {a.damage} dmg · {a.description}</span>
          </li>
        ))}
      </ul>
      {(enemy.weaknesses.length > 0 || enemy.drops.length > 0) && (
        <div className="enemy-tags">
          {enemy.weaknesses.map((w) => (
            <span key={w} className="tag tag-weak">
              Weak: {w}
            </span>
          ))}
          {enemy.drops.map((d) => (
            <span key={d} className="tag">
              Drops {d}
            </span>
          ))}
        </div>
      )}
      <p className="appearance">{enemy.appearance}</p>
    </div>
  );
}

function Enemies({ content }: { content: WorldContent }) {
  const enemies = content.characters.enemies;
  const max = {
    health: Math.max(...enemies.map((e) => e.health)),
    speed: Math.max(...enemies.map((e) => e.speed)),
    damage: Math.max(0, ...enemies.flatMap((e) => e.attacks.map((a) => a.damage))),
  };
  return (
    <div className="enemy-grid">
      {enemies.map((e) => (
        <EnemyCard key={e.id} enemy={e} max={max} />
      ))}
    </div>
  );
}

function Npcs({ content }: { content: WorldContent }) {
  const npcs = content.characters.npcs;
  if (npcs.length === 0) return <p className="muted">This game has no NPCs.</p>;
  return (
    <div className="enemy-grid">
      {npcs.map((n) => (
        <div className="enemy-card" key={n.id}>
          <div>
            <h3>{n.name}</h3>
            <p className="muted">
              {n.role} · {n.personality}
            </p>
          </div>
          <div className="dialogue">
            {n.dialogue.map((line, i) => (
              <blockquote key={i}>“{line}”</blockquote>
            ))}
          </div>
          <Chips items={n.interactions} />
          <p className="appearance">{n.appearance}</p>
        </div>
      ))}
    </div>
  );
}

function Review({ content, names }: { content: WorldContent; names: Record<string, string> }) {
  const { review, revised = [] } = content;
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
                  <span className="tag">{names[issue.target] ?? issue.target}</span>
                  {revised.includes(issue.target) && (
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

export function WorldView({ doc, gddVersion }: { doc: WorldDocument; gddVersion: number | null }) {
  const [tab, setTab] = useHashTab(TAB_KEYS, "overview", "world-");
  const { content } = doc;
  const names = useMemo(() => nameIndex(content), [content]);
  const stale = gddVersion !== null && content.gdd_version < gddVersion;

  return (
    <section className="card gdd">
      <header className="gdd-header">
        <div>
          <span className="card-title gdd-kicker">
            <MapIcon size={14} /> World & characters · v{doc.version}
          </span>
          <h2 className="gdd-title">
            {content.world.levels.length} levels, {content.characters.enemies.length + content.characters.npcs.length + 1}{" "}
            characters
          </h2>
          <p className="muted small">
            Built from design document v{content.gdd_version} · {timeAgo(doc.created_at)}
          </p>
        </div>
        <div className="header-actions">
          <button
            className="button button-ghost"
            onClick={() =>
              downloadFile(
                `${slugify(content.world.levels[0]?.name ?? "world")}-world-v${doc.version}.json`,
                JSON.stringify(content, null, 2),
                "application/json",
              )
            }
          >
            <Download size={16} /> JSON
          </button>
        </div>
      </header>

      {stale && (
        <div className="alert alert-warning">
          The design document has changed since this world was built (now v{gddVersion}). Redesign to bring them back
          in sync.
        </div>
      )}

      <Tabs tabs={TABS} value={tab} onChange={setTab} />

      <div className="gdd-body" role="tabpanel">
        {tab === "overview" && <Overview content={content} />}
        {tab === "levels" && <Levels content={content} names={names} />}
        {tab === "player" && <Player content={content} />}
        {tab === "enemies" && <Enemies content={content} />}
        {tab === "npcs" && <Npcs content={content} />}
        {tab === "review" && <Review content={content} names={names} />}
      </div>
    </section>
  );
}
