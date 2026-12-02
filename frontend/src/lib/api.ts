/** Typed API client. Tenant identity always comes from the session, never the URL. */

export type ApiError = {
  code: string;
  message: string;
  details?: Record<string, unknown>;
  request_id?: string | null;
};

let authToken: string | null = null;
let activeTenantId: string | null = null;

export function setAuthSession(token: string | null, tenantId: string | null) {
  authToken = token;
  activeTenantId = tenantId;
}

export function getActiveTenantId() {
  return activeTenantId;
}

export class ApiFailure extends Error {
  status: number;
  error: ApiError;
  constructor(status: number, error: ApiError) {
    super(error.message);
    this.status = status;
    this.error = error;
  }
}

const BASE = import.meta.env.VITE_API_URL ?? "";

/** Public, non-sensitive authentication status shown on the sign-in screen. */
export type PublicAuthStatus = {
  mode: string;
  development_login_enabled: boolean;
  oidc_configured: boolean;
};

export async function fetchPublicAuthStatus(): Promise<PublicAuthStatus | null> {
  try {
    const response = await fetch(`${BASE}/api/v1/health`);
    if (!response.ok) return null;
    const payload = (await response.json()) as { auth?: PublicAuthStatus };
    return payload.auth ?? null;
  } catch {
    return null;
  }
}

