import { Check, Code as CodeIcon, Download, FileCode, FolderOpen, Pencil, Play, Sparkles, TriangleAlert } from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import { api } from "../api/client";
import type { CodeDocument } from "../api/types";
import { timeAgo } from "../lib/format";
import { useToast } from "./Toast";

const KEYWORDS = new Set(
  "extends func var const if elif else for while match return pass break continue and or not in is as await signal enum static true false null self super preload load class_name".split(
    " ",
  ),
);
const TOKEN = /(#.*$)|("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|(\b\d+(?:\.\d+)?\b)|(@\w+|\b[A-Za-z_]\w*\b)/g;

/** Minimal GDScript/JSON highlighting, built as React elements (no innerHTML). */
function highlight(line: string, gdscript: boolean): ReactNode[] {
  if (!gdscript) return [line];
  const out: ReactNode[] = [];
  let last = 0;
  for (const match of line.matchAll(TOKEN)) {
    const index = match.index ?? 0;
    if (index > last) out.push(line.slice(last, index));
    const [text, comment, string, number, word] = match;
    let cls = "";
    if (comment) cls = "tok-comment";
    else if (string) cls = "tok-string";
    else if (number) cls = "tok-number";
    else if (word && KEYWORDS.has(word)) cls = "tok-keyword";
    else if (word && word.startsWith("@")) cls = "tok-keyword";
    else if (word && line.slice(index + text.length).startsWith("(")) cls = "tok-call";
    out.push(cls ? <span key={index} className={cls}>{text}</span> : text);
    last = index + text.length;
  }
  if (last < line.length) out.push(line.slice(last));
  return out;
}

const FOLDER_ORDER = ["game", "game/enemies", "data", "core", "scenes", ""];

function groupFiles(paths: string[]) {
  const groups = new Map<string, string[]>();
  for (const path of paths) {
    const folder = path.includes("/") ? path.slice(0, path.lastIndexOf("/")) : "";
    groups.set(folder, [...(groups.get(folder) ?? []), path]);
  }
  const rank = (folder: string) => {
    const i = FOLDER_ORDER.indexOf(folder);
    return i === -1 ? FOLDER_ORDER.length : i;
  };
  return [...groups.entries()].sort((a, b) => rank(a[0]) - rank(b[0]) || a[0].localeCompare(b[0]));
}

export function CodeView({ doc, projectId }: { doc: CodeDocument; projectId: string }) {
  const toast = useToast();
  const { content } = doc;
  const paths = Object.keys(content.files);
  const generated = new Set(content.generated_files);
  const firstFile = ["game/player.gd", "game/rules.gd", ...content.generated_files].find((p) => p in content.files);
  const [selected, setSelected] = useState(firstFile ?? paths[0]);
  const [launching, setLaunching] = useState<"play" | "editor" | null>(null);
  const groups = useMemo(() => groupFiles(paths), [paths]);
  const code = content.files[selected] ?? "";
  const lines = code.replace(/\n$/, "").split("\n");
  const check = content.check;

  async function launch(mode: "play" | "editor") {
    setLaunching(mode);
    try {
      await api.launchCode(projectId, mode);
      toast(mode === "play" ? "Starting the game in Godot…" : "Opening the project in the Godot editor…");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Couldn't start Godot", "error");
    } finally {
      setLaunching(null);
    }
  }

  return (
    <section className="card gdd">
      <header className="gdd-header">
        <div>
          <span className="card-title gdd-kicker">
            <CodeIcon size={14} /> Godot project · v{doc.version}
          </span>
          <h2 className="gdd-title">
            {paths.length} files · {content.generated_files.length} written by agents
          </h2>
          <p className="muted small">
            Godot {content.engine_version} · from design v{content.gdd_version} and world v{content.world_version} ·{" "}
            {timeAgo(doc.created_at)}
          </p>
        </div>
        <div className="header-actions code-actions">
          <button className="button button-primary" onClick={() => launch("play")} disabled={launching !== null}>
            <Play size={16} /> Play in Godot
          </button>
          <button className="button button-secondary" onClick={() => launch("editor")} disabled={launching !== null}>
            <Pencil size={16} /> Open in editor
          </button>
          <a className="button button-ghost" href={api.codeDownloadUrl(projectId)}>
            <Download size={16} /> .zip
          </a>
        </div>
      </header>

      {!check.ran ? (
        <div className="alert alert-warning">Godot wasn't available, so this project hasn't been run yet.</div>
      ) : check.passed ? (
        <div className="check-banner check-pass">
          <Check size={18} />
          <div>
            <strong>Passed the Godot play-test</strong>
            <p>
              All {check.levels_ok.length} levels loaded, every ability, enemy and rule ran without errors, and every
              level can be finished
              {check.fix_rounds > 0 ? ` (after ${check.fix_rounds} automatic fix round${check.fix_rounds > 1 ? "s" : ""})` : ""}.
            </p>
          </div>
        </div>
      ) : (
        <div className="check-banner check-fail">
          <TriangleAlert size={18} />
          <div>
            <strong>
              The Godot play-test still reports {check.errors.length} problem{check.errors.length === 1 ? "" : "s"}
            </strong>
            <ul>
              {check.errors.slice(0, 6).map((error, i) => (
                <li key={i}>{error}</li>
              ))}
            </ul>
            <p className="muted">The project still opens; regenerate the code or fix these by hand.</p>
          </div>
        </div>
      )}

      <div className="code-browser">
        <nav className="file-tree" aria-label="Files">
          {groups.map(([folder, files]) => (
            <div key={folder || "root"} className="file-group">
              <div className="file-folder">
                <FolderOpen size={14} /> {folder || "project"}
              </div>
              {files.map((path) => (
                <button
                  key={path}
                  className={`file ${path === selected ? "selected" : ""}`}
                  onClick={() => setSelected(path)}
                  title={path}
                >
                  <FileCode size={14} />
                  <span>{path.split("/").pop()}</span>
                  {generated.has(path) && <Sparkles size={12} className="file-ai" aria-label="written by an agent" />}
                </button>
              ))}
            </div>
          ))}
        </nav>

        <div className="code-pane">
          <div className="code-pane-head">
            <code>{selected}</code>
            {generated.has(selected) && <span className="tag tag-ai">Written by an agent</span>}
          </div>
          {content.notes[selected] && <p className="code-note">{content.notes[selected]}</p>}
          <pre className="code-block">
            <code>
              {lines.map((line, i) => (
                <div key={i} className="code-line">
                  <span className="line-no">{i + 1}</span>
                  <span>{highlight(line, selected.endsWith(".gd")) }</span>
                </div>
              ))}
            </code>
          </pre>
        </div>
      </div>

      <p className="muted small">
        Saved to <code>{content.output_dir}</code>. Open <code>project.godot</code> there with Godot 4 to edit the game.
      </p>
    </section>
  );
}
