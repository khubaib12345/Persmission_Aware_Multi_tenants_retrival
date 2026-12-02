import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Lock, Play, ShieldAlert, ShieldCheck, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { ApiFailure, api, type DocumentSummary, type Paged } from "../lib/api";
import { useAuth } from "../lib/auth";
import {
  Badge,
  EmptyState,
  ErrorBanner,
  Field,
  Loading,
  PageHeader,
  Panel,
  formatDate,
} from "../components/ui";

type UserSummary = { id: string; email: string; display_name: string; status: string };

type Policy = {
  document_id: string;
  version: number;
  policy_version: string;
  classification: string;
  allowed_roles: string[];
  allowed_groups: string[];
  allowed_departments: string[];
  allowed_user_ids: string[];
  denied_user_ids: string[];
  denied_roles: string[];
  requires_explicit_grant: boolean;
  expires_at: string | null;
  updated_at: string;
};

type CheckResult = {
  allowed: boolean;
  reason: string;
  policy_version: string;
  effective_roles: string[];
  effective_groups: string[];
  department: string | null;
  user_id: string;
  document_id: string;
};

const ROLES = ["EMPLOYEE", "MANAGER", "HR", "FINANCE", "ENGINEERING", "OPERATIONS", "COMPLIANCE", "LEGAL", "EXECUTIVE", "TENANT_ADMIN"];

