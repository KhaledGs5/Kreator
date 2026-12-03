import {
  ArrowLeft,
  Bot,
  Calendar,
  Download,
  Package,
  Palette as PaletteIcon,
  Code as CodeIcon,
  Cpu,
  FileText,
  LoaderCircle,
  Map as MapIcon,
  Pencil,
  RotateCcw,
  Sparkles,
  Tag,
  Trash2,
  TriangleAlert,
} from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { ApiError, api } from "../api/client";
import type { ArtDocument, BuildDocument, ChangeRequest, CodeDocument, DesignDocument, GenerationRun, Project, TestDocument, WorldDocument } from "../api/types";
import { AgentBoard, isRunActive } from "../components/AgentBoard";
import { ArtView } from "../components/ArtView";
import { ChangePanel } from "../components/ChangePanel";
import { CodeView } from "../components/CodeView";
import { ReleaseView } from "../components/ReleaseView";
import { TestView } from "../components/TestView";
import { GddView } from "../components/GddView";
import { Modal } from "../components/Modal";
import { PipelineTimeline } from "../components/Pipeline";
import { ProjectForm } from "../components/ProjectForm";
import { StatusBadge } from "../components/StatusBadge";
import { useToast } from "../components/Toast";
import { WorldView } from "../components/WorldView";
import { engineLabel, platformInfo } from "../lib/catalog";
import { capitalize, formatDate, timeAgo } from "../lib/format";

type LoadState = { kind: "loading" } | { kind: "error"; message: string; notFound: boolean } | { kind: "ready"; project: Project };
type Workflow = "gdd" | "design" | "art" | "code" | "test" | "build";
type DocTab = "gdd" | "world" | "art" | "code" | "test" | "build";

const DOC_FOR_RUN: Record<string, DocTab> = { gdd: "gdd", design: "world", art: "art", code: "code", test: "test", build: "build" };
const DONE_MESSAGE: Record<string, string> = {
  gdd: "Design document ready",
  design: "World and characters ready",
  art: "Art pack ready",
  change_plan: "The change plan is ready to review",
  change: "Change applied",
  code: "Your Godot project is ready",
  test: "Play-test finished",
  build: "Your game is released",
};

const POLL_MS = 1500;

const RUNNING_COPY: Record<string, { title: string; body: string }> = {
  gdd: {
    title: "Agents are writing the design document",
    body: "A concept agent sets the direction, five section agents write in parallel, then a critic checks their work. Usually 15–60 seconds on free models.",
  },
  design: {
    title: "Agents are building the world and characters",
    body: "Two leads plan the levels and cast, six designers build them in parallel, then a critic checks it all fits. Usually 30–90 seconds.",
  },
  change_plan: {
    title: "Planning your change",
    body: "The Change Router is working out which agents own the parts your request touches.",
  },
  change: {
    title: "Applying your change",
    body: "Each agent revises its own part, then Godot checks the game still works. Nothing is saved unless it passes.",
  },
  art: {
    title: "The art team is drawing",
    body: "An Art Director sets the style, artists draw tiles, characters, items and props in parallel, Godot renders them into the game, and a critic with eyes flags what to redraw. Usually 3-5 minutes; a Godot window opens briefly for screenshots.",
  },
  test: {
    title: "The game is being play-tested",
    body: "A bot plays every level in Godot, the Testing agent reads the results, and fixes go back to the code agents before a second play-test. Usually 30–90 seconds.",
  },
  build: {
    title: "Building the release",
    body: "The Game Builder writes the store page, Godot checks the final game, and the Windows build is packaged with the Godot runtime. Usually under a minute.",
  },
  code: {
    title: "Agents are writing the game code",
    body: "Programmers write the player, every enemy and the rules in parallel. Godot then plays every level, and errors go back to their author to fix. Usually 30–120 seconds.",
  },
};

