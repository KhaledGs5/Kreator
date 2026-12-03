import { Check, Download, Gamepad2, Package, Play } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import type { BuildDocument } from "../api/types";
import { timeAgo } from "../lib/format";
import { Block, Bullets } from "./DocParts";
import { useToast } from "./Toast";

export function ReleaseView({ doc, projectId }: { doc: BuildDocument; projectId: string }) {
  const toast = useToast();
  const [launching, setLaunching] = useState(false);
  const { content } = doc;
  const page = content.store_page;
  const megabytes = (content.bundle.bytes / 1_000_000).toFixed(0);

  async function play() {
    setLaunching(true);
    try {
      await api.launchCode(projectId, "play");
      toast("Starting the game in Godot…");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Couldn't start Godot", "error");
    } finally {
      setLaunching(false);
    }
  }

  return (
    <section className="card gdd release">
      <header className="gdd-header">
        <div>
          <span className="card-title gdd-kicker">
            <Package size={14} /> Release · v{doc.version}
          </span>
          <p className="muted small">
            Built from code v{content.code_version} with Godot {content.engine_version} · {timeAgo(doc.created_at)}
          </p>
        </div>
      </header>

      <div className="store-hero">
        <div className="store-art" aria-hidden="true">
          <Gamepad2 size={44} />
        </div>
        <div className="store-head">
          <h2 className="store-title">{page.title}</h2>
          <p className="gdd-tagline">{page.tagline}</p>
          <p>{page.short_description}</p>
          <div className="store-actions">
            <a className="button button-primary button-lg" href={api.buildDownloadUrl(projectId)}>
              <Download size={18} /> Download for Windows · {megabytes} MB
            </a>
            <button className="button button-secondary button-lg" onClick={play} disabled={launching}>
              <Play size={18} /> Play now
            </button>
          </div>
          {content.verified && (
            <p className="verified">
              <Check size={14} /> Verified by Godot: every level loads and runs. Unzip and double-click Play.bat, nothing to
              install.
            </p>
          )}
        </div>
      </div>

      {content.trailer && (
        <div className="store-trailer">
          <video src={api.trailerUrl(projectId)} controls muted playsInline preload="metadata" />
          <a className="muted small" href={api.trailerUrl(projectId)} download={content.trailer.file}>
            Download the trailer (MP4 · {Math.max(1, Math.round(content.trailer.bytes / 1e6))} MB)
          </a>
        </div>
      )}

      {Object.keys(content.screenshots ?? {}).length > 0 && (
        <div className="store-shots">
          {Object.entries(content.screenshots ?? {}).map(([name, b64]) => (
            <img key={name} src={`data:image/jpeg;base64,${b64}`} alt={name.replace(/_/g, " ")} />
          ))}
        </div>
      )}

      <div className="two-col">
        <Block title="About">
          {page.description.split(/\n\s*\n/).map((paragraph, i) => (
            <p key={i} className="store-paragraph">
              {paragraph}
            </p>
          ))}
        </Block>
        <Block title="Features">
          <Bullets items={page.features} check />
        </Block>
      </div>
      <div className="two-col">
        <Block title="How to play">
          <Bullets items={page.how_to_play} />
        </Block>
        <Block title="Controls">
          <div className="chip-row">
            {content.controls.split(/\s{3,}/).map((control) => (
              <span key={control} className="tag">
                {control}
              </span>
            ))}
          </div>
        </Block>
      </div>
    </section>
  );
}
