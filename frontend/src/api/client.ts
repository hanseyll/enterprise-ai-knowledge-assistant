import type {
  ChunkOut,
  DemoToken,
  DocumentList,
  DocumentOut,
  Me,
  Persona,
  QueryResponse,
  RetrievalParams,
  SearchResponse,
  ServiceInfo,
  UsageReport,
  Visibility,
} from "./types";

/** Error with the API's uniform body: {"error": {"code", "message", "request_id"}}. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId: string | null;
  readonly retryAfter: number | null;

  constructor(status: number, code: string, message: string, requestId: string | null, retryAfter: number | null) {
    super(message);
    this.status = status;
    this.code = code;
    this.requestId = requestId;
    this.retryAfter = retryAfter;
  }
}

let token: string | null = null;
let onUnauthorized: (() => void) | null = null;

export function setToken(value: string | null): void {
  token = value;
}

/** Called once per 401 so the session can return to sign-in (expired or revoked token). */
export function setUnauthorizedHandler(handler: (() => void) | null): void {
  onUnauthorized = handler;
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  let payload: BodyInit | undefined;
  if (body instanceof FormData) {
    payload = body; // the browser sets the multipart boundary
  } else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }

  let response: Response;
  try {
    response = await fetch(path, { method, headers, body: payload });
  } catch {
    throw new ApiError(0, "network_error", "Cannot reach the server. Is the API running?", null, null);
  }

  if (response.status === 204) return undefined as T;
  const text = await response.text();
  const data: unknown = text ? safeJson(text) : null;
  if (!response.ok) {
    const err = (data as { error?: { code?: string; message?: string; request_id?: string } } | null)?.error;
    const retry = response.headers.get("Retry-After");
    if (response.status === 401 && token && onUnauthorized) onUnauthorized();
    throw new ApiError(
      response.status,
      err?.code ?? "http_error",
      err?.message ?? `Request failed (${response.status})`,
      err?.request_id ?? response.headers.get("X-Request-ID"),
      retry ? Number(retry) : null,
    );
  }
  return data as T;
}

function safeJson(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

export const api = {
  info: () => request<ServiceInfo>("GET", "/v1/info"),
  me: () => request<Me>("GET", "/v1/me"),
  personas: () => request<Persona[]>("GET", "/v1/demo/personas"),
  demoToken: (persona: string) => request<DemoToken>("POST", "/v1/demo/token", { persona }),

  query: (question: string, params: RetrievalParams) =>
    request<QueryResponse>("POST", "/v1/query", { question, include_retrieved: true, ...params }),
  search: (query: string, params: RetrievalParams) =>
    request<SearchResponse>("POST", "/v1/search", { query, ...params }),

  documents: () => request<DocumentList>("GET", "/v1/documents?limit=200"),
  document: (id: string) => request<DocumentOut>("GET", `/v1/documents/${id}`),
  chunks: (id: string) => request<ChunkOut[]>("GET", `/v1/documents/${id}/chunks?limit=200`),
  deleteDocument: (id: string) => request<void>("DELETE", `/v1/documents/${id}`),
  reprocess: (id: string) => request<DocumentOut>("POST", `/v1/documents/${id}/reprocess`),
  upload: (file: File, options: { title?: string; visibility: Visibility; groups: string[]; tags: string[] }) => {
    const form = new FormData();
    form.append("file", file);
    if (options.title) form.append("title", options.title);
    form.append("visibility", options.visibility);
    if (options.groups.length) form.append("allowed_groups", options.groups.join(","));
    if (options.tags.length) form.append("tags", options.tags.join(","));
    return request<DocumentOut>("POST", "/v1/documents", form);
  },

  usage: (days = 30) => request<UsageReport>("GET", `/v1/usage?days=${days}`),
};

export function describeError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === "rate_limited") {
      return `Too many requests. Try again in ${error.retryAfter ?? 60} seconds.`;
    }
    return error.message;
  }
  return error instanceof Error ? error.message : "Unexpected error";
}