function initialDocTab(hasWorld: boolean, hasCode: boolean, hasTest: boolean, hasBuild: boolean): DocTab {
  const hash = window.location.hash.slice(1);
  if (hash === "release" && hasBuild) return "build";
  if (hash === "playtest" && hasTest) return "test";
  if (hash === "code" && hasCode) return "code";
  if (hash === "art") return "art";
  if (hash.startsWith("world-")) return "world";
  if (hash) return "gdd";
  return hasBuild ? "build" : hasTest ? "test" : hasCode ? "code" : hasWorld ? "world" : "gdd";
}

export function ProjectDetailPage() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const toast = useToast();
  const [state, setState] = useState<LoadState>({ kind: "loading" });
  const [run, setRun] = useState<GenerationRun | null>(null);
  const [gdd, setGdd] = useState<DesignDocument | null>(null);
  const [world, setWorld] = useState<WorldDocument | null>(null);
  const [code, setCode] = useState<CodeDocument | null>(null);
  const [test, setTest] = useState<TestDocument | null>(null);
  const [art, setArt] = useState<ArtDocument | null>(null);
  const [changes, setChanges] = useState<ChangeRequest[]>([]);
  const [build, setBuild] = useState<BuildDocument | null>(null);
  const [docTab, setDocTab] = useState<DocTab>("gdd");
  const [starting, setStarting] = useState<Workflow | null>(null);
  const [artSkipped, setArtSkipped] = useState(false);
  const [editing, setEditing] = useState(false);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);

  useEffect(() => {
    setState({ kind: "loading" });
    setRun(null);
    setGdd(null);
    setWorld(null);
    setCode(null);
    setTest(null);
    setBuild(null);
    setArt(null);
    Promise.all([
      api.getProject(id),
      api.getLatestRun(id),
      api.getDesignDocument(id),
      api.getWorld(id),
      api.getCode(id),
      api.getTest(id),
      api.getBuild(id),
      api.getArt(id),
      api.listChanges(id),
    ])
      .then(([project, latestRun, latestGdd, latestWorld, latestCode, latestTest, latestBuild, latestArt, latestChanges]) => {
        setState({ kind: "ready", project });
        setRun(latestRun);
        setGdd(latestGdd);
        setWorld(latestWorld);
        setCode(latestCode);
        setTest(latestTest);
        setBuild(latestBuild);
        setArt(latestArt);
        setChanges(latestChanges);
        setDocTab(initialDocTab(latestWorld !== null, latestCode !== null, latestTest !== null, latestBuild !== null));
      })
      .catch((err: Error) =>
        setState({
          kind: "error",
          message: err.message,
          // An invalid UUID in the URL comes back as 422; treat it like a missing project.
          notFound: err instanceof ApiError && (err.status === 404 || err.status === 422),
        }),
      );
  }, [id]);

  // While agents are working (or the autopilot is between steps), poll; when a run ends, load the results.
  const runActive = isRunActive(run);
  const autopilotOn = state.kind === "ready" && state.project.autopilot;
  const handledRun = useRef("");
  useEffect(() => {
    if (!runActive && !autopilotOn) return;
    let cancelled = false;
    const timer = setInterval(async () => {
      try {
        const next = await api.getLatestRun(id);
        if (cancelled || !next) return;
        if (isRunActive(next)) {
          setRun(next);
          // Queued changes start one after another; keep their statuses current.
          const [latestChanges, project] = await Promise.all([api.listChanges(id), api.getProject(id)]);
          if (!cancelled) {
            setChanges(latestChanges);
            setState({ kind: "ready", project });
          }
          return;
        }
        if (handledRun.current === `${next.id}:${next.status}`) {
          // Between autopilot steps: just watch for the next run (or the autopilot finishing).
          const project = await api.getProject(id);
          if (!cancelled) setState({ kind: "ready", project });
          return;
        }
        handledRun.current = `${next.id}:${next.status}`;
        const [project, latestGdd, latestWorld, latestCode, latestTest, latestBuild, latestArt, latestChanges] = await Promise.all([
          api.getProject(id),
          api.getDesignDocument(id),
          api.getWorld(id),
          api.getCode(id),
          api.getTest(id),
          api.getBuild(id),
          api.getArt(id),
          api.listChanges(id),
        ]);
        if (cancelled) return;
        setState({ kind: "ready", project });
        setGdd(latestGdd);
        setWorld(latestWorld);
        setCode(latestCode);
        setTest(latestTest);
        setBuild(latestBuild);
        setArt(latestArt);
        setChanges(latestChanges);
        setRun(next);
        if (next.status === "completed") {
          if (DOC_FOR_RUN[next.kind]) setDocTab(DOC_FOR_RUN[next.kind]);
          toast(DONE_MESSAGE[next.kind] ?? "Done");
        } else {
          toast("Generation failed. See the agent board for details.", "error");
        }
      } catch {
        // Transient network error: keep polling.
      }
    }, POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [id, runActive, autopilotOn, toast]);

  if (state.kind === "loading") {
    return (
      <div className="page center-state">
        <LoaderCircle size={28} className="spin muted" />
      </div>
    );
  }

  if (state.kind === "error") {
    return (
      <div className="page center-state">
        <div className="empty-hero">
          <div className="empty-icon">
            <TriangleAlert size={28} />
          </div>
          <h2>{state.notFound ? "Game not found" : "Couldn't load this game"}</h2>
          <p>{state.notFound ? "It may have been deleted." : state.message}</p>
          <Link to="/" className="button button-secondary">
            <ArrowLeft size={16} /> Back to studio
          </Link>
        </div>
      </div>
    );
  }

  const { project } = state;
  const platform = platformInfo(project.platform);
  const PlatformIcon = platform.icon;

  async function start(workflow: Workflow) {
    setStarting(workflow);
    try {
      const startRun = { gdd: api.startGeneration, design: api.startDesign, art: api.startArt, code: api.startCode, test: api.startTest, build: api.startBuild }[workflow];
      const started = await startRun(project.id);
      setRun(started);
      // Art is optional polish and keeps the project's status.
      const status = workflow === "art" ? project.status : ({ gdd: "planning", design: "designing", code: "generating", test: "testing", build: "building" } as const)[workflow];
      setState({ kind: "ready", project: { ...project, status } });
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        toast(err.message, "error");
        setRun(await api.getLatestRun(project.id));
      } else {
        toast(err instanceof Error ? err.message : "Couldn't start generation", "error");
      }
    } finally {
      setStarting(null);
    }
  }

  async function handleDelete() {
    setDeleting(true);
    try {
      await api.deleteProject(project.id);
      toast(`"${project.name}" deleted`);
      navigate("/");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Delete failed", "error");
      setDeleting(false);
      setConfirmingDelete(false);
    }
  }

  const spinner = (workflow: Workflow, icon: ReactNode) =>
    starting === workflow ? <LoaderCircle size={16} className="spin" /> : icon;

  function nextStep() {
    if (runActive && run) {
      const copy = RUNNING_COPY[run.kind] ?? RUNNING_COPY.gdd;
      return (
        <>
          <div>
            <h3>{copy.title}</h3>
            <p className="muted">{copy.body}</p>
          </div>
          <button className="button button-primary" disabled>
            <LoaderCircle size={16} className="spin" /> Working…
          </button>
        </>
      );
    }
    if (!gdd) {
      return (
        <>
          <div>
            <h3>Step 1 · Generate the design document</h3>
            <p className="muted">
              A team of small agents on free models turns this idea into a complete game design document: gameplay,
              progression, story, art direction and a technical plan.
            </p>
          </div>
          <button className="button button-primary" onClick={() => start("gdd")} disabled={starting !== null}>
            {spinner("gdd", <Sparkles size={16} />)} Generate design
          </button>
        </>
      );
    }
    const regenerate = (workflow: Workflow, label: string) => (
      <button className="button button-ghost" onClick={() => start(workflow)} disabled={starting !== null}>
        {spinner(workflow, <RotateCcw size={16} />)} {label}
      </button>
    );
    if (!world) {
      return (
        <>
          <div>
            <h3>Step 2 · Build the world and characters</h3>
            <p className="muted">
              Level designers lay out each level on a tile grid, and character designers write the player, enemies and
              NPCs, all from the design document.
            </p>
          </div>
          <div className="step-actions">
            <button className="button button-primary" onClick={() => start("design")} disabled={starting !== null}>
              {spinner("design", <MapIcon size={16} />)} Design world
            </button>
            {regenerate("gdd", "Regenerate GDD")}
          </div>
        </>
      );
    }
    if (project.game_engine !== "godot") {
      return (
        <>
          <div>
            <h3>Step 3 · Code needs Godot</h3>
            <p className="muted">
              Kreator's code agents build Godot projects for now. Edit the game and switch its engine to Godot to
              generate playable code.
            </p>
          </div>
          <div className="step-actions">
            <button className="button button-secondary" onClick={() => setEditing(true)}>
              <Pencil size={16} /> Change engine
            </button>
            {regenerate("design", "Redesign world")}
          </div>
        </>
      );
    }
    const artButton = regenerate("art", art ? "Redraw art" : "Create art");
    if (!code && !art && !artSkipped) {
      return (
        <>
          <div>
            <h3>Step 3 · Create the art</h3>
            <p className="muted">
              An Art Director sets one style; tile, character, item and prop artists draw in parallel; Godot renders
              it all into the game and a critic with eyes sends back what to redraw.
            </p>
          </div>
          <div className="step-actions">
            <button className="button button-primary" onClick={() => start("art")} disabled={starting !== null}>
              {spinner("art", <PaletteIcon size={16} />)} Create art
            </button>
            <button className="button button-ghost" onClick={() => setArtSkipped(true)}>
              Skip to code
            </button>
          </div>
        </>
      );
    }
    if (!code) {
      return (
        <>
          <div>
            <h3>Step 4 · Generate the game code</h3>
            <p className="muted">
              Code agents write the player, every enemy and the rules for a Godot 4 project. Godot then plays every
              level to check it works and can be finished.
            </p>
          </div>
          <div className="step-actions">
            <button className="button button-primary" onClick={() => start("code")} disabled={starting !== null}>
              {spinner("code", <CodeIcon size={16} />)} Generate code
            </button>
            {artButton}
          </div>
        </>
      );
    }
    // A test or build is current only if it was made from the latest code.
    const testCurrent = test !== null && test.content.code_version_after >= code.version;
    const buildCurrent = build !== null && build.content.code_version >= code.version;
    if (!testCurrent) {
      return (
        <>
          <div>
            <h3>Step 5 · Play-test and balance</h3>
            <p className="muted">
              A bot plays every level in Godot. The Testing agent reads the results, sends fixes for unfair or
              unfinishable levels back to the code agents, and the bot plays again.
            </p>
          </div>
          <div className="step-actions">
            <button className="button button-primary" onClick={() => start("test")} disabled={starting !== null}>
              {spinner("test", <Bot size={16} />)} Play-test
            </button>
            {regenerate("code", "Regenerate code")}
            {artButton}
          </div>
        </>
      );
    }
    if (!buildCurrent) {
      return (
        <>
          <div>
            <h3>Step 6 · Build the release</h3>
            <p className="muted">
              The Game Builder writes the store page and packages a Windows build with the Godot runtime, so it runs
              with a double-click and nothing to install.
            </p>
          </div>
          <div className="step-actions">
            <button className="button button-primary" onClick={() => start("build")} disabled={starting !== null}>
              {spinner("build", <Package size={16} />)} Build release
            </button>
            {regenerate("test", "Play-test again")}
            {artButton}
          </div>
        </>
      );
    }
    return (
      <>
        <div>
          <h3>Your game is released</h3>
          <p className="muted">
            Download it from the Release tab, or regenerate any step to keep improving it. Every version is kept.
          </p>
        </div>
        <div className="step-actions">
          <a className="button button-primary" href={api.buildDownloadUrl(project.id)}>
            <Download size={16} /> Download
          </a>
          {regenerate("test", "Play-test again")}
          {artButton}
        </div>
      </>
    );
  }

  const docs: { key: DocTab; label: string; icon: ReactNode; available: boolean }[] = [
    { key: "build", label: "Release", icon: <Package size={16} />, available: build !== null },
    { key: "test", label: "Play-test", icon: <Bot size={16} />, available: test !== null },
    { key: "code", label: "Game code", icon: <CodeIcon size={16} />, available: code !== null },
    { key: "art", label: "Art", icon: <PaletteIcon size={16} />, available: art !== null },
    { key: "world", label: "World & characters", icon: <MapIcon size={16} />, available: world !== null },
    { key: "gdd", label: "Design document", icon: <FileText size={16} />, available: gdd !== null },
  ];
  const availableDocs = docs.filter((d) => d.available);
  const activeDoc: DocTab | null = availableDocs.some((d) => d.key === docTab) ? docTab : (availableDocs[0]?.key ?? null);

  return (
    <div className="page">
      <Link to="/" className="back-link">
        <ArrowLeft size={16} /> Studio
      </Link>

      <header className="page-header detail-header">
        <div>
          <div className="detail-title-row">
            <h1>{project.name}</h1>
            <StatusBadge status={project.status} />
          </div>
          <div className="meta-list">
            <span className="meta-icon">
              <Cpu size={14} /> {engineLabel(project.game_engine)}
            </span>
            <span className="meta-icon">
              <PlatformIcon size={14} /> {platform.label}
            </span>
            <span className="meta-icon">
              <Tag size={14} /> {capitalize(project.genre)}
            </span>
            <span className="meta-icon" title={formatDate(project.created_at)}>
              <Calendar size={14} /> Created {timeAgo(project.created_at)}
            </span>
          </div>
        </div>
        <div className="header-actions">
          <button className="button button-secondary" onClick={() => setEditing(true)} disabled={runActive}>
            <Pencil size={16} /> Edit
          </button>
          <button
            className="button button-danger-ghost"
            onClick={() => setConfirmingDelete(true)}
            disabled={runActive}
            aria-label="Delete game"
          >
            <Trash2 size={16} />
          </button>
        </div>
      </header>

      <div className="detail-grid">
        <section className="card">
          <h2 className="card-title">Game idea</h2>
          <p className="idea-text">{project.description}</p>
          {(project.autopilot || project.autopilot_note) && (
            <div className={`autopilot-banner ${project.autopilot ? "on" : ""}`}>
              {project.autopilot ? <LoaderCircle size={16} className="spin" /> : <Sparkles size={16} />}
              <div>
                <strong>{project.autopilot ? "Autopilot is building your game" : "Autopilot"}</strong>
                {project.autopilot_note && <p className="muted small">{project.autopilot_note}</p>}
              </div>
              {project.autopilot ? (
                <button
                  className="button button-ghost"
                  onClick={async () => {
                    await api.stopAutopilot(project.id);
                    setState({ kind: "ready", project: await api.getProject(project.id) });
                  }}
                >
                  Stop
                </button>
              ) : null}
            </div>
          )}
          {!project.autopilot && !build && (
            <button
              className="button button-secondary autopilot-start"
              disabled={runActive}
              onClick={async () => {
                try {
                  await api.startAutopilot(project.id);
                  const [p, r] = await Promise.all([api.getProject(project.id), api.getLatestRun(project.id)]);
                  setState({ kind: "ready", project: p });
                  setRun(r);
                } catch (err) {
                  toast(err instanceof Error ? err.message : "Couldn't start the autopilot", "error");
                }
              }}
            >
              <Sparkles size={16} /> Finish automatically
            </button>
          )}
          <div className="generate-box">{nextStep()}</div>
        </section>

        <section className="card">
          <h2 className="card-title">Agent pipeline</h2>
          <PipelineTimeline status={project.status} art={{ done: art !== null, running: runActive && run?.kind === "art" }} />
        </section>
      </div>

      {gdd && (
        <ChangePanel
          changes={changes}
          onPlan={async (text) => {
            try {
              await api.planChange(project.id, text);
              setChanges(await api.listChanges(project.id));
              setRun(await api.getLatestRun(project.id));
            } catch (err) {
              toast(err instanceof Error ? err.message : "Couldn't plan the change", "error");
            }
          }}
          onApply={async (change) => {
            try {
              await api.applyChange(project.id, change.id);
              setChanges(await api.listChanges(project.id));
              setRun(await api.getLatestRun(project.id));
            } catch (err) {
              toast(err instanceof Error ? err.message : "Couldn't apply the change", "error");
            }
          }}
          onDiscard={async (change) => {
            await api.discardChange(project.id, change.id);
            setChanges(await api.listChanges(project.id));
          }}
          onUndo={async (change) => {
            try {
              const undone = await api.undoChange(project.id, change.id);
              if (undone.revert_of) {
                // An older change: the router plans its reversal against the current game, then it's applied.
                setChanges(await api.listChanges(project.id));
                setRun(await api.getLatestRun(project.id));
                toast("Undoing an earlier change: the agents are reversing it and keeping later changes");
                return;
              }
              const [p, g, w, c, a, list] = await Promise.all([
                api.getProject(project.id),
                api.getDesignDocument(project.id),
                api.getWorld(project.id),
                api.getCode(project.id),
                api.getArt(project.id),
                api.listChanges(project.id),
              ]);
              setState({ kind: "ready", project: p });
              setGdd(g);
              setWorld(w);
              setCode(c);
              setArt(a);
              setChanges(list);
              toast("Change undone");
            } catch (err) {
              toast(err instanceof Error ? err.message : "Couldn't undo the change", "error");
            }
          }}
        />
      )}

      {run && <AgentBoard run={run} />}

      {availableDocs.length > 1 && (
        <div className="doc-switch segmented" role="tablist" aria-label="Document">
          {availableDocs.map((d) => (
            <button
              key={d.key}
              role="tab"
              aria-selected={activeDoc === d.key}
              className={`segment ${activeDoc === d.key ? "selected" : ""}`}
              onClick={() => setDocTab(d.key)}
            >
              {d.icon} {d.label}
            </button>
          ))}
        </div>
      )}
      {activeDoc === "build" && build && <ReleaseView doc={build} projectId={project.id} />}
      {activeDoc === "test" && test && <TestView doc={test} />}
      {activeDoc === "code" && code && <CodeView doc={code} projectId={project.id} />}
      {activeDoc === "art" && art && (
        <ArtView
          doc={art}
          onRepaint={async (asset, note) => {
            try {
              await api.repaintAsset(project.id, asset.id, note);
              setChanges(await api.listChanges(project.id));
              setRun(await api.getLatestRun(project.id));
              toast(`Repainting ${asset.name}; it shows up here when the game check passes`);
            } catch (err) {
              toast(err instanceof Error ? err.message : "Couldn't repaint", "error");
            }
          }}
        />
      )}
      {activeDoc === "world" && world && <WorldView doc={world} gddVersion={gdd?.version ?? null} />}
      {activeDoc === "gdd" && gdd && <GddView doc={gdd} />}

      {editing && (
        <Modal title="Edit game" onClose={() => setEditing(false)} width={680}>
          <ProjectForm
            initial={{
              name: project.name,
              description: project.description,
              genre: project.genre,
              game_engine: project.game_engine,
              platform: project.platform,
            }}
            submitLabel="Save changes"
            onCancel={() => setEditing(false)}
            onSubmit={async (values) => {
              const updated = await api.updateProject(project.id, values);
              setState({ kind: "ready", project: updated });
              setEditing(false);
              toast("Changes saved");
            }}
          />
        </Modal>
      )}

      {confirmingDelete && (
        <Modal title="Delete this game?" onClose={() => !deleting && setConfirmingDelete(false)} width={440}>
          <p className="muted">
            <strong className="text">{project.name}</strong> and everything generated for it will be permanently deleted.
          </p>
          <div className="form-actions">
            <button className="button button-ghost" onClick={() => setConfirmingDelete(false)} disabled={deleting}>
              Cancel
            </button>
            <button className="button button-danger" onClick={handleDelete} disabled={deleting}>
              {deleting && <LoaderCircle size={16} className="spin" />}
              Delete game
            </button>
          </div>
        </Modal>
      )}
    </div>
  );
}
