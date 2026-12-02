import { api } from "./api";

/**
 * Client for the developer-only testing API (`/api/v1/dev`).
 *
 * Every call uses a real bearer token and returns 403/404 unless the backend has
 * DEV_TESTING_ENABLED and the signed-in email is on DEV_TESTING_IDENTITIES.
 */

export type DevSession = {
  enabled: boolean;
  environment: string;
  auth_mode: string;
  tester: { id: string; email: string; display_name: string };
  identity_allowlist: string[];
  tenant_count: number;
  warnings: string[];
};

export type DevTenantRow = {
  id: string;
  slug: string;
  name: string;
  industry: string | null;
  region: string | null;
  status: string;
  active_members: number;
  memberships: number;
  suspended_users: number;
  documents: number;
  indexed_documents: number;
  chunks: number;
  roles: number;
  groups: number;
  conversations: number;
  live_audit_events: number;
  seeded_audit_events: number;
  evaluation_runs: number;
  retrieval_events: number;
  departments: string[];
  classifications: Record<string, number>;
};

export type DevUser = {
  id: string;
  email: string;
  display_name: string;
  account_status: string;
  membership_status: string;
  is_platform_admin: boolean;
  department: string | null;
  title: string | null;
  permission_version: number;
  roles: string[];
  groups: string[];
};

export type DevDocument = {
  id: string;
  title: string;
  department: string;
  classification: string;
  status: string;
  index_status: string;
  chunk_count: number;
  owner_user_id: string | null;
  external_ref: string | null;
  policy_version: string | null;
  requires_explicit_grant: boolean;
  allowed_roles: string[];
  allowed_groups: string[];
  allowed_departments: string[];
  denied_roles: string[];
  allowed_user_count: number;
  denied_user_count: number;
};

export type DevTenantDetail = {
  tenant: {
    id: string;
    slug: string;
    name: string;
    industry: string | null;
    region: string | null;
    status: string;
  };
  users: DevUser[];
  documents: DevDocument[];
  roles: Array<{
    id: string;
    name: string;
    description: string | null;
    is_system: boolean;
    permissions: string[];
  }>;
  groups: Array<{
    id: string;
    name: string;
    description: string | null;
    member_count: number;
  }>;
  generated_at: string;
};

export type DevPermissionTrail = {
  user: { id: string; email: string; display_name: string; status: string };
  document: {
    id: string;
    title: string;
    classification: string;
    department: string;
    status: string;
  };
  policy: {
    present: boolean;
    policy_version: string | null;
    requires_explicit_grant: boolean;
    allowed_roles: string[];
    allowed_groups: string[];
    allowed_departments: string[];
    allowed_user_count: number;
    denied_roles: string[];
    denied_user_count: number;
  };
  subject: {
    roles: string[];
    groups: string[];
    department: string | null;
    permissions: string[];
    policy_version: string | null;
    load_error: string | null;
  };
  steps: Array<{ step: string; detail: string; passed: boolean }>;
  allowed: boolean;
  reason: string;
  policy_version: string | null;
  evaluated_at: string;
};

export type DevEvidence = {
  counts: Record<string, number>;
  runs: Array<{
    id: string;
    run_type: string;
    gate_status: string;
    created_at: string | null;
    finished_at: string | null;
    executed_by_email: string | null;
    evidence_kind: string;
    result_count: number;
  }>;
  reset_batches: Array<{
    batch_id: string;
    created_at: string | null;
    actor_email: string | null;
    scope: unknown;
    summary: Record<string, number>;
    restored_at: string | null;
  }>;
  generated_at: string;
};

export type ManualTestExecution = {
  id: string;
  case_id: string;
  category: string;
  severity: "CRITICAL" | "HIGH" | "MEDIUM" | "LOW";
  status: "PASS" | "FAIL" | "BLOCKED" | "NEEDS_INVESTIGATION";
  tenant_id: string | null;
  executed_by_email: string;
  environment: string;
  evidence_ref: string | null;
  notes: string | null;
  executed_at: string;
};

export type ManualTestSummary = {
  counts: {
    manual_security_experiments: number;
    test_cases_executed: number;
    passed_cases: number;
    failed_cases: number;
    blocked_cases: number;
    needs_investigation_cases: number;
    critical_violations: number;
    manual_evaluation_runs: number;
  };
  cases: Array<{
    case_id: string;
    category: string;
    latest: ManualTestExecution;
    previous: ManualTestExecution | null;
    execution_count: number;
  }>;
  recent: ManualTestExecution[];
  last_executed_at: string | null;
  generated_at: string;
};

export const devApi = {
  session: () => api.get<DevSession>("/dev/session", { tenant: false }),
  inventory: () =>
    api.get<{ items: DevTenantRow[]; total: number; organization_count: number; generated_at: string }>(
      "/dev/inventory",
      { tenant: false },
    ),
  tenant: (id: string) => api.get<DevTenantDetail>(`/dev/tenants/${id}`, { tenant: false }),
  impersonate: (userId: string) =>
    api.post<{
      access_token: string;
      expires_in: number;
      user: { id: string; email: string; display_name: string; status: string };
      memberships: Array<{ id: string; name: string; slug: string }>;
    }>("/dev/impersonate", { user_id: userId, reason: "developer testing lab" }, { tenant: false }),
  permissionCheck: (userId: string, documentId: string) =>
    api.post<DevPermissionTrail>(
      "/dev/permission-check",
      { user_id: userId, document_id: documentId },
      { tenant: false },
    ),
  evidence: () => api.get<DevEvidence>("/dev/evidence", { tenant: false }),
  manualSummary: () =>
    api.get<ManualTestSummary>("/dev/manual-tests/summary", { tenant: false }),
  recordManualTest: (payload: {
    case_id: string;
    category: string;
    severity: ManualTestExecution["severity"];
    status: ManualTestExecution["status"];
    evidence_ref?: string;
    notes?: string;
    confirm: true;
  }) =>
    api.post<{ execution: ManualTestExecution }>("/dev/manual-tests/executions", payload, {
      tenant: false,
    }),
  reset: (includeApplicationAudit = false) =>
    api.post<{ batch_id: string; deleted: Record<string, number> }>(
      "/dev/reset",
      { confirm: true, include_application_audit: includeApplicationAudit },
      { tenant: false },
    ),
  batches: () =>
    api.get<{ items: DevEvidence["reset_batches"] }>("/dev/reset/batches", { tenant: false }),
  restore: (batchId: string) =>
    api.post<{ batch_id: string; restored: Record<string, number> }>(
      `/dev/reset/${batchId}/restore`,
      { confirm: true },
      { tenant: false },
    ),
};
