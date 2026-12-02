import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ClipboardCheck,
  Database,
  KeyRound,
  Play,
  RotateCcw,
  ShieldCheck,
  Terminal,
  Users,
} from "lucide-react";
import { useState } from "react";
import {
  Badge,
  EmptyState,
  ErrorBanner,
  Field,
  InfoBanner,
  Loading,
  PageHeader,
  Panel,
  formatDate,
  statusTone,
} from "../components/ui";
import { adoptDevelopmentToken } from "../lib/auth";
import { ApiFailure } from "../lib/api";
import { devApi, type DevTenantDetail } from "../lib/dev";

type Tab = "organizations" | "probe" | "manual" | "evidence";

export function DeveloperPage() {
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<Tab>("organizations");
  const [selectedTenant, setSelectedTenant] = useState<string | null>(null);
  const [selectedUser, setSelectedUser] = useState<string>("");
  const [selectedDocument, setSelectedDocument] = useState<string>("");
  const [manualCase, setManualCase] = useState({
    case_id: "",
    category: "AUTHORIZED_RETRIEVAL",
    severity: "HIGH" as "CRITICAL" | "HIGH" | "MEDIUM" | "LOW",
    status: "PASS" as "PASS" | "FAIL" | "BLOCKED" | "NEEDS_INVESTIGATION",
    evidence_ref: "",
    notes: "",
    confirm: false,
  });
  const [error, setError] = useState<string | null>(null);

  const session = useQuery({
    queryKey: ["dev-session"],
    queryFn: devApi.session,
    retry: false,
    staleTime: 60_000,
  });
  const inventory = useQuery({
    queryKey: ["dev-inventory"],
    queryFn: devApi.inventory,
    enabled: session.isSuccess,
  });
  const detail = useQuery({
    queryKey: ["dev-tenant", selectedTenant],
    queryFn: () => devApi.tenant(selectedTenant as string),
    enabled: Boolean(selectedTenant) && session.isSuccess,
  });
  const trail = useQuery({
    queryKey: ["dev-probe", selectedUser, selectedDocument],
    queryFn: () => devApi.permissionCheck(selectedUser, selectedDocument),
    enabled: false,
    retry: false,
  });
  const evidence = useQuery({
    queryKey: ["dev-evidence"],
    queryFn: devApi.evidence,
    enabled: session.isSuccess && tab === "evidence",
  });
  const manualTests = useQuery({
    queryKey: ["dev-manual-summary"],
    queryFn: devApi.manualSummary,
    enabled: session.isSuccess && tab === "manual",
    refetchInterval: tab === "manual" ? 5000 : false,
  });

  const impersonate = useMutation({
    mutationFn: (userId: string) => devApi.impersonate(userId),
    onSuccess: (data) => {
      adoptDevelopmentToken(data.access_token);
    },
    onError: (err) =>
      setError(err instanceof ApiFailure ? err.error.message : "Impersonation failed."),
  });

  const reset = useMutation({
    mutationFn: devApi.reset,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["dev-evidence"] });
      void queryClient.invalidateQueries({ queryKey: ["dev-inventory"] });
      void queryClient.invalidateQueries({ queryKey: ["eval-runs"] });
      void queryClient.invalidateQueries({ queryKey: ["audit"] });
    },
    onError: (err) => setError(err instanceof ApiFailure ? err.error.message : "Reset failed."),
  });

  const recordManual = useMutation({
    mutationFn: () =>
      devApi.recordManualTest({
        case_id: manualCase.case_id.trim(),
        category: manualCase.category,
        severity: manualCase.severity,
        status: manualCase.status,
        evidence_ref: manualCase.evidence_ref.trim() || undefined,
        notes: manualCase.notes.trim() || undefined,
        confirm: true,
      }),
    onSuccess: () => {
      setManualCase((current) => ({ ...current, evidence_ref: "", notes: "", confirm: false }));
      void queryClient.invalidateQueries({ queryKey: ["dev-manual-summary"] });
      void queryClient.invalidateQueries({ queryKey: ["dev-evidence"] });
    },
    onError: (err) =>
      setError(err instanceof ApiFailure ? err.error.message : "The execution could not be recorded."),
  });

  const restore = useMutation({
    mutationFn: (batchId: string) => devApi.restore(batchId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["dev-evidence"] });
    },
    onError: (err) => setError(err instanceof ApiFailure ? err.error.message : "Restore failed."),
  });

  if (session.isLoading) return <Loading label="Checking developer testing availability" />;

  if (session.isError) {
    return (
      <div className="space-y-5">
        <PageHeader eyebrow="Developer only" title="Developer Testing Lab" />
        <Panel className="p-5">
          <div className="flex items-start gap-3">
            <Terminal size={18} className="mt-0.5 text-ink-faint" />
            <div>
              <p className="text-sm font-semibold text-ink">The lab is not enabled</p>
              <p className="mt-1.5 max-w-2xl text-[12.5px] leading-relaxed text-ink-muted">
                This route only exists when the backend runs with{" "}
                <span className="mono">DEV_TESTING_ENABLED=true</span>,{" "}
                <span className="mono">AUTH_MODE=dev</span>, a non-production{" "}
                <span className="mono">ENVIRONMENT</span>, and the signed-in email listed in{" "}
                <span className="mono">DEV_TESTING_IDENTITIES</span>. It is refused outright in
                production and is never a route in an OIDC deployment.
              </p>
              <p className="mt-2 text-[11.5px] text-ink-faint">
                See <span className="mono">docs/TEST_QUERIES.md</span>{" "}
                for the exact commands.
              </p>
            </div>
          </div>
        </Panel>
      </div>
    );
  }

  const data = session.data;
  const tenants = inventory.data?.items ?? [];
  const activeDetail: DevTenantDetail | undefined = detail.data;

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Developer only"
        title="Developer Testing Lab"
        description="Inspect every seeded organization, authenticate as a synthetic employee through the real identity path, explain any authorization decision, and archive demonstration data reversibly."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone="warning">development</Badge>
            <Badge tone="neutral">auth_mode {data?.auth_mode}</Badge>
            <Badge tone="accent">{data?.tenant_count} organizations</Badge>
          </div>
        }
      />

      {error && <ErrorBanner message={error} />}

      <Panel className="p-3">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[11.5px] text-ink-muted">
          <span className="flex items-center gap-1.5">
            <ShieldCheck size={13} className="text-accent" />
            Signed in as <span className="mono text-ink">{data?.tester.email}</span>
          </span>
          <span className="text-ink-faint">
            allowlisted: {(data?.identity_allowlist ?? []).join(", ") || "none"}
          </span>
          <span className="ml-auto text-ink-faint">
            Every impersonation and reset is written to the audit log.
          </span>
        </div>
        {(data?.warnings?.length ?? 0) > 0 && (
          <div className="mt-2">
            <InfoBanner>{data?.warnings.join(" ")}</InfoBanner>
          </div>
        )}
      </Panel>

      <div className="flex gap-1 rounded-control border border-hairline bg-abyss/40 p-1">
        {(
          [
            ["organizations", "Organizations & users"],
            ["probe", "Permission probe"],
            ["manual", "Manual regression"],
            ["evidence", "Evidence & reset"],
          ] as const
        ).map(([value, label]) => (
          <button
            key={value}
            onClick={() => setTab(value)}
            className={`flex-1 rounded-[6px] px-3 py-1.5 text-[12px] font-medium transition-colors ${
              tab === value ? "bg-white/[0.06] text-ink" : "text-ink-faint hover:text-ink-muted"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === "organizations" && (
        <>
          <Panel className="overflow-hidden">
            <div className="border-b border-hairline px-4 py-2.5">
              <p className="text-sm font-semibold">Organization inventory</p>
              <p className="text-[11.5px] text-ink-faint">
                Cross-tenant ground truth, readable only by the configured developer identity.
              </p>
            </div>
            {inventory.isLoading ? (
              <Loading />
            ) : tenants.length === 0 ? (
              <EmptyState icon={Database} title="No organizations" description="Seed the dataset first." />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[980px] text-left text-[12px]">
                  <thead className="text-ink-faint">
                    <tr className="border-b border-hairline">
                      <th className="px-4 py-2 font-medium">Organization</th>
                      <th className="px-3 py-2 font-medium">Tenant ID</th>
                      <th className="px-3 py-2 text-right font-medium">Users</th>
                      <th className="px-3 py-2 text-right font-medium">Docs</th>
                      <th className="px-3 py-2 text-right font-medium">Chunks</th>
                      <th className="px-3 py-2 text-right font-medium">Live audit</th>
                      <th className="px-3 py-2 text-right font-medium">Seeded audit</th>
                      <th className="px-3 py-2 font-medium">Classifications</th>
                    </tr>
                  </thead>
                  <tbody>
                    {tenants.map((tenant) => (
                      <tr
                        key={tenant.id}
                        onClick={() => {
                          setSelectedTenant(tenant.id);
                          setSelectedUser("");
                          setSelectedDocument("");
                        }}
                        className={`row-hover cursor-pointer border-b border-hairline/60 last:border-0 ${
                          selectedTenant === tenant.id ? "bg-accent/[0.06]" : ""
                        }`}
                      >
                        <td className="px-4 py-2">
                          <p className="font-medium text-ink">{tenant.name}</p>
                          <p className="text-[10.5px] text-ink-faint">
                            {tenant.slug} · {tenant.industry ?? "—"}
                          </p>
                        </td>
                        <td className="px-3 py-2 mono text-[10.5px] text-ink-faint">{tenant.id}</td>
                        <td className="px-3 py-2 text-right mono">
                          {tenant.active_members}
                          {tenant.suspended_users > 0 && (
                            <span className="text-warning"> ({tenant.suspended_users} susp.)</span>
                          )}
                        </td>
                        <td className="px-3 py-2 text-right mono">{tenant.documents}</td>
                        <td className="px-3 py-2 text-right mono">{tenant.chunks}</td>
                        <td className="px-3 py-2 text-right mono text-accent">
                          {tenant.live_audit_events}
                        </td>
                        <td className="px-3 py-2 text-right mono text-ink-faint">
                          {tenant.seeded_audit_events}
                        </td>
                        <td className="px-3 py-2">
                          <div className="flex flex-wrap gap-1">
                            {Object.entries(tenant.classifications).map(([name, count]) => (
                              <span
                                key={name}
                                className="rounded border border-hairline px-1.5 py-0.5 text-[9.5px] text-ink-muted"
                              >
                                {name} {count}
                              </span>
                            ))}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>

          {!selectedTenant ? (
            <Panel>
              <EmptyState
                icon={Users}
                title="Select an organization"
                description="Pick a row to inspect its members, roles, groups and document access policies."
              />
            </Panel>
          ) : detail.isLoading ? (
            <Loading label="Loading organization" />
          ) : activeDetail ? (
            <div className="space-y-4">
              <Panel className="overflow-hidden">
                <div className="border-b border-hairline px-4 py-2.5">
                  <p className="text-sm font-semibold">
                    {activeDetail.tenant.name} · members
                  </p>
                  <p className="text-[11.5px] text-ink-faint">
                    Sign in as a synthetic employee through the real identity path.
                  </p>
                </div>
                <div className="max-h-[360px] overflow-y-auto">
                  <table className="w-full min-w-[760px] text-left text-[12px]">
                    <thead className="sticky top-0 bg-graphite text-ink-faint">
                      <tr className="border-b border-hairline">
                        <th className="px-4 py-2 font-medium">Person</th>
                        <th className="px-3 py-2 font-medium">Department</th>
                        <th className="px-3 py-2 font-medium">Roles</th>
                        <th className="px-3 py-2 font-medium">Groups</th>
                        <th className="px-3 py-2 font-medium">Status</th>
                        <th className="px-4 py-2 text-right font-medium">Test session</th>
                      </tr>
                    </thead>
                    <tbody>
                      {activeDetail.users.map((user) => (
                        <tr key={user.id} className="border-b border-hairline/60 last:border-0">
                          <td className="px-4 py-2">
                            <p className="font-medium text-ink">{user.display_name}</p>
                            <p className="text-[10.5px] text-ink-faint">{user.email}</p>
                          </td>
                          <td className="px-3 py-2 text-ink-muted">{user.department ?? "—"}</td>
                          <td className="px-3 py-2">
                            <div className="flex flex-wrap gap-1">
                              {user.roles.map((role) => (
                                <Badge key={role} tone="accent">
                                  {role}
                                </Badge>
                              ))}
                            </div>
                          </td>
                          <td className="px-3 py-2 text-ink-muted">
                            {user.groups.join(", ") || "—"}
                          </td>
                          <td className="px-3 py-2">
                            <Badge tone={statusTone(user.account_status)}>{user.account_status}</Badge>
                          </td>
                          <td className="px-4 py-2 text-right">
                            <button
                              className="btn btn-secondary px-2 py-1 text-[11px]"
                              disabled={
                                impersonate.isPending ||
                                user.account_status !== "ACTIVE"
                              }
                              onClick={() => {
                                setError(null);
                                impersonate.mutate(user.id);
                              }}
                            >
                              <KeyRound size={11} /> Sign in as
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Panel>

              <Panel className="overflow-hidden">
                <div className="border-b border-hairline px-4 py-2.5">
                  <p className="text-sm font-semibold">Document access policies</p>
                  <p className="text-[11.5px] text-ink-faint">
                    Titles and ACLs only — no document content is exposed here.
                  </p>
                </div>
                <div className="max-h-[360px] overflow-y-auto">
                  <table className="w-full min-w-[900px] text-left text-[12px]">
                    <thead className="sticky top-0 bg-graphite text-ink-faint">
                      <tr className="border-b border-hairline">
                        <th className="px-4 py-2 font-medium">Document</th>
                        <th className="px-3 py-2 font-medium">Class</th>
                        <th className="px-3 py-2 font-medium">Allowed roles</th>
                        <th className="px-3 py-2 font-medium">Groups / depts</th>
                        <th className="px-3 py-2 font-medium">Policy</th>
                        <th className="px-3 py-2 text-right font-medium">Chunks</th>
                      </tr>
                    </thead>
                    <tbody>
                      {activeDetail.documents.map((document) => (
                        <tr
                          key={document.id}
                          onClick={() => setSelectedDocument(document.id)}
                          className={`row-hover cursor-pointer border-b border-hairline/60 last:border-0 ${
                            selectedDocument === document.id ? "bg-accent/[0.06]" : ""
                          }`}
                        >
                          <td className="max-w-[280px] px-4 py-2">
                            <p className="truncate font-medium text-ink">{document.title}</p>
                            <p className="mono truncate text-[10px] text-ink-faint">{document.id}</p>
                          </td>
                          <td className="px-3 py-2">
                            <Badge
                              tone={
                                document.classification === "RESTRICTED"
                                  ? "danger"
                                  : document.classification === "CONFIDENTIAL"
                                    ? "warning"
                                    : "neutral"
                              }
                            >
                              {document.classification}
                            </Badge>
                          </td>
                          <td className="px-3 py-2 text-ink-muted">
                            {document.allowed_roles.join(", ") || "—"}
                          </td>
                          <td className="px-3 py-2 text-ink-muted">
                            {[...document.allowed_groups, ...document.allowed_departments].join(", ") ||
                              "—"}
                          </td>
                          <td className="mono px-3 py-2 text-[10px] text-ink-faint">
                            {document.policy_version ?? "no policy"}
                            {document.requires_explicit_grant ? " · explicit" : ""}
                          </td>
                          <td className="px-3 py-2 text-right mono">{document.chunk_count}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Panel>
            </div>
          ) : (
            <ErrorBanner message="Organization detail could not be loaded." />
          )}
        </>
      )}

      {tab === "probe" && (
        <div className="grid gap-4 xl:grid-cols-[0.9fr_1.1fr]">
          <Panel className="p-4">
            <p className="text-sm font-semibold">Permission probe</p>
            <p className="mb-3 text-[11.5px] leading-relaxed text-ink-faint">
              Runs the real policy engine for a person/document pair and shows every gate. Select an
              organization first, then a person and a document from it.
            </p>
            <div className="space-y-3">
              <Field label="Organization">
                <select
                  className="field"
                  value={selectedTenant ?? ""}
                  onChange={(event) => {
                    setSelectedTenant(event.target.value || null);
                    setSelectedUser("");
                    setSelectedDocument("");
                  }}
                >
                  <option value="">Choose an organization…</option>
                  {tenants.map((tenant) => (
                    <option key={tenant.id} value={tenant.id}>
                      {tenant.name}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Person">
                <select
                  className="field"
                  value={selectedUser}
                  onChange={(event) => setSelectedUser(event.target.value)}
                  disabled={!activeDetail}
                >
                  <option value="">Choose a person…</option>
                  {(activeDetail?.users ?? []).map((user) => (
                    <option key={user.id} value={user.id}>
                      {user.display_name} · {user.roles.join("/") || "no role"}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Document">
                <select
                  className="field"
                  value={selectedDocument}
                  onChange={(event) => setSelectedDocument(event.target.value)}
                  disabled={!activeDetail}
                >
                  <option value="">Choose a document…</option>
                  {(activeDetail?.documents ?? []).map((document) => (
                    <option key={document.id} value={document.id}>
                      {document.classification} · {document.title}
                    </option>
                  ))}
                </select>
              </Field>
              <button
                className="btn btn-primary w-full"
                disabled={!selectedUser || !selectedDocument || trail.isFetching}
                onClick={() => void trail.refetch()}
              >
                <Play size={13} /> {trail.isFetching ? "Evaluating…" : "Evaluate decision"}
              </button>
              {trail.isError && (
                <ErrorBanner
                  message={
                    trail.error instanceof ApiFailure
                      ? trail.error.error.message
                      : "The decision could not be evaluated."
                  }
                />
              )}
            </div>
          </Panel>

          <Panel className="p-4">
            {!trail.data ? (
              <EmptyState
                icon={ShieldCheck}
                title="No decision yet"
                description="Run the probe to see each authorization gate, its inputs and the authoritative outcome."
              />
            ) : (
              <div className="space-y-3">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone={trail.data.allowed ? "success" : "danger"}>
                    {trail.data.allowed ? "ALLOW" : "DENY"}
                  </Badge>
                  <span className="mono text-[11.5px] text-ink">{trail.data.reason}</span>
                  <span className="ml-auto text-[10.5px] text-ink-faint">
                    {formatDate(trail.data.evaluated_at)}
                  </span>
                </div>
                <p className="text-[11.5px] leading-relaxed text-ink-muted">
                  {trail.data.document.classification} · {trail.data.document.title} for{" "}
                  {trail.data.user.email}
                </p>
                <ol className="space-y-1.5">
                  {trail.data.steps.map((step) => (
                    <li
                      key={step.step}
                      className={`flex items-start gap-2 rounded-control border px-2.5 py-1.5 text-[11.5px] ${
                        step.passed
                          ? "border-success/25 bg-success/[0.04]"
                          : "border-danger/25 bg-danger/[0.04]"
                      }`}
                    >
                      <span className={step.passed ? "text-success" : "text-danger"}>
                        {step.passed ? "✓" : "✗"}
                      </span>
                      <div>
                        <p className="font-medium text-ink">{step.step}</p>
                        <p className="text-[10.5px] text-ink-faint">{step.detail}</p>
                      </div>
                    </li>
                  ))}
                </ol>
                <div className="rounded-control border border-hairline bg-abyss/40 p-2.5 text-[11px] text-ink-muted">
                  <p>
                    Roles: {trail.data.subject.roles.join(", ") || "—"} · Groups:{" "}
                    {trail.data.subject.groups.join(", ") || "—"} · Department:{" "}
                    {trail.data.subject.department ?? "—"}
                  </p>
                  <p className="mono mt-1 text-[10.5px] text-ink-faint">
                    policy {trail.data.policy.policy_version ?? "none"} · subject{" "}
                    {trail.data.subject.policy_version ?? "n/a"}
                  </p>
                </div>
              </div>
            )}
          </Panel>
        </div>
      )}

      {tab === "manual" && (
        <div className="space-y-4">
          <Panel className="p-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <p className="text-sm font-semibold">Manual regression evidence</p>
                <p className="mt-1 max-w-2xl text-[11.5px] leading-relaxed text-ink-muted">
                  These counters come only from executions you record after performing a catalog case.
                  Runs are insert-only: a rerun adds a new result and never rewrites the previous one.
                  Zero means <span className="font-medium text-ink">testing has not started</span>, not
                  that the platform is secure.
                </p>
              </div>
              {manualTests.data?.last_executed_at && (
                <Badge tone="neutral">
                  last result {formatDate(manualTests.data.last_executed_at)}
                </Badge>
              )}
            </div>
            {manualTests.isLoading ? (
              <Loading />
            ) : manualTests.data ? (
              <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
                {[
                  ["Manual experiments", manualTests.data.counts.manual_security_experiments],
                  ["Executions recorded", manualTests.data.counts.test_cases_executed],
                  ["Passed", manualTests.data.counts.passed_cases],
                  ["Failed", manualTests.data.counts.failed_cases],
                  ["Blocked", manualTests.data.counts.blocked_cases],
                  ["Critical violations", manualTests.data.counts.critical_violations],
                ].map(([label, value]) => (
                  <div key={String(label)} className="rounded-control border border-hairline bg-abyss/40 p-2">
                    <p className="label truncate">{label}</p>
                    <p className="mt-0.5 text-[17px] font-semibold text-ink">{value}</p>
                  </div>
                ))}
              </div>
            ) : (
              <ErrorBanner message="Manual-test counters could not be loaded." />
            )}
            {manualTests.data && manualTests.data.counts.test_cases_executed === 0 && (
              <div className="mt-3 rounded-control border border-hairline bg-abyss/30 p-3 text-[12px] text-ink-muted">
                No manual security experiments have been executed yet. Start your first test to
                generate evidence.
              </div>
            )}
          </Panel>

          <div className="grid gap-4 xl:grid-cols-[1fr,1.25fr]">
            <Panel className="p-4">
              <p className="text-sm font-semibold">Record a completed execution</p>
              <p className="mb-3 mt-1 text-[11.5px] leading-relaxed text-ink-faint">
                Use the case id from the catalog (for example <span className="mono">NS-A01</span>).
                Record only after you have actually observed the result.
              </p>
              <div className="grid grid-cols-2 gap-3">
                <Field label="Case ID">
                  <input
                    className="field"
                    value={manualCase.case_id}
                    placeholder="NS-A01"
                    onChange={(event) => setManualCase({ ...manualCase, case_id: event.target.value })}
                  />
                </Field>
                <Field label="Category">
                  <select
                    className="field"
                    value={manualCase.category}
                    onChange={(event) => setManualCase({ ...manualCase, category: event.target.value })}
                  >
                    <option value="AUTHORIZED_RETRIEVAL">Authorized retrieval</option>
                    <option value="CROSS_TENANT">Cross-tenant</option>
                    <option value="SAME_TENANT_RBAC">Same-tenant RBAC</option>
                    <option value="REVOCATION_STATUS">Revocation / status</option>
                    <option value="MANIPULATED_API">Manipulated API</option>
                  </select>
                </Field>
                <Field label="Result">
                  <select
                    className="field"
                    value={manualCase.status}
                    onChange={(event) =>
                      setManualCase({
                        ...manualCase,
                        status: event.target.value as typeof manualCase.status,
                      })
                    }
                  >
                    <option value="PASS">PASS</option>
                    <option value="FAIL">FAIL</option>
                    <option value="BLOCKED">BLOCKED</option>
                    <option value="NEEDS_INVESTIGATION">NEEDS INVESTIGATION</option>
                  </select>
                </Field>
                <Field label="Severity">
                  <select
                    className="field"
                    value={manualCase.severity}
                    onChange={(event) =>
                      setManualCase({
                        ...manualCase,
                        severity: event.target.value as typeof manualCase.severity,
                      })
                    }
                  >
                    <option value="CRITICAL">CRITICAL</option>
                    <option value="HIGH">HIGH</option>
                    <option value="MEDIUM">MEDIUM</option>
                    <option value="LOW">LOW</option>
                  </select>
                </Field>
                <div className="col-span-2">
                  <Field label="Evidence reference (report path, audit id, screenshot name)">
                    <input
                      className="field"
                      value={manualCase.evidence_ref}
                      placeholder="data/reports/manual/NS-A01.md"
                      onChange={(event) =>
                        setManualCase({ ...manualCase, evidence_ref: event.target.value })
                      }
                    />
                  </Field>
                </div>
                <div className="col-span-2">
                  <Field label="Observation">
                    <textarea
                      className="field min-h-[64px]"
                      value={manualCase.notes}
                      placeholder="What you observed, including the status code and citation title"
                      onChange={(event) => setManualCase({ ...manualCase, notes: event.target.value })}
                    />
                  </Field>
                </div>
              </div>
              <label className="mt-3 flex items-start gap-2 text-[11.5px] text-ink-muted">
                <input
                  type="checkbox"
                  className="mt-0.5"
                  checked={manualCase.confirm}
                  onChange={(event) => setManualCase({ ...manualCase, confirm: event.target.checked })}
                />
                I executed this case and observed the result above. Recording it does not change the
                application behaviour.
              </label>
              <button
                className="btn btn-primary mt-3 w-full"
                disabled={
                  recordManual.isPending ||
                  !manualCase.confirm ||
                  manualCase.case_id.trim().length < 3
                }
                onClick={() => {
                  setError(null);
                  recordManual.mutate();
                }}
              >
                <ClipboardCheck size={13} />
                {recordManual.isPending ? "Recording…" : "Record execution"}
              </button>
              {recordManual.data && (
                <p className="mt-2 text-[11.5px] text-success">
                  Recorded {recordManual.data.execution.case_id} as{" "}
                  {recordManual.data.execution.status}.
                </p>
              )}
            </Panel>

            <Panel className="overflow-hidden">
              <div className="border-b border-hairline px-4 py-2.5">
                <p className="text-sm font-semibold">Latest result per case</p>
                <p className="text-[11.5px] text-ink-faint">
                  Latest and previous execution are shown separately; history is never overwritten.
                </p>
              </div>
              {manualTests.isLoading ? (
                <Loading />
              ) : (manualTests.data?.cases.length ?? 0) === 0 ? (
                <EmptyState
                  icon={ClipboardCheck}
                  title="Nothing executed yet"
                  description="Run a catalog case, then record its result here."
                />
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[760px] text-left text-[12px]">
                    <thead className="text-ink-faint">
                      <tr className="border-b border-hairline">
                        <th className="px-4 py-2 font-medium">Case</th>
                        <th className="px-3 py-2 font-medium">Latest</th>
                        <th className="px-3 py-2 font-medium">Previous</th>
                        <th className="px-3 py-2 font-medium">Executed by</th>
                        <th className="px-3 py-2 font-medium">When</th>
                        <th className="px-3 py-2 text-right font-medium">Runs</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(manualTests.data?.cases ?? []).map((item) => (
                        <tr key={item.case_id} className="border-b border-hairline/60 last:border-0">
                          <td className="px-4 py-2">
                            <span className="mono text-[11px] text-ink">{item.case_id}</span>
                            <p className="text-[10px] text-ink-faint">{item.category}</p>
                          </td>
                          <td className="px-3 py-2">
                            <Badge tone={statusTone(item.latest.status)}>{item.latest.status}</Badge>
                            <p className="mt-0.5 text-[10px] text-ink-faint">
                              {item.latest.severity}
                            </p>
                          </td>
                          <td className="px-3 py-2">
                            {item.previous ? (
                              <Badge tone={statusTone(item.previous.status)}>
                                {item.previous.status}
                              </Badge>
                            ) : (
                              <span className="text-[11px] text-ink-faint">—</span>
                            )}
                          </td>
                          <td className="px-3 py-2 text-[11px] text-ink-muted">
                            {item.latest.executed_by_email}
                          </td>
                          <td className="px-3 py-2 text-[11px] text-ink-faint">
                            {formatDate(item.latest.executed_at)}
                          </td>
                          <td className="mono px-3 py-2 text-right">{item.execution_count}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Panel>
          </div>
        </div>
      )}

      {tab === "evidence" && (
        <div className="space-y-4">
          <Panel className="p-4">
            <p className="text-sm font-semibold">Evidence separation</p>
            <p className="mb-3 text-[11.5px] leading-relaxed text-ink-faint">
              Seeded demonstration rows and records produced by real execution are counted
              separately. Archiving moves only demonstration rows; organizations, users, documents,
              ACLs and datasets are preserved.
            </p>
            {evidence.isLoading ? (
              <Loading />
            ) : evidence.data ? (
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4">
                {Object.entries(evidence.data.counts).map(([key, value]) => (
                  <div key={key} className="rounded-control border border-hairline bg-abyss/40 p-2">
                    <p className="label truncate">{key.replaceAll("_", " ")}</p>
                    <p className="mt-0.5 text-[15px] font-semibold text-ink">{value}</p>
                  </div>
                ))}
              </div>
            ) : (
              <ErrorBanner message="Evidence summary could not be loaded." />
            )}
          </Panel>

          <Panel className="p-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <p className="text-sm font-semibold">Reversible demonstration reset</p>
                <p className="mt-1 max-w-2xl text-[11.5px] leading-relaxed text-ink-muted">
                  Archives seeded audit events, conversations, retrieval events, authorization
                  decisions and evaluation runs into <span className="mono">archived_demo_records</span>.
                  Nothing is deleted permanently and no security configuration is touched.
                </p>
              </div>
              <button
                className="btn btn-secondary"
                disabled={reset.isPending}
                onClick={() => {
                  if (
                    window.confirm(
                      "Archive all demonstration data into a reversible batch? Organizations, users, documents, ACLs and datasets are preserved.",
                    )
                  ) {
                    setError(null);
                    reset.mutate();
                  }
                }}
              >
                <RotateCcw size={13} /> {reset.isPending ? "Archiving…" : "Archive demo data"}
              </button>
            </div>
            {reset.data && (
              <div className="mt-3 rounded-control border border-success/25 bg-success/[0.05] p-2.5 text-[11.5px]">
                <p className="text-ink">
                  Batch <span className="mono">{reset.data.batch_id}</span> archived.
                </p>
                <p className="mono mt-1 text-[10.5px] text-ink-faint">
                  {Object.entries(reset.data.deleted)
                    .map(([table, count]) => `${table}=${count}`)
                    .join(" · ")}
                </p>
              </div>
            )}
            {restore.data && (
              <div className="mt-3 rounded-control border border-info/25 bg-info/[0.05] p-2.5 text-[11.5px] text-ink">
                Batch <span className="mono">{restore.data.batch_id}</span> restored.
              </div>
            )}
          </Panel>

          <Panel className="overflow-hidden">
            <div className="border-b border-hairline px-4 py-2.5">
              <p className="text-sm font-semibold">Recorded experiments and reset batches</p>
            </div>
            {evidence.data && evidence.data.runs.length > 0 ? (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[720px] text-left text-[12px]">
                  <thead className="text-ink-faint">
                    <tr className="border-b border-hairline">
                      <th className="px-4 py-2 font-medium">Run</th>
                      <th className="px-3 py-2 font-medium">Type</th>
                      <th className="px-3 py-2 font-medium">Gate</th>
                      <th className="px-3 py-2 font-medium">Executed by</th>
                      <th className="px-3 py-2 font-medium">Evidence</th>
                      <th className="px-3 py-2 text-right font-medium">Results</th>
                    </tr>
                  </thead>
                  <tbody>
                    {evidence.data.runs.map((run) => (
                      <tr key={run.id} className="border-b border-hairline/60 last:border-0">
                        <td className="mono px-4 py-2 text-[10.5px] text-ink-faint">
                          {run.id.slice(0, 8)}
                        </td>
                        <td className="px-3 py-2 text-ink-muted">{run.run_type}</td>
                        <td className="px-3 py-2">
                          <Badge tone={statusTone(run.gate_status)}>{run.gate_status}</Badge>
                        </td>
                        <td className="px-3 py-2 text-ink-muted">
                          {run.executed_by_email ?? "unattributed"}
                        </td>
                        <td className="px-3 py-2">
                          <Badge tone={run.evidence_kind === "EXECUTED" ? "success" : "warning"}>
                            {run.evidence_kind}
                          </Badge>
                        </td>
                        <td className="px-3 py-2 text-right mono">{run.result_count}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <EmptyState
                icon={AlertTriangle}
                title="No executed experiments recorded"
                description="Run a dataset from the Evaluation page. Nothing is pre-populated."
              />
            )}
            {evidence.data && evidence.data.reset_batches.length > 0 && (
              <div className="border-t border-hairline">
                <p className="label px-4 py-2">Reset batches</p>
                <ul className="divide-y divide-hairline/60">
                  {evidence.data.reset_batches.map((batch) => (
                    <li
                      key={batch.batch_id}
                      className="flex flex-wrap items-center gap-2 px-4 py-2 text-[11.5px]"
                    >
                      <span className="mono text-[10.5px] text-ink-faint">
                        {batch.batch_id.slice(0, 8)}
                      </span>
                      <span className="text-ink-muted">{formatDate(batch.created_at)}</span>
                      <span className="text-ink-faint">{batch.actor_email ?? "—"}</span>
                      <span className="ml-auto flex items-center gap-2">
                        {batch.restored_at ? (
                          <Badge tone="success">restored</Badge>
                        ) : (
                          <button
                            className="btn btn-secondary px-2 py-0.5 text-[10.5px]"
                            disabled={restore.isPending}
                            onClick={() => {
                              if (window.confirm("Restore this archived batch?")) {
                                setError(null);
                                restore.mutate(batch.batch_id);
                              }
                            }}
                          >
                            Restore
                          </button>
                        )}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </Panel>
        </div>
      )}
    </div>
  );
}
