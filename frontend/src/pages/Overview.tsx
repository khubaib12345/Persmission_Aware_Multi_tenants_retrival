import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  BookOpen,
  Boxes,
  Database,
  FileWarning,
  Layers,
  MessageSquare,
  ShieldAlert,
  Users,
} from "lucide-react";
import { lazy, Suspense, useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api, type IntegrationHealth, type Paged, type SecuritySummary } from "../lib/api";
import { useAuth } from "../lib/auth";
import {
  Badge,
  EmptyState,
  ErrorBanner,
  Loading,
  PageHeader,
  Panel,
  Stat,
  formatDate,
  statusTone,
} from "../components/ui";
import type { PipelineNode } from "../components/Pipeline3D";

const PipelineScene = lazy(() => import("../components/Pipeline3D"));

type Overview = {
  tenant_id: string;
  documents: { total: number; accessible: number; indexed: number; failed: number; chunks: number };
  users: { members: number; suspended: number };
  chat: { conversations: number; assistant_messages: number };
  retrieval_24h: { requests: number; avg_duration_ms: number; denied_candidates: number };
  ingestion: Record<string, number>;
  security_24h: { events: number | null; denied: number | null };
  generated_at: string;
};

type Job = {
  id: string;
  document_id: string;
  status: string;
  stage: string;
  chunk_count: number;
  error_code: string | null;
  created_at: string;
};

