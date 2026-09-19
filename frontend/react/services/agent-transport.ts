import type { ApiClient } from "./api-client";
import type {
  AgentEventPage,
  AgentSession,
  AgentSessionSnapshot,
  ProjectId,
} from "./service-types";

export type AgentTransport = ReturnType<typeof createAgentTransport>;

function sessionPath(sessionId: string, suffix = "") {
  return `/api/agent/sessions/${encodeURIComponent(sessionId)}${suffix}`;
}

export function createAgentTransport(api: ApiClient) {
  const scoped = (projectId: ProjectId) => api.forProject(projectId);

  return {
    listSessions(projectId: ProjectId, signal?: AbortSignal) {
      return scoped(projectId).json<{ sessions: AgentSession[] }>("/api/agent/sessions", { signal });
    },

    createSession(projectId: ProjectId, input: Record<string, unknown> = {}, signal?: AbortSignal) {
      return scoped(projectId).json<AgentSession>("/api/agent/sessions", {
        method: "POST",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify(input),
      });
    },

    getSession(projectId: ProjectId, sessionId: string, signal?: AbortSignal) {
      return scoped(projectId).json<AgentSessionSnapshot>(sessionPath(sessionId), { signal });
    },

    setAuthorization(projectId: ProjectId, sessionId: string, authorizationMode: string, signal?: AbortSignal) {
      return scoped(projectId).json<AgentSession>(sessionPath(sessionId, "/authorization"), {
        method: "PATCH",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ authorization_mode: authorizationMode }),
      });
    },

    sendMessage(projectId: ProjectId, sessionId: string, input: Record<string, unknown>, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>(sessionPath(sessionId, "/messages"), {
        method: "POST",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify(input),
      });
    },

    events(projectId: ProjectId, sessionId: string, after = 0, signal?: AbortSignal) {
      return scoped(projectId).json<AgentEventPage>(`${sessionPath(sessionId, "/events")}?after=${Math.max(0, after)}`, { signal });
    },

    streamUrl(projectId: ProjectId, sessionId: string, after = 0) {
      const base = new URL(sessionPath(sessionId, "/events/stream"), window.location.origin);
      base.searchParams.set("project_id", projectId);
      base.searchParams.set("after", String(Math.max(0, after)));
      return base.toString();
    },

    resolveInteraction(projectId: ProjectId, sessionId: string, turnId: string, input: Record<string, unknown>, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>(`${sessionPath(sessionId, `/turns/${encodeURIComponent(turnId)}/interaction`)}`, {
        method: "POST",
        signal,
        headers: { "content-type": "application/json" },
        body: JSON.stringify(input),
      });
    },

    cancelTurn(projectId: ProjectId, sessionId: string, turnId: string, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>(`${sessionPath(sessionId, `/turns/${encodeURIComponent(turnId)}/cancel`)}`, {
        method: "POST",
        signal,
      });
    },

    retryTurn(projectId: ProjectId, sessionId: string, turnId: string, signal?: AbortSignal) {
      return scoped(projectId).json<Record<string, unknown>>(`${sessionPath(sessionId, `/turns/${encodeURIComponent(turnId)}/retry`)}`, {
        method: "POST",
        signal,
      });
    },
  };
}
