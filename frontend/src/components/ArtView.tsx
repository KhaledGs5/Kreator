import { LoaderCircle, Palette, RefreshCw, Sparkles } from "lucide-react";
import { useState, type FormEvent } from "react";
import type { ArtAsset, ArtDocument } from "../api/types";
import { timeAgo } from "../lib/format";
import { Block, Bullets } from "./DocParts";

const KIND_LABELS: Record<ArtAsset["kind"], string> = {
  character: "Characters",
  tile: "Ground and area tiles",
  item: "Items",
  prop: "Props",
};

const assetUrl = (asset: ArtAsset) =>
  asset.webp ? `data:image/webp;base64,${asset.webp}` : `data:image/svg+xml;utf8,${encodeURIComponent(asset.svg ?? "")}`;
const shotUrl = (b64: string) => `data:image/jpeg;base64,${b64}`;

function shotLabel(name: string): string {
  const night = name.endsWith("_night");
  const base = name.replace(/_night$/, "").replace(/_/g, " ");
  return `${base.charAt(0).toUpperCase()}${base.slice(1)}${night ? " · night" : ""}`;
}

type Repaint = (asset: ArtAsset, note: string) => Promise<void>;

function AssetCard({ asset, revised, onRepaint }: { asset: ArtAsset; revised: boolean; onRepaint?: Repaint }) {
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const [sending, setSending] = useState(false);
  const title = [asset.id, asset.prompt, asset.picked && `Picked ${asset.picked}`].filter(Boolean).join("\n");

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!onRepaint) return;
    setSending(true);
    try {
      await onRepaint(asset, note.trim());
      setOpen(false);
      setNote("");
    } finally {
      setSending(false);
    }
  }

  return (
    <figure className={`asset asset-${asset.kind}`} title={title}>
      <div className="asset-frame">
        <img src={assetUrl(asset)} alt={asset.name} />
        {onRepaint && !open && (
          <button type="button" className="asset-repaint" onClick={() => setOpen(true)} aria-label={`Repaint ${asset.name}`}>
            <RefreshCw size={13} /> Repaint
          </button>
        )}
      </div>
      <figcaption>
        <span>{asset.name}</span>
        {revised && <Sparkles size={11} className="asset-revised" aria-label="redrawn after review" />}
      </figcaption>
      {open && (
        <form className="asset-repaint-form" onSubmit={submit}>
          <input
            className="input"
            autoFocus
            placeholder="What should change? (optional)"
            value={note}
            maxLength={500}
            onChange={(e) => setNote(e.target.value)}
            disabled={sending}
          />
          <div className="asset-repaint-actions">
            <button type="button" className="button button-ghost" onClick={() => setOpen(false)} disabled={sending}>
              Cancel
            </button>
            <button type="submit" className="button button-primary" disabled={sending}>
              {sending ? <LoaderCircle size={14} className="spin" /> : <RefreshCw size={14} />} Repaint
            </button>
          </div>
        </form>
      )}
    </figure>
  );
}

export function ArtView({ doc, onRepaint }: { doc: ArtDocument; onRepaint?: Repaint }) {
  const { content } = doc;
  const { plan } = content;
  const shots = Object.entries(content.screenshots ?? {});
  const [shot, setShot] = useState(0);
  const revised = new Set(content.revised);
  const ground = new Set(plan.ground_colors.map((c) => c.toLowerCase()));

  return (
    <section className="card gdd">
      <header className="gdd-header">
        <div>
          <span className="card-title gdd-kicker">
            <Palette size={14} /> Art pack · v{doc.version}
          </span>
          <h2 className="gdd-title">{plan.style_name}</h2>
          <p className="gdd-tagline">{plan.style_summary}</p>
          <p className="muted small">
            {content.assets.length} assets
            {content.assets.some((a) => a.webp) && ` (${content.assets.filter((a) => a.webp).length} painted)`}
            {content.missing.length > 0 && ` · ${content.missing.length} fell back to simple shapes`} ·{" "}
            {timeAgo(doc.created_at)}
          </p>
        </div>
      </header>

      {shots.length > 0 && (
        <Block title="In the game">
          <div className="shot-main">
            <img src={shotUrl(shots[Math.min(shot, shots.length - 1)][1])} alt={shotLabel(shots[shot][0])} />
          </div>
          <div className="shot-strip">
            {shots.map(([name, b64], i) => (
              <button key={name} className={`shot-thumb ${i === shot ? "selected" : ""}`} onClick={() => setShot(i)}>
                <img src={shotUrl(b64)} alt="" />
                <span>{shotLabel(name)}</span>
              </button>
            ))}
          </div>
        </Block>
      )}

      <Block title="Palette">
        <div className="palette">
          {plan.palette.map((c) => (
            <div key={c.hex + c.name} className="palette-chip" title={`${c.name} · ${c.role}`}>
              <span className="palette-color" style={{ background: c.hex }} />
              <span className="palette-hex">{c.hex}</span>
              <span className="palette-role">{ground.has(c.hex.toLowerCase()) ? "ground" : c.role}</span>
            </div>
          ))}
        </div>
      </Block>

      {(["character", "tile", "item", "prop"] as const).map((kind) => {
        const assets = content.assets.filter((a) => a.kind === kind);
        if (assets.length === 0) return null;
        return (
          <Block key={kind} title={`${KIND_LABELS[kind]} · ${assets.length}`}>
            <div className={`asset-grid asset-grid-${kind}`}>
              {assets.map((a) => (
                <AssetCard key={a.id} asset={a} revised={revised.has(a.id)} onRepaint={onRepaint} />
              ))}
            </div>
          </Block>
        );
      })}

      <div className="two-col">
        <Block title="Style rules">
          <Bullets items={plan.rules} />
        </Block>
        {content.review && (
          <Block title={`Art critic · ${content.review.score}/10`}>
            <p>{content.review.summary}</p>
            {content.review.issues.length > 0 && (
              <ul className="bullets critic-notes">
                {content.review.issues.map((issue, i) => (
                  <li key={i}>
                    <code>{issue.asset}</code> {issue.problem}
                    {revised.has(issue.asset) && <span className="revised"> · redrawn</span>}
                  </li>
                ))}
              </ul>
            )}
          </Block>
        )}
      </div>
    </section>
  );
}