export function PermissionsPage() {
  const { can } = useAuth();
  const queryClient = useQueryClient();
  const [documentId, setDocumentId] = useState("");
  const [userId, setUserId] = useState("");
  const [result, setResult] = useState<CheckResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [roles, setRoles] = useState<string[]>([]);
  const [groups, setGroups] = useState("");
  const [departments, setDepartments] = useState("");
  const [explicit, setExplicit] = useState(false);
  const [expires, setExpires] = useState("");
  const [loadedPolicy, setLoadedPolicy] = useState<string | null>(null);

  const documents = useQuery({
    queryKey: ["permissions-documents"],
    queryFn: () => api.get<Paged<DocumentSummary>>("/documents?limit=100&include_all=true&sort=title&order=asc"),
    enabled: can("documents.manage_access"),
  });
  const users = useQuery({
    queryKey: ["permissions-users"],
    queryFn: () => api.get<Paged<UserSummary>>("/users?limit=100"),
    enabled: can("documents.manage_access"),
  });
  const policy = useQuery({
    queryKey: ["policy", documentId],
    queryFn: () => api.get<Policy>(`/documents/${documentId}/access-policy`),
    enabled: Boolean(documentId),
  });
  const history = useQuery({
    queryKey: ["policy-history", documentId],
    queryFn: () =>
      api.get<{ items: Array<{ id: string; change_type: string; actor_user_id: string | null; created_at: string; after_state: Record<string, unknown> }> }>(
        `/documents/${documentId}/access-history`,
      ),
    enabled: Boolean(documentId),
  });

  useEffect(() => {
    if (policy.data && loadedPolicy !== policy.data.policy_version) {
      setLoadedPolicy(policy.data.policy_version);
      setRoles(policy.data.allowed_roles);
      setGroups(policy.data.allowed_groups.join(", "));
      setDepartments(policy.data.allowed_departments.join(", "));
      setExplicit(policy.data.requires_explicit_grant);
      setExpires(policy.data.expires_at ? policy.data.expires_at.slice(0, 10) : "");
    }
  }, [loadedPolicy, policy.data]);

  const check = useMutation({
    mutationFn: () =>
      api.post<CheckResult>("/authorization/check", { user_id: userId, document_id: documentId }),
    onSuccess: (data) => setResult(data),
    onError: (err) => setError(err instanceof ApiFailure ? err.error.message : "Simulation failed."),
  });

  const save = useMutation({
    mutationFn: () =>
      api.put<Policy>(`/documents/${documentId}/access-policy`, {
        classification: policy.data?.classification,
        allowed_roles: roles,
        allowed_groups: splitList(groups),
        allowed_departments: splitList(departments),
        requires_explicit_grant: explicit,
        expires_at: expires ? `${expires}T00:00:00Z` : null,
      }),
    onSuccess: () => {
      setLoadedPolicy(null);
      void queryClient.invalidateQueries({ queryKey: ["policy", documentId] });
      void queryClient.invalidateQueries({ queryKey: ["policy-history", documentId] });
      setResult(null);
    },
    onError: (err) => setError(err instanceof ApiFailure ? err.error.message : "Policy update failed."),
  });

  if (!can("documents.manage_access")) {
    return (
      <div className="space-y-5">
        <PageHeader eyebrow="Access control" title="Permission management" />
        <Panel>
          <EmptyState
            icon={Lock}
            title="Restricted workspace"
            description="Managing document access requires documents.manage_access. Ask a tenant administrator for access."
          />
        </Panel>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Access control"
        title="Permission management"
        description="Inspect and change document ACLs, and test a specific person's effective access. Every simulation runs the real backend policy engine."
      />
      {error && <ErrorBanner message={error} />}

      <div className="grid gap-4 xl:grid-cols-[1.15fr_0.85fr]">
        <div className="space-y-4">
          <Panel className="p-4">
            <p className="mb-3 text-sm font-semibold">Select a document</p>
            <select
              className="field"
              value={documentId}
              onChange={(event) => {
                setDocumentId(event.target.value);
                setResult(null);
                setLoadedPolicy(null);
              }}
              aria-label="Document"
            >
              <option value="">Choose a document…</option>
              {(documents.data?.items ?? []).map((document) => (
                <option key={document.id} value={document.id}>
                  {document.title} · {document.classification}
                </option>
              ))}
            </select>

            {policy.isLoading && <Loading label="Loading policy" />}
            {policy.data && (
              <div className="mt-4 space-y-3">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone="accent">{policy.data.policy_version}</Badge>
                  <Badge tone="neutral">{policy.data.classification}</Badge>
                  <span className="text-[11px] text-ink-faint">
                    Updated {formatDate(policy.data.updated_at)}
                  </span>
                </div>

                <div>
                  <p className="label mb-1.5">Allowed roles</p>
                  <div className="flex flex-wrap gap-1.5">
                    {ROLES.map((role) => {
                      const active = roles.includes(role);
                      return (
                        <button
                          key={role}
                          aria-pressed={active}
                          onClick={() =>
                            setRoles((previous) =>
                              previous.includes(role) ? previous.filter((item) => item !== role) : [...previous, role],
                            )
                          }
                          className={`rounded-full border px-2.5 py-1 text-[10.5px] font-medium ${
                            active ? "border-accent/40 bg-accent/10 text-accent" : "border-hairline text-ink-faint"
                          }`}
                        >
                          {role}
                        </button>
                      );
                    })}
                  </div>
                </div>
                <div className="grid gap-3 sm:grid-cols-2">
                  <Field label="Allowed groups (comma separated)" hint="Group names defined in this tenant">
                    <input className="field" value={groups} onChange={(event) => setGroups(event.target.value)} />
                  </Field>
                  <Field label="Allowed departments" hint="Optional department-level grant">
                    <input className="field" value={departments} onChange={(event) => setDepartments(event.target.value)} />
                  </Field>
                </div>
                <div className="grid gap-3 sm:grid-cols-2">
                  <Field label="Expires at" hint="Leave blank for no expiry">
                    <input type="date" className="field" value={expires} onChange={(event) => setExpires(event.target.value)} />
                  </Field>
                  <label className="mt-6 flex items-start gap-2 text-[12px] text-ink-muted">
                    <input
                      type="checkbox"
                      checked={explicit}
                      onChange={(event) => setExplicit(event.target.checked)}
                      className="mt-0.5 accent-[#46d9c7]"
                    />
                    Require explicit named-user or group grant
                  </label>
                </div>
                <div className="flex justify-end">
                  <button className="btn btn-primary" onClick={() => save.mutate()} disabled={save.isPending}>
                    Save policy
                  </button>
                </div>
              </div>
            )}
            {!documentId && (
              <p className="mt-3 text-[11.5px] text-ink-faint">
                Administrators may select any document in the tenant; other roles only see documents
                they can read.
              </p>
            )}
          </Panel>

          <Panel className="p-4">
            <p className="mb-1 text-sm font-semibold">Permission simulator</p>
            <p className="mb-3 text-[11.5px] text-ink-faint">
              Runs the same policy evaluation used by retrieval, including classification permissions
              and deny precedence.
            </p>
            <div className="flex flex-wrap items-end gap-2">
              <div className="min-w-[220px] flex-1">
                <label className="label mb-1.5 block" htmlFor="sim-user">User</label>
                <select id="sim-user" className="field" value={userId} onChange={(event) => setUserId(event.target.value)}>
                  <option value="">Choose a person…</option>
                  {(users.data?.items ?? []).map((user) => (
                    <option key={user.id} value={user.id}>
                      {user.display_name} · {user.status}
                    </option>
                  ))}
                </select>
              </div>
              <button
                className="btn btn-primary"
                disabled={!documentId || !userId || check.isPending}
                onClick={() => check.mutate()}
              >
                <Play size={13} /> Run check
              </button>
            </div>

            {result && (
              <div
                className={`mt-4 rounded-control border p-3 ${
                  result.allowed ? "border-success/30 bg-success/[0.05]" : "border-danger/30 bg-danger/[0.05]"
                }`}
              >
                <div className="flex items-center gap-2">
                  {result.allowed ? (
                    <CheckCircle2 size={16} className="text-success" />
                  ) : (
                    <XCircle size={16} className="text-danger" />
                  )}
                  <p className="text-[13px] font-semibold">
                    {result.allowed ? "ACCESS GRANTED" : "ACCESS DENIED"}
                  </p>
                  <Badge tone={result.allowed ? "success" : "danger"}>{result.reason}</Badge>
                </div>
                <div className="mt-2 grid grid-cols-2 gap-1 text-[11px] text-ink-muted">
                  <span>Roles: {result.effective_roles.join(", ") || "—"}</span>
                  <span>Groups: {result.effective_groups.join(", ") || "—"}</span>
                  <span>Department: {result.department ?? "—"}</span>
                  <span className="mono">Policy: {result.policy_version}</span>
                </div>
              </div>
            )}
          </Panel>
        </div>

        <div className="space-y-4">
          <Panel className="p-4">
            <p className="mb-2 flex items-center gap-1.5 text-sm font-semibold">
              <ShieldCheck size={14} className="text-accent" /> How decisions are made
            </p>
            <ol className="space-y-2 text-[12px] leading-relaxed text-ink-muted">
              <li>1. Verified identity → active membership in this tenant.</li>
              <li>2. Roles, groups, department and expiry resolved from PostgreSQL.</li>
              <li>3. Classification permission gate (e.g. documents.read.restricted).</li>
              <li>4. Explicit deny → deny, before any allow rule.</li>
              <li>5. User grant, role, group or department grant → allow.</li>
              <li>6. Retrieval SQL mirrors the same predicate; survivors are re-checked.</li>
            </ol>
            <p className="mt-3 flex items-start gap-1.5 text-[11px] text-ink-faint">
              <ShieldAlert size={12} className="mt-0.5 shrink-0" />
              Tenant administrators do not automatically receive restricted-document access; the
              document ACL must also grant it.
            </p>
          </Panel>

          <Panel className="overflow-hidden">
            <div className="border-b border-hairline px-4 py-2.5">
              <p className="text-sm font-semibold">Policy history</p>
            </div>
            {!documentId ? (
              <EmptyState icon={Lock} title="No document selected" description="Select a document to see its change history." />
            ) : history.isLoading ? (
              <Loading />
            ) : (history.data?.items ?? []).length === 0 ? (
              <EmptyState icon={ShieldCheck} title="No recorded changes" description="Policy updates are recorded with before/after state." />
            ) : (
              <ul className="max-h-[300px] divide-y divide-hairline/60 overflow-y-auto">
                {(history.data?.items ?? []).map((entry) => (
                  <li key={entry.id} className="px-4 py-2.5">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[12px] font-medium text-ink">{entry.change_type}</span>
                      <span className="text-[10.5px] text-ink-faint">{formatDate(entry.created_at)}</span>
                    </div>
                    <p className="mono mt-1 truncate text-[10.5px] text-ink-faint">
                      {JSON.stringify(entry.after_state)}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        </div>
      </div>
    </div>
  );
}

function splitList(value: string): string[] {
  return value
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}