async function request<T>(
  path: string,
  options: RequestInit & { tenant?: boolean; raw?: boolean } = {},
): Promise<T> {
  const headers = new Headers(options.headers);
  if (authToken) headers.set("Authorization", `Bearer ${authToken}`);
  if (options.tenant !== false && activeTenantId) headers.set("X-Tenant-Id", activeTenantId);
  if (options.body && !(options.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(`${BASE}/api/v1${path}`, { ...options, headers });
  if (!response.ok) {
    let payload: { error?: ApiError } = {};
    try {
      payload = await response.json();
    } catch {
      /* non-JSON error */
    }
    throw new ApiFailure(
      response.status,
      payload.error ?? { code: "request_failed", message: `Request failed (${response.status}).` },
    );
  }
  if (response.status === 204) return undefined as T;
  if (options.raw) return response as unknown as T;
  return (await response.json()) as T;
}

export const api = {
  get: <T>(path: string, opts?: { tenant?: boolean }) => request<T>(path, { method: "GET", ...opts }),
  post: <T>(path: string, body?: unknown, opts?: { tenant?: boolean }) =>
    request<T>(path, {
      method: "POST",
      body: body === undefined ? undefined : JSON.stringify(body),
      ...opts,
    }),
  patch: <T>(path: string, body?: unknown) =>
    request<T>(path, { method: "PATCH", body: body === undefined ? undefined : JSON.stringify(body) }),
  put: <T>(path: string, body?: unknown) =>
    request<T>(path, { method: "PUT", body: body === undefined ? undefined : JSON.stringify(body) }),
  delete: <T>(path: string) => request<T>(path, { method: "DELETE" }),
  upload: <T>(path: string, form: FormData) =>
    request<T>(path, { method: "POST", body: form, tenant: true }),
  raw: (path: string) => request<Response>(path, { method: "GET", raw: true }),
};

// ---------------------------------------------------------------------------
export type TenantSummary = {
  id: string;
  slug: string;
  name: string;
  industry: string | null;
  status: string;
  department: string | null;
  roles: string[];
};

export type CurrentUser = {
  id: string;
  email: string;
  display_name: string;
  status: string;
  is_platform_admin: boolean;
};

export type MeResponse = {
  user: CurrentUser;
  memberships: TenantSummary[];
  permissions: string[];
  policy_version: string | null;
  auth_mode: string;
  current_tenant: TenantSummary | null;
};

export type DocumentSummary = {
  id: string;
  title: string;
  document_type: string;
  department: string;
  classification: string;
  status: string;
  index_status: string;
  file_name: string;
  mime_type: string;
  size_bytes: number;
  chunk_count: number;
  current_version: number;
  owner_user_id: string | null;
  external_ref: string | null;
  created_at: string;
  updated_at: string;
  can_read: boolean;
};

export type DocumentDetail = DocumentSummary & {
  checksum_sha256: string;
  metadata_json: Record<string, unknown>;
  access_policy: {
    policy_version: string;
    classification: string;
    allowed_roles: string[];
    allowed_groups: string[];
    allowed_departments: string[];
    allowed_user_count: number;
    denied_user_count: number;
    requires_explicit_grant: boolean;
    expires_at: string | null;
  } | null;
  ingestion_job: {
    id: string;
    status: string;
    stage: string;
    error_code: string | null;
    error_message: string | null;
    chunk_count: number;
  } | null;
};

export type Paged<T> = { items: T[]; total: number; limit: number; offset: number };

export type Conversation = {
  id: string;
  title: string;
  status: string;
  message_count: number;
  created_at: string;
  updated_at: string;
  last_message_at: string | null;
};

export type Message = {
  id: string;
  role: "USER" | "ASSISTANT" | "SYSTEM";
  content: string;
  status: string;
  provider: string | null;
  model: string | null;
  prompt_version: string | null;
  latency_ms: number | null;
  error_code: string | null;
  created_at: string;
};

export type Citation = {
  id: string;
  document_id: string;
  chunk_id: string | null;
  title: string;
  file_name: string | null;
  classification: string | null;
  document_version: number;
  similarity: number | null;
  quote: string | null;
  accessible: boolean;
  denied_reason: string | null;
};

export type RetrievalMeta = {
  event_id: string;
  chunk_count: number;
  candidate_count: number;
  context_selected?: number;
  denied_count: number;
  duration_ms: number;
  policy_version: string;
  relevant_count?: number;
  max_similarity?: number;
  relevance_threshold?: number;
  sufficient?: boolean;
  status?: string;
  named_document_requested?: boolean;
  named_document_resolved?: boolean;
  named_document_available?: boolean;
  named_document_authorized?: boolean;
  named_document_ambiguous?: boolean;
  named_document_id?: string | null;
  named_document_title?: string | null;
};

export type StreamMeta = {
  conversation_id: string;
  user_message_id: string;
  assistant_message_id: string;
  provider: string;
  model: string;
  is_llm: boolean;
  prompt_version: string;
  retrieval: RetrievalMeta;
  citations: Array<{
    index: number;
    document_id: string;
    chunk_id: string;
    title: string;
    classification: string;
    similarity: number;
    section: string | null;
  }>;
};

export type StreamDone = {
  assistant_message_id: string;
  latency_ms: number;
  first_token_ms: number | null;
  citations: StreamMeta["citations"];
};

export type AuditEvent = {
  id: string;
  tenant_id: string;
  actor_user_id: string | null;
  request_id: string;
  correlation_id: string;
  action: string;
  resource_type: string | null;
  resource_id: string | null;
  decision: "ALLOW" | "DENY" | "NONE";
  policy_version: string | null;
  reason: string | null;
  origin: string;
  ip_address: string | null;
  actor_display_name: string | null;
  actor_email: string | null;
  actor_status: string | null;
  actor_department: string | null;
  actor_roles: string[];
  actor_groups: string[];
  actor_membership_status: string | null;
  resource_title: string | null;
  resource_classification: string | null;
  resource_version: number | null;
  resource_chunk_ids: string[];
  metadata_json: Record<string, unknown>;
  created_at: string;
};

export type SecuritySummary = {
  window_hours: number;
  total_events: number;
  denials: number;
  cross_tenant_attempts: number;
  auth_failures: number;
  permission_changes: number;
  suspended_user_events: number;
  top_denied_actions: Array<{ action: string; count: number }>;
  retrieval: { requests: number; avg_duration_ms: number; denied_candidates: number };
  metrics: {
    total_requests: number;
    p50_ms: number | null;
    p95_ms: number | null;
    p99_ms: number | null;
    routes: Record<string, { count: number; p95_ms: number | null; errors: number }>;
  };
};

export type IntegrationHealth = {
  auth: { mode: string; dev_auth_enabled: boolean; oidc_issuer_configured: boolean };
  database: {
    status: string;
    server_version?: string;
    pgvector_version?: string | null;
    runtime_role?: string;
    tables_with_rls?: number;
    error?: string;
  };
  embeddings: {
    configured: string;
    active_model: string;
    kind: string;
    dimension: number;
    degraded: boolean;
    fallback_reason: string | null;
  };
  llm: {
    status: string;
    provider?: string;
    model?: string;
    is_llm?: boolean;
    detail?: string | null;
    notice?: string;
  };
  storage: { status: string; backend?: string; root?: string };
  langfuse: { status: string; configured: boolean; host?: string; reason?: string };
  redis: { status: string; detail: string };
  retrieval_cache: { enabled: boolean; ttl_seconds: number; scope: string };
  warnings: string[];
};

export type EvaluationDataset = {
  id: string;
  tenant_id: string | null;
  name: string;
  kind: "SECURITY" | "SILVER" | "GOLDEN";
  version: number;
  description: string | null;
  provenance: Record<string, unknown>;
  created_at: string;
  case_count: number;
};

export type EvaluationRun = {
  id: string;
  dataset_id: string;
  tenant_id: string;
  status: string;
  run_type: string;
  config: Record<string, unknown>;
  metrics: Record<string, unknown>;
  gate_status: string;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
  /** Added by the API: who actually executed the run, and whether it is attributable. */
  executed_by_email?: string | null;
  evidence_kind?: "EXECUTED" | "UNATTRIBUTED";
};

export type PromptVersion = {
  id: string;
  name: string;
  version: string;
  template: string;
  variables: string[];
  model_config_json: Record<string, unknown>;
  is_active: boolean;
  status: "ACTIVE" | "CANDIDATE" | "ARCHIVED";
  author: string | null;
  content_hash: string | null;
  notes: string | null;
  created_at: string;
  activated_at: string | null;
  activated_by: string | null;
};

/** Parse an SSE stream and dispatch typed events. */
export async function streamChat(
  conversationId: string,
  content: string,
  handlers: {
    onMeta: (meta: StreamMeta) => void;
    onToken: (text: string) => void;
    onDone: (done: StreamDone) => void;
    onError: (code: string, message: string) => void;
  },
  signal?: AbortSignal,
): Promise<void> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (authToken) headers.Authorization = `Bearer ${authToken}`;
  if (activeTenantId) headers["X-Tenant-Id"] = activeTenantId;

  const response = await fetch(`${BASE}/api/v1/chat/conversations/${conversationId}/messages`, {
    method: "POST",
    headers,
    body: JSON.stringify({ content }),
    signal,
  });
  if (!response.ok || !response.body) {
    let payload: { error?: ApiError } = {};
    try {
      payload = await response.json();
    } catch {
      /* ignore */
    }
    throw new ApiFailure(
      response.status,
      payload.error ?? { code: "stream_failed", message: `Stream failed (${response.status}).` },
    );
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let boundary = buffer.indexOf("\n\n");
    while (boundary >= 0) {
      const raw = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      boundary = buffer.indexOf("\n\n");
      let event = "";
      const dataLines: string[] = [];
      for (const line of raw.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
      }
      if (!event || dataLines.length === 0) continue;
      const payload = JSON.parse(dataLines.join("\n"));
      if (event === "meta") handlers.onMeta(payload as StreamMeta);
      else if (event === "token") handlers.onToken((payload as { text: string }).text);
      else if (event === "done") handlers.onDone(payload as StreamDone);
      else if (event === "error")
        handlers.onError(
          (payload as { code: string }).code,
          (payload as { message: string }).message,
        );
    }
  }
}

export async function downloadDocument(documentId: string): Promise<Blob> {
  const response = await api.raw(`/documents/${documentId}/content`);
  return response.blob();
}
