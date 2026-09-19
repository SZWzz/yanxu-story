export type FetchLike = (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>;

export type ApiClientOptions = {
  fetchImpl?: FetchLike;
  baseUrl?: string;
};

export type ApiRequestOptions = RequestInit;

const FALLBACK_BASE_URL = "http://storyide.local";
const MAX_ERROR_DETAIL_LENGTH = 4_000;

function defaultBaseUrl() {
  if (typeof window !== "undefined" && window.location?.origin) return window.location.origin;
  return FALLBACK_BASE_URL;
}

function defaultFetch(): FetchLike {
  if (typeof globalThis.fetch === "function") return globalThis.fetch.bind(globalThis);
  throw new Error("StoryIDE API client requires fetch");
}

function boundedText(value: string) {
  return value.length > MAX_ERROR_DETAIL_LENGTH ? `${value.slice(0, MAX_ERROR_DETAIL_LENGTH)}…` : value;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value && typeof value === "object" && !Array.isArray(value));
}

function parseBody(raw: string, contentType: string | null): unknown {
  if (!raw) return undefined;
  if (contentType?.toLowerCase().includes("json")) {
    try {
      return JSON.parse(raw) as unknown;
    } catch (_) {
      return boundedText(raw);
    }
  }
  try {
    return JSON.parse(raw) as unknown;
  } catch (_) {
    return boundedText(raw);
  }
}

function isAbortError(error: unknown) {
  return isRecord(error) && error.name === "AbortError";
}

function requestUrl(path: string | URL, baseUrl: string, projectId: string | null) {
  const url = new URL(String(path), baseUrl);
  if (projectId) url.searchParams.set("project_id", projectId);
  return url.toString();
}

export class RequestCanceledError extends Error {
  constructor(message = "StoryIDE request canceled") {
    super(message);
    this.name = "RequestCanceledError";
  }
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string | null;
  readonly details: unknown;

  constructor(status: number, message: string, code: string | null, details: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export class ApiClient {
  readonly projectId: string | null;
  private readonly fetchImpl: FetchLike;
  private readonly baseUrl: string;

  constructor(options: ApiClientOptions = {}, projectId: string | null = null) {
    this.fetchImpl = options.fetchImpl || defaultFetch();
    this.baseUrl = options.baseUrl || defaultBaseUrl();
    this.projectId = projectId;
  }

  forProject(projectId: string) {
    const normalized = String(projectId || "").trim();
    if (!normalized) throw new Error("project_id is required for a project-scoped API client");
    return new ApiClient({ fetchImpl: this.fetchImpl, baseUrl: this.baseUrl }, normalized);
  }

  async request<T = unknown>(path: string | URL, options: ApiRequestOptions = {}): Promise<T> {
    const headers = new Headers(options.headers);
    if (!headers.has("accept")) headers.set("accept", "application/json");

    let response: Response;
    try {
      response = await this.fetchImpl(requestUrl(path, this.baseUrl, this.projectId), {
        ...options,
        headers,
        credentials: options.credentials || "same-origin",
      });
    } catch (error) {
      if (isAbortError(error)) throw new RequestCanceledError();
      throw error;
    }

    const raw = response.status === 204 ? "" : await response.text();
    const body = parseBody(raw, response.headers.get("content-type"));
    if (!response.ok) {
      const record = isRecord(body) ? body : {};
      const code = typeof record.code === "string" ? record.code : null;
      const message = typeof record.message === "string"
        ? record.message
        : `StoryIDE API request failed (${response.status})`;
      throw new ApiError(response.status, message, code, body);
    }
    return body as T;
  }

  json<T = unknown>(path: string | URL, options: ApiRequestOptions = {}) {
    return this.request<T>(path, options);
  }

  async text(path: string | URL, options: ApiRequestOptions = {}) {
    const headers = new Headers(options.headers);
    headers.set("accept", "text/plain");
    const response = await this.fetchImpl(requestUrl(path, this.baseUrl, this.projectId), {
      ...options,
      headers,
      credentials: options.credentials || "same-origin",
    });
    const body = await response.text();
    if (!response.ok) {
      throw new ApiError(response.status, boundedText(body) || `StoryIDE API request failed (${response.status})`, null, boundedText(body));
    }
    return body;
  }
}

export function createApiClient(options: ApiClientOptions = {}) {
  return new ApiClient(options);
}
