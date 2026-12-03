import { Gamepad2, Plus, RefreshCw, Search, Sparkles } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router";
import { api } from "../api/client";
import type { Project } from "../api/types";
import { PipelineBar } from "../components/Pipeline";
import { StatusBadge } from "../components/StatusBadge";
import { engineLabel, platformInfo } from "../lib/catalog";
import { capitalize, timeAgo } from "../lib/format";

function ProjectCard({ project }: { project: Project }) {
  const platform = platformInfo(project.platform);
  const PlatformIcon = platform.icon;
  return (
    <Link to={`/projects/${project.id}`} className="card project-card">
      <div className="project-card-top">
        <span className="engine-tag">{engineLabel(project.game_engine)}</span>
        <StatusBadge status={project.status} />
      </div>
      <h3 className="project-card-title">{project.name}</h3>
      <p className="project-card-desc">{project.description}</p>
      <PipelineBar status={project.status} />
      <div className="project-card-meta">
        <span>{capitalize(project.genre)}</span>
        <span className="meta-sep">·</span>
        <span className="meta-icon">
          <PlatformIcon size={13} /> {platform.label}
        </span>
        <span className="meta-spacer" />
        <span title={project.updated_at}>{timeAgo(project.updated_at)}</span>
      </div>
    </Link>
  );
}

function SkeletonGrid() {
  return (
    <div className="project-grid">
      {Array.from({ length: 6 }, (_, i) => (
        <div key={i} className="card project-card skeleton">
          <div className="sk sk-line short" />
          <div className="sk sk-line title" />
          <div className="sk sk-line" />
          <div className="sk sk-line" />
          <div className="sk sk-bar" />
        </div>
      ))}
    </div>
  );
}

function EmptyState() {
  return (
    <div className="empty-hero">
      <div className="empty-icon">
        <Gamepad2 size={28} />
      </div>
      <h2>Your studio is empty</h2>
      <p>
        Describe a game in plain words. Kreator's agents will plan it, design the world and characters, write the code,
        test it and package a playable build.
      </p>
      <Link to="/new" className="button button-primary button-lg">
        <Sparkles size={18} /> Create your first game
      </Link>
    </div>
  );
}

export function ProjectsPage() {
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");

  const load = useCallback(() => {
    setError(null);
    setProjects(null);
    api
      .listProjects()
      .then((list) => setProjects(list.items))
      .catch((err: Error) => setError(err.message));
  }, []);

  useEffect(load, [load]);

  const filtered = useMemo(() => {
    if (!projects) return [];
    const q = query.trim().toLowerCase();
    if (!q) return projects;
    return projects.filter((p) =>
      [p.name, p.description, p.genre, p.game_engine, p.platform].some((field) => field.toLowerCase().includes(q)),
    );
  }, [projects, query]);

  const hasProjects = projects !== null && projects.length > 0;

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <h1>Studio</h1>
          <p className="page-subtitle">
            {projects === null
              ? "Loading your games…"
              : `${projects.length} ${projects.length === 1 ? "game" : "games"} in your studio`}
          </p>
        </div>
        {hasProjects && (
          <Link to="/new" className="button button-primary">
            <Plus size={16} /> New game
          </Link>
        )}
      </header>

      {error ? (
        <div className="card error-panel">
          <h3>Couldn't load your games</h3>
          <p>{error}</p>
          <button className="button button-secondary" onClick={load}>
            <RefreshCw size={16} /> Try again
          </button>
        </div>
      ) : projects === null ? (
        <SkeletonGrid />
      ) : !hasProjects ? (
        <EmptyState />
      ) : (
        <>
          <div className="toolbar">
            <div className="search">
              <Search size={16} />
              <input
                className="input"
                placeholder="Search by name, genre, engine…"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                aria-label="Search games"
              />
            </div>
          </div>
          {filtered.length === 0 ? (
            <p className="muted no-results">No games match "{query}".</p>
          ) : (
            <div className="project-grid">
              {filtered.map((p) => (
                <ProjectCard key={p.id} project={p} />
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
}
