import { useQuery } from "@tanstack/react-query";
import { Activity, Filter, ShieldAlert, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { api, type AuditEvent, type DocumentSummary, type Paged, type SecuritySummary } from "../lib/api";
import { useAuth } from "../lib/auth";
import {
  Badge,
  EmptyState,
  ErrorBanner,
  Loading,
  Modal,
  PageHeader,
  Pagination,
  Panel,
  Stat,
  decisionTone,
  formatDate,
} from "../components/ui";

export function AuditPage() {
  const { can } = useAuth();
  const [tab, setTab] = useState<"activity" | "inventory">("activity");
  const [action, setAction] = useState("");
  const [decision, setDecision] = useState("");
  const [origin, setOrigin] = useState("");
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<AuditEvent | null>(null);
  const [requestSearch, setRequestSearch] = useState("");
  const [inventoryMode, setInventoryMode] = useState<"document" | "user">("document");
  const [selectedDocumentId, setSelectedDocumentId] = useState("");
  const [selectedUserId, setSelectedUserId] = useState("");
  const limit = 25;

  const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
  if (action) params.set("action", action);
  if (decision) params.set("decision", decision);
  if (origin) params.set("origin", origin);

  const events = useQuery({
    queryKey: ["audit", params.toString()],
    queryFn: () => api.get<Paged<AuditEvent>>(`/audit/events?${params.toString()}`),
    enabled: can("audit.read") && tab === "activity",
  });
  const summary = useQuery({
    queryKey: ["security-summary"],
    queryFn: () => api.get<SecuritySummary>(`/audit/security-summary?window_hours=24`),
    enabled: can("audit.read"),
  });

  const documents = useQuery({
    queryKey: ["documents", "access-inventory"],
    queryFn: () => api.get<Paged<DocumentSummary>>(`/documents?limit=100`),
    enabled: can("documents.manage_access") && tab === "inventory",
  });
  const users = useQuery({
    queryKey: ["users", "access-inventory"],
    queryFn: () => api.get<Paged<any>>(`/users?limit=100`),
    enabled: can("documents.manage_access") && tab === "inventory",
  });

  const requestLifecycle = useQuery({
    queryKey: ["audit", "request", requestSearch],
    queryFn: () => api.get<any>(`/audit/requests/${requestSearch}`),
    enabled: can("audit.read") && requestSearch.trim().length > 0,
  });

  const docInventory = useQuery({
    queryKey: ["access", "document", selectedDocumentId],
    queryFn: () => api.get<any>(`/access/documents/${selectedDocumentId}/users`),
    enabled: can("documents.manage_access") && tab === "inventory" && inventoryMode === "document" && Boolean(selectedDocumentId),
  });
  const userInventory = useQuery({
    queryKey: ["access", "user", selectedUserId],
    queryFn: () => api.get<any>(`/access/users/${selectedUserId}/documents`),
    enabled: can("documents.manage_access") && tab === "inventory" && inventoryMode === "user" && Boolean(selectedUserId),
  });

  if (!can("audit.read")) {
    return (
      <div className="space-y-5">
        <PageHeader eyebrow="Governance" title="Audit & security center" />
        <Panel>
          <EmptyState
            icon={ShieldAlert}
            title="Audit access required"
            description="Your role does not include audit.read. Audit records are tenant-scoped and permission-controlled."
          />
        </Panel>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Governance"
        title="Audit & security center"
        description="Append-only security events and current document access inventory for this tenant."
        actions={<Badge tone="neutral">window 24h</Badge>}
      />

      <div className="flex gap-2">
        <button
          className={`rounded-control px-3 py-1.5 text-[12px] ${tab === "activity" ? "bg-ink text-abyss" : "border border-hairline text-ink-muted"}`}
          onClick={() => setTab("activity")}
        >
          Access activity
        </button>
        {can("documents.manage_access") && (
          <button
            className={`rounded-control px-3 py-1.5 text-[12px] ${tab === "inventory" ? "bg-ink text-abyss" : "border border-hairline text-ink-muted"}`}
            onClick={() => setTab("inventory")}
          >
            Document access inventory
          </button>
        )}
      </div>

      {tab === "activity" && (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="Events · 24h" value={summary.data?.total_events ?? "—"} icon={Activity} />
            <Stat
              label="Denied decisions"
              value={summary.data?.denials ?? "—"}
              icon={ShieldAlert}
              tone="danger"
              note={`${summary.data?.cross_tenant_attempts ?? 0} cross-tenant signals`}
            />
            <Stat
              label="Retrieval requests"
              value={summary.data?.retrieval.requests ?? "—"}
              icon={ShieldCheck}
              note={`avg ${summary.data?.retrieval.avg_duration_ms ?? 0} ms · ${summary.data?.retrieval.denied_candidates ?? 0} denied candidates`}
            />
            <Stat
              label="Permission changes"
              value={summary.data?.permission_changes ?? "—"}
              note={`${summary.data?.auth_failures ?? 0} auth failures`}
            />
          </div>

          <Panel className="flex flex-wrap items-center gap-2 p-3">
            <Filter size={13} className="text-ink-faint" />
            <select className="field w-auto py-1.5 text-[12px]" value={decision} onChange={(event) => { setDecision(event.target.value); setOffset(0); }} aria-label="Filter decision">
              <option value="">All decisions</option>
              <option value="ALLOW">ALLOW</option>
              <option value="DENY">DENY</option>
              <option value="NONE">NONE</option>
            </select>
            <select className="field w-auto py-1.5 text-[12px]" value={origin} onChange={(event) => { setOrigin(event.target.value); setOffset(0); }} aria-label="Filter origin">
              <option value="">All origins</option>
              <option value="APPLICATION">Application</option>
              <option value="SEEDED">Seeded (synthetic)</option>
            </select>
            <input
              className="field w-auto min-w-[180px] py-1.5 text-[12px]"
              placeholder="Action (e.g. DOCUMENT_ACCESSED)"
              value={action}
              onChange={(event) => { setAction(event.target.value.toUpperCase()); setOffset(0); }}
              aria-label="Filter action"
            />
          </Panel>

          <Panel className="overflow-hidden">
            {events.isLoading ? (
              <Loading />
            ) : events.isError ? (
              <ErrorBanner message="Audit events could not be loaded." />
            ) : (events.data?.items ?? []).length === 0 ? (
              <EmptyState icon={Activity} title="No matching events" description="Adjust the filters to widen the search." />
            ) : (
              <>
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[1000px] text-left text-[12px]">
                    <thead className="text-ink-faint">
                      <tr className="border-b border-hairline">
                        <th className="px-3 py-2.5 font-medium">Time</th>
                        <th className="px-3 py-2.5 font-medium">Employee</th>
                        <th className="px-3 py-2.5 font-medium">Department</th>
                        <th className="px-3 py-2.5 font-medium">Action</th>
                        <th className="px-3 py-2.5 font-medium">Document</th>
                        <th className="px-3 py-2.5 font-medium">Classification</th>
                        <th className="px-3 py-2.5 font-medium">Decision</th>
                        <th className="px-3 py-2.5 font-medium">Reason</th>
                        <th className="px-3 py-2.5 font-medium">Request ID</th>
                      </tr>
                    </thead>
                    <tbody>
                      {events.data?.items.map((event) => (
                        <tr
                          key={event.id}
                          className="row-hover cursor-pointer border-b border-hairline/60 last:border-0"
                          onClick={() => setSelected(event)}
                        >
                          <td className="whitespace-nowrap px-3 py-2 text-ink-faint">{formatDate(event.created_at)}</td>
                          <td className="px-3 py-2 text-ink">
                            <div>{event.actor_display_name ?? event.actor_user_id ?? "system"}</div>
                            <div className="text-[10.5px] text-ink-faint">{event.actor_email ?? ""}</div>
                          </td>
                          <td className="px-3 py-2 text-ink-muted">{event.actor_department ?? "—"}</td>
                          <td className="px-3 py-2 font-medium text-ink">{event.action}</td>
                          <td className="max-w-[180px] truncate px-3 py-2 text-ink-muted">
                            {event.resource_title ?? event.resource_id ?? "—"}
                          </td>
                          <td className="px-3 py-2 text-ink-muted">{event.resource_classification ?? "—"}</td>
                          <td className="px-3 py-2">
                            <Badge tone={decisionTone(event.decision)}>{event.decision}</Badge>
                          </td>
                          <td className="max-w-[200px] truncate px-3 py-2 text-ink-muted">{event.reason ?? "—"}</td>
                          <td className="max-w-[120px] truncate px-3 py-2 mono text-ink-faint">{event.request_id}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <Pagination total={events.data?.total ?? 0} limit={limit} offset={offset} onChange={setOffset} />
              </>
            )}
          </Panel>

          <Panel className="space-y-3 p-4">
            <div className="text-[13px] font-medium text-ink">Request investigation</div>
            <input
              className="field w-full py-1.5 text-[12px]"
              placeholder="Enter request ID"
              value={requestSearch}
              onChange={(event) => setRequestSearch(event.target.value)}
            />
            {requestLifecycle.isLoading && <Loading />}
            {requestLifecycle.isError && <ErrorBanner message="Request lifecycle could not be loaded." />}
            {requestLifecycle.data && (
              <div className="space-y-2 text-[12px] text-ink-muted">
                <div>Stages: {(requestLifecycle.data.stages ?? []).map((s: any) => s.action).join(" → ")}</div>
                {requestLifecycle.data.assistant_message && (
                  <div>
                    Final status: {requestLifecycle.data.assistant_message.status} · {requestLifecycle.data.assistant_message.model}
                  </div>
                )}
                <div>Citations: {(requestLifecycle.data.citation_chunk_ids ?? []).length}</div>
              </div>
            )}
          </Panel>
        </>
      )}

      {tab === "inventory" && (
        <Panel className="space-y-4 p-4">
          <div className="flex flex-wrap items-center gap-2">
            <button
              className={`rounded-control px-3 py-1.5 text-[12px] ${inventoryMode === "document" ? "bg-ink text-abyss" : "border border-hairline text-ink-muted"}`}
              onClick={() => setInventoryMode("document")}
            >
              Document → users
            </button>
            <button
              className={`rounded-control px-3 py-1.5 text-[12px] ${inventoryMode === "user" ? "bg-ink text-abyss" : "border border-hairline text-ink-muted"}`}
              onClick={() => setInventoryMode("user")}
            >
              User → documents
            </button>
          </div>

          {inventoryMode === "document" && (
            <div className="space-y-3">
              <select
                className="field w-full py-1.5 text-[12px]"
                value={selectedDocumentId}
                onChange={(e) => setSelectedDocumentId(e.target.value)}
                aria-label="Select document"
              >
                <option value="">Select a document…</option>
                {(documents.data?.items ?? []).map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.title} ({d.classification})
                  </option>
                ))}
              </select>
              {docInventory.isLoading && <Loading />}
              {docInventory.isError && <ErrorBanner message="Could not load document access inventory." />}
              {docInventory.data && (
                <div className="space-y-2">
                  <div className="text-[12px] text-ink-muted">
                    {docInventory.data.document?.title} · {docInventory.data.document?.classification} · policy {docInventory.data.policy?.policy_version}
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full min-w-[900px] text-left text-[12px]">
                      <thead className="text-ink-faint">
                        <tr className="border-b border-hairline">
                          <th className="px-3 py-2.5 font-medium">Employee</th>
                          <th className="px-3 py-2.5 font-medium">Department</th>
                          <th className="px-3 py-2.5 font-medium">Role</th>
                          <th className="px-3 py-2.5 font-medium">Groups</th>
                          <th className="px-3 py-2.5 font-medium">Status</th>
                          <th className="px-3 py-2.5 font-medium">Reason</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(docInventory.data.items ?? []).map((u: any) => (
                          <tr key={u.user_id} className="border-b border-hairline/60 last:border-0">
                            <td className="px-3 py-2 text-ink">
                              <div>{u.display_name}</div>
                              <div className="text-[10.5px] text-ink-faint">{u.email}</div>
                            </td>
                            <td className="px-3 py-2 text-ink-muted">{u.department ?? "—"}</td>
                            <td className="px-3 py-2 text-ink-muted">{(u.roles ?? []).join(", ") || "—"}</td>
                            <td className="px-3 py-2 text-ink-muted">{(u.groups ?? []).join(", ") || "—"}</td>
                            <td className="px-3 py-2">
                              <Badge tone={u.access_status === "ALLOW" ? "success" : "danger"}>{u.access_status}</Badge>
                            </td>
                            <td className="px-3 py-2 text-ink-muted">{u.reason}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          )}

          {inventoryMode === "user" && (
            <div className="space-y-3">
              <select
                className="field w-full py-1.5 text-[12px]"
                value={selectedUserId}
                onChange={(e) => setSelectedUserId(e.target.value)}
                aria-label="Select user"
              >
                <option value="">Select a user…</option>
                {(users.data?.items ?? []).map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.display_name} ({u.email})
                  </option>
                ))}
              </select>
              {userInventory.isLoading && <Loading />}
              {userInventory.isError && <ErrorBanner message="Could not load user document access." />}
              {userInventory.data && (
                <div className="space-y-2">
                  <div className="text-[12px] text-ink-muted">
                    {userInventory.data.user?.display_name} · {userInventory.data.user?.department ?? "—"}
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full min-w-[800px] text-left text-[12px]">
                      <thead className="text-ink-faint">
                        <tr className="border-b border-hairline">
                          <th className="px-3 py-2.5 font-medium">Document</th>
                          <th className="px-3 py-2.5 font-medium">Classification</th>
                          <th className="px-3 py-2.5 font-medium">Department</th>
                          <th className="px-3 py-2.5 font-medium">Status</th>
                          <th className="px-3 py-2.5 font-medium">Reason</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(userInventory.data.items ?? []).map((d: any) => (
                          <tr key={d.document_id} className="border-b border-hairline/60 last:border-0">
                            <td className="px-3 py-2 text-ink">{d.title}</td>
                            <td className="px-3 py-2 text-ink-muted">{d.classification}</td>
                            <td className="px-3 py-2 text-ink-muted">{d.department}</td>
                            <td className="px-3 py-2">
                              <Badge tone={d.access_status === "ALLOW" ? "success" : "danger"}>{d.access_status}</Badge>
                            </td>
                            <td className="px-3 py-2 text-ink-muted">{d.reason}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          )}
        </Panel>
      )}

      <Modal
        open={Boolean(selected)}
        onClose={() => setSelected(null)}
        title={selected?.action ?? "Event"}
        description={selected ? formatDate(selected.created_at) : undefined}
      >
        {selected && (
          <div className="space-y-2 text-[12px]">
            <Row label="Decision" value={selected.decision} />
            <Row label="Reason" value={selected.reason ?? "—"} />
            <Row label="Resource" value={`${selected.resource_type ?? "—"} / ${selected.resource_id ?? "—"}`} />
            <Row label="Resource title" value={selected.resource_title ?? "—"} />
            <Row label="Classification" value={selected.resource_classification ?? "—"} />
            <Row label="Policy version" value={selected.policy_version ?? "—"} />
            <Row label="Request ID" value={selected.request_id} mono />
            <Row label="Correlation ID" value={selected.correlation_id} mono />
            <Row label="Actor" value={selected.actor_display_name ?? selected.actor_user_id ?? "system"} />
            <Row label="Actor email" value={selected.actor_email ?? "—"} />
            <Row label="Actor status" value={selected.actor_status ?? "—"} />
            <Row label="Department" value={selected.actor_department ?? "—"} />
            <Row label="Roles" value={(selected.actor_roles ?? []).join(", ") || "—"} />
            <Row label="Groups" value={(selected.actor_groups ?? []).join(", ") || "—"} />
            <Row label="Membership status" value={selected.actor_membership_status ?? "—"} />
            <Row label="IP address" value={selected.ip_address ?? "—"} />
            <Row label="Origin" value={selected.origin} />
            <pre className="mt-2 max-h-52 overflow-auto rounded-control border border-hairline bg-abyss/60 p-3 text-[11px] text-ink-muted">
              {JSON.stringify(selected.metadata_json, null, 2)}
            </pre>
            <p className="text-[10.5px] text-ink-faint">
              Historical identity snapshots are shown when captured; otherwise unavailable historically. Audit records exclude document text, prompts and credentials.
            </p>
          </div>
        )}
      </Modal>
    </div>
  );
}

function Row({ label, value, mono }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="flex items-start justify-between gap-3 border-b border-hairline/50 py-1.5">
      <span className="text-ink-faint">{label}</span>
      <span className={`max-w-[70%] break-all text-right ${mono ? "mono" : ""} text-ink`}>{value}</span>
    </div>
  );
}
