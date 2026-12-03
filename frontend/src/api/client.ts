import type {
  ArtDocument,
  ChangeRequest,
  BuildDocument,
  CodeDocument,
  TestDocument,
  DesignDocument,
  GenerationRun,
  Health,
  Project,
  ProjectCreate,
  ProjectList,
  ProjectUpdate,
  WorldDocument,
  AutopilotState,
} from "./types";

const BASE_URL = "/api/v1";

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

interface ValidationIssue {
  loc: (string | number)[];
  msg: string;
}

function describeError(detail: unknown, fallback: string): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return (detail as ValidationIssue[])
      .map((issue) => `${issue.loc.at(-1)}: ${issue.msg}`)
      .join("; ");
  }
  return fallback;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${BASE_URL}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...init?.headers },
    });
  } catch {
    throw new ApiError(0, "Can't reach the Kreator backend. Is it running?");
  }

  if (!response.ok) {
    let message = response.statusText || "Request failed";
    try {
      const body = await response.json();
      message = describeError(body.detail, message);
    } catch {
      // Body wasn't JSON; keep the status text.
    }
    throw new ApiError(response.status, message);
  }

  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

/** Resolve to null instead of throwing when the resource doesn't exist yet. */
async function orNull<T>(promise: Promise<T>): Promise<T | null> {
  try {
    return await promise;
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null;
    throw err;
  }
}

export const api = {
  health: () => request<Health>("/health"),
  listProjects: () => request<ProjectList>("/projects?limit=100"),
  getProject: (id: string) => request<Project>(`/projects/${id}`),
  createProject: (data: ProjectCreate) =>
    request<Project>("/projects", { method: "POST", body: JSON.stringify(data) }),
  updateProject: (id: string, data: ProjectUpdate) =>
    request<Project>(`/projects/${id}`, { method: "PATCH", body: JSON.stringify(data) }),
  deleteProject: (id: string) => request<void>(`/projects/${id}`, { method: "DELETE" }),
  startGeneration: (id: string) => request<GenerationRun>(`/projects/${id}/generate`, { method: "POST" }),
  getLatestRun: (id: string) => orNull(request<GenerationRun>(`/projects/${id}/runs/latest`)),
  getDesignDocument: (id: string) => orNull(request<DesignDocument>(`/projects/${id}/gdd`)),
  startDesign: (id: string) => request<GenerationRun>(`/projects/${id}/design`, { method: "POST" }),
  getWorld: (id: string) => orNull(request<WorldDocument>(`/projects/${id}/world`)),
  startCode: (id: string) => request<GenerationRun>(`/projects/${id}/code`, { method: "POST" }),
  getCode: (id: string) => orNull(request<CodeDocument>(`/projects/${id}/code`)),
  launchCode: (id: string, mode: "play" | "editor") =>
    request<{ launched: boolean; path: string }>(`/projects/${id}/code/launch`, {
      method: "POST",
      body: JSON.stringify({ mode }),
    }),
  codeDownloadUrl: (id: string) => `${BASE_URL}/projects/${id}/code/download`,
  startArt: (id: string) => request<GenerationRun>(`/projects/${id}/art`, { method: "POST" }),
  getArt: (id: string) => orNull(request<ArtDocument>(`/projects/${id}/art`)),
  startTest: (id: string) => request<GenerationRun>(`/projects/${id}/test`, { method: "POST" }),
  getTest: (id: string) => orNull(request<TestDocument>(`/projects/${id}/test`)),
  startBuild: (id: string) => request<GenerationRun>(`/projects/${id}/build`, { method: "POST" }),
  getBuild: (id: string) => orNull(request<BuildDocument>(`/projects/${id}/build`)),
  listChanges: (id: string) => request<ChangeRequest[]>(`/projects/${id}/changes`),
  planChange: (id: string, text: string) =>
    request<ChangeRequest>(`/projects/${id}/changes`, { method: "POST", body: JSON.stringify({ request: text }) }),
  applyChange: (id: string, changeId: string) =>
    request<ChangeRequest>(`/projects/${id}/changes/${changeId}/apply`, { method: "POST" }),
  discardChange: (id: string, changeId: string) =>
    request<ChangeRequest>(`/projects/${id}/changes/${changeId}/discard`, { method: "POST" }),
  startAutopilot: (id: string) => request<AutopilotState>(`/projects/${id}/autopilot`, { method: "POST" }),
  stopAutopilot: (id: string) => request<AutopilotState>(`/projects/${id}/autopilot/stop`, { method: "POST" }),
  getAutopilot: (id: string) => request<AutopilotState>(`/projects/${id}/autopilot`),
  repaintAsset: (id: string, assetId: string, note: string) =>
    request<ChangeRequest>(`/projects/${id}/art/${assetId}/repaint`, { method: "POST", body: JSON.stringify({ note }) }),
  undoChange: (id: string, changeId: string) =>
    request<ChangeRequest>(`/projects/${id}/changes/${changeId}/undo`, { method: "POST" }),
  buildDownloadUrl: (id: string) => `${BASE_URL}/projects/${id}/build/download`,
  trailerUrl: (id: string) => `${BASE_URL}/projects/${id}/build/trailer`,
};