export function OverviewPage() {
  const { can, activeTenant } = useAuth();
  const [selectedNode, setSelectedNode] = useState<PipelineNode | null>(null);

  const overview = useQuery({
    queryKey: ["overview", activeTenant?.id],
    queryFn: () => api.get<Overview>("/overview"),
    refetchInterval: 30_000,
  });
  const health = useQuery({
    queryKey: ["integrations", activeTenant?.id],
    queryFn: () => api.get<IntegrationHealth>("/health/integrations"),
    enabled: can("audit.read"),
    retry: false,
    refetchInterval: 60_000,
  });
  const security = useQuery({
    queryKey: ["security-summary", activeTenant?.id],
    queryFn: () => api.get<SecuritySummary>("/audit/security-summary?window_hours=24"),
    enabled: can("audit.read"),
    retry: false,
  });
  const jobs = useQuery({
    queryKey: ["jobs", activeTenant?.id],
    queryFn: () => api.get<Paged<Job>>("/ingestion/jobs?limit=6"),
    enabled: can("documents.update"),
    retry: false,
  });

  const data = overview.data;

  const nodes: PipelineNode[] = useMemo(() => {
    const dbUp = health.data?.database.status === "up";
    const llm = health.data?.llm.status ?? "unknown";
    return [
      {
        id: "request",
        label: "User request",
        status: "ok",
        metric: `${overview.data?.retrieval_24h.requests ?? 0} retrievals / 24h`,
        detail: "Authenticated HTTPS request with a bearer token and explicit tenant header.",
      },
      {
        id: "authn",
        label: "Authentication",
        status: dbUp ? "ok" : "down",
        metric: health.data?.auth.mode === "oidc" ? "OIDC / Keycloak" : "Signed dev tokens",
        detail: "Token signature, issuer, audience and expiry validation before any data access.",
      },
      {
        id: "policy",
        label: "Tenant & permission engine",
        status: dbUp ? "ok" : "down",
        metric: `${health.data?.database.tables_with_rls ?? 0} tables under RLS`,
        detail: "Membership resolution, role/group/ACL evaluation, classification gate and deny precedence.",
      },
      {
        id: "vector",
        label: "Vector retrieval",
        status: dbUp ? "ok" : "down",
        metric: `${overview.data?.documents.chunks ?? 0} indexed chunks`,
        detail: "pgvector cosine search with the authorization predicate inside the SQL WHERE clause.",
      },
      {
        id: "context",
        label: "Authorized context",
        status: (overview.data?.retrieval_24h.denied_candidates ?? 0) > 0 ? "degraded" : "ok",
        metric: `${overview.data?.retrieval_24h.denied_candidates ?? 0} denied candidates`,
        detail: "Only re-verified chunks are assembled into the prompt; denied text never enters it.",
      },
      {
        id: "llm",
        label: "LLM generation",
        status: llm === "up" ? "ok" : llm === "degraded" ? "degraded" : "down",
        metric: llm === "up" ? `${health.data?.llm.provider} · ${health.data?.llm.model}` : llm,
        detail: "Configurable provider adapter. Unconfigured deployments return HTTP 503 rather than fabricate.",
      },
      {
        id: "citation",
        label: "Response & citations",
        status: "ok",
        metric: `${overview.data?.chat.assistant_messages ?? 0} answers stored`,
        detail: "Streaming answer, citation rows, and independent authorization when a source is opened.",
      },
      {
        id: "audit",
        label: "Audit logging",
        status: security.data ? "ok" : "degraded",
        metric: `${security.data?.total_events ?? 0} events / 24h`,
        detail: "Append-only, tenant-scoped records with request and correlation identifiers.",
      },
    ];
  }, [health.data, overview.data, security.data]);

  const latencyData = useMemo(() => {
    const routes = security.data?.metrics.routes ?? {};
    return Object.entries(routes)
      .filter(([, value]) => value.p95_ms !== null)
      .sort((a, b) => (b[1].p95_ms ?? 0) - (a[1].p95_ms ?? 0))
      .slice(0, 6)
      .map(([route, value]) => ({
        route: route.replace("/api/v1", "").slice(0, 26),
        p95: value.p95_ms ?? 0,
      }));
  }, [security.data]);

  if (overview.isError) {
    return <ErrorBanner message="Unable to load tenant metrics." />;
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={activeTenant?.name ?? "Organization"}
        title="Operational overview"
        description="Live tenant metrics from the platform database. Figures are scoped to your membership and permissions."
        actions={
          data ? (
            <Badge tone="neutral">Updated {formatDate(data.generated_at)}</Badge>
          ) : null
        }
      />

      {overview.isLoading || !data ? (
        <Loading label="Loading tenant metrics" />
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat
              label="Accessible documents"
              value={data.documents.accessible}
              note={`${data.documents.total} in tenant · ${data.documents.indexed} indexed`}
              icon={BookOpen}
            />
            <Stat
              label="Indexed chunks"
              value={data.documents.chunks.toLocaleString()}
              note="Embeddings stored in pgvector"
              icon={Layers}
            />
            <Stat
              label="Members"
              value={data.users.members}
              note={`${data.users.suspended} suspended account(s)`}
              icon={Users}
            />
            <Stat
              label="Retrievals · 24h"
              value={data.retrieval_24h.requests}
              note={`Avg ${data.retrieval_24h.avg_duration_ms} ms · ${data.retrieval_24h.denied_candidates} denied candidates`}
              icon={Activity}
            />
          </div>

          <div className="grid gap-4 xl:grid-cols-[1.6fr_1fr]">
            <Panel className="overflow-hidden">
              <div className="flex items-center justify-between border-b border-hairline px-4 py-3">
                <div>
                  <p className="text-sm font-semibold">Request pipeline</p>
                  <p className="text-[11.5px] text-ink-faint">
                    Interaction is driven by current service health and retrieval counters.
                  </p>
                </div>
                <Badge tone="accent">3D</Badge>
              </div>
              <Suspense fallback={<div className="h-[320px]" />}>
                <PipelineScene nodes={nodes} onSelect={setSelectedNode} />
              </Suspense>
              <div className="grid grid-cols-2 gap-px border-t border-hairline bg-hairline sm:grid-cols-4">
                {nodes.map((node) => (
                  <button
                    key={node.id}
                    onClick={() => setSelectedNode(node)}
                    className={`bg-graphite/60 px-3 py-2 text-left transition-colors hover:bg-accent/[0.05] ${
                      selectedNode?.id === node.id ? "bg-accent/[0.07]" : ""
                    }`}
                  >
                    <span className="flex items-center gap-1.5">
                      <span
                        className={`h-1.5 w-1.5 rounded-full ${
                          node.status === "ok"
                            ? "bg-accent"
                            : node.status === "degraded"
                              ? "bg-warning"
                              : "bg-danger"
                        }`}
                      />
                      <span className="truncate text-[11px] font-medium text-ink-muted">{node.label}</span>
                    </span>
                  </button>
                ))}
              </div>
            </Panel>

            <div className="space-y-4">
              <Panel className="p-4">
                <div className="flex items-center justify-between">
                  <p className="text-sm font-semibold">Selected stage</p>
                  {selectedNode && <Badge tone={statusTone(selectedNode.status)}>{selectedNode.status}</Badge>}
                </div>
                {selectedNode ? (
                  <div className="mt-2 space-y-2">
                    <p className="text-[15px] font-medium text-ink">{selectedNode.label}</p>
                    <p className="mono text-accent">{selectedNode.metric}</p>
                    <p className="text-[12px] leading-relaxed text-ink-muted">{selectedNode.detail}</p>
                  </div>
                ) : (
                  <p className="mt-2 text-[12px] leading-relaxed text-ink-faint">
                    Select a node in the pipeline or the legend to inspect its role and current metric.
                  </p>
                )}
              </Panel>

              <Panel className="p-4">
                <p className="text-sm font-semibold">Security · 24h</p>
                {security.isError || data.security_24h.events === null ? (
                  <p className="mt-2 text-[12px] text-ink-faint">
                    Security counts require the <span className="mono">audit.read</span> permission.
                  </p>
                ) : (
                  <div className="mt-3 grid grid-cols-2 gap-3">
                    <div>
                      <p className="label">Audit events</p>
                      <p className="stat-value text-ink">{data.security_24h.events}</p>
                    </div>
                    <div>
                      <p className="label">Denied decisions</p>
                      <p className="stat-value text-danger">{data.security_24h.denied}</p>
                    </div>
                    <div>
                      <p className="label">Cross-tenant attempts</p>
                      <p className="text-lg font-semibold">{security.data?.cross_tenant_attempts ?? 0}</p>
                    </div>
                    <div>
                      <p className="label">Permission changes</p>
                      <p className="text-lg font-semibold">{security.data?.permission_changes ?? 0}</p>
                    </div>
                  </div>
                )}
              </Panel>

              <Panel className="p-4">
                <div className="flex items-center justify-between">
                  <p className="text-sm font-semibold">Ingestion state</p>
                  <Badge tone={data.documents.failed ? "danger" : "success"}>
                    {data.documents.failed ? `${data.documents.failed} failed` : "healthy"}
                  </Badge>
                </div>
                <div className="mt-3 space-y-1.5">
                  {Object.keys(data.ingestion).length === 0 ? (
                    <p className="text-[12px] text-ink-faint">No ingestion jobs recorded yet.</p>
                  ) : (
                    Object.entries(data.ingestion).map(([status, count]) => (
                      <div key={status} className="flex items-center justify-between text-[12px]">
                        <span className="text-ink-muted">{status}</span>
                        <span className="mono text-ink">{count}</span>
                      </div>
                    ))
                  )}
                </div>
              </Panel>
            </div>
          </div>

          <div className="grid gap-4 xl:grid-cols-[1fr_1.2fr]">
            <Panel className="p-4">
              <div className="flex items-center justify-between">
                <div>
                  <p className="text-sm font-semibold">API latency by route</p>
                  <p className="text-[11.5px] text-ink-faint">P95 over the process lifetime, since last restart.</p>
                </div>
                <Badge tone="neutral">{security.data?.metrics.total_requests ?? 0} req</Badge>
              </div>
              <div className="mt-4 h-[190px]">
                {latencyData.length === 0 ? (
                  <EmptyState
                    icon={Activity}
                    title="No latency samples yet"
                    description="Make a few requests to populate the in-process latency buffer."
                  />
                ) : (
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={latencyData} margin={{ top: 4, right: 8, bottom: 0, left: -18 }}>
                      <CartesianGrid stroke="#1b2a40" vertical={false} />
                      <XAxis dataKey="route" tick={{ fill: "#61748f", fontSize: 10 }} axisLine={false} tickLine={false} />
                      <YAxis tick={{ fill: "#61748f", fontSize: 10 }} axisLine={false} tickLine={false} unit="ms" />
                      <Tooltip
                        contentStyle={{ background: "#0d1522", border: "1px solid #1b2a40", borderRadius: 8, fontSize: 12 }}
                        labelStyle={{ color: "#e8eef8" }}
                      />
                      <Bar dataKey="p95" fill="#46d9c7" radius={[3, 3, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                )}
              </div>
            </Panel>

            <Panel className="overflow-hidden">
              <div className="flex items-center justify-between border-b border-hairline px-4 py-3">
                <div>
                  <p className="text-sm font-semibold">Recent ingestion jobs</p>
                  <p className="text-[11.5px] text-ink-faint">Most recent six jobs for this tenant.</p>
                </div>
                <Badge tone="neutral">
                  <Database size={10} /> jobs
                </Badge>
              </div>
              {!can("documents.update") ? (
                <EmptyState
                  icon={FileWarning}
                  title="Permission required"
                  description="Ingestion monitoring requires documents.update."
                />
              ) : jobs.isLoading ? (
                <Loading />
              ) : jobs.data && jobs.data.items.length > 0 ? (
                <table className="w-full text-left text-[12px]">
                  <thead className="text-ink-faint">
                    <tr className="border-b border-hairline">
                      <th className="px-4 py-2 font-medium">Status</th>
                      <th className="px-4 py-2 font-medium">Stage</th>
                      <th className="px-4 py-2 font-medium">Chunks</th>
                      <th className="px-4 py-2 font-medium">Created</th>
                    </tr>
                  </thead>
                  <tbody>
                    {jobs.data.items.map((job) => (
                      <tr key={job.id} className="row-hover border-b border-hairline/60 last:border-0">
                        <td className="px-4 py-2">
                          <Badge tone={statusTone(job.status)}>{job.status}</Badge>
                        </td>
                        <td className="px-4 py-2 text-ink-muted">{job.stage}</td>
                        <td className="px-4 py-2 mono">{job.chunk_count}</td>
                        <td className="px-4 py-2 text-ink-faint">{formatDate(job.created_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <EmptyState
                  icon={Boxes}
                  title="No ingestion jobs"
                  description="Upload a document to create the first ingestion job."
                />
              )}
            </Panel>
          </div>

          {health.data?.warnings && health.data.warnings.length > 0 && (
            <Panel className="p-4">
              <p className="mb-2 flex items-center gap-2 text-sm font-semibold">
                <ShieldAlert size={15} className="text-warning" /> Configuration warnings
              </p>
              <ul className="space-y-1 text-[12px] text-ink-muted">
                {health.data.warnings.map((warning) => (
                  <li key={warning}>• {warning}</li>
                ))}
              </ul>
            </Panel>
          )}
        </>
      )}

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {[
          { icon: MessageSquare, label: "Conversations", value: data?.chat.conversations },
          { icon: Layers, label: "Assistant answers", value: data?.chat.assistant_messages },
          { icon: Users, label: "Suspended accounts", value: data?.users.suspended },
          { icon: FileWarning, label: "Failed ingests", value: data?.documents.failed },
        ].map((item) => (
          <Panel key={item.label} className="flex items-center gap-3 p-3">
            <item.icon size={16} className="text-ink-faint" />
            <div>
              <p className="label">{item.label}</p>
              <p className="text-[15px] font-semibold text-ink">{item.value ?? "—"}</p>
            </div>
          </Panel>
        ))}
      </div>
    </div>
  );
}
