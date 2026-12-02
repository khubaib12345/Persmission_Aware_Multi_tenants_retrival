import { useQuery } from "@tanstack/react-query";
import { Activity, Database, HardDrive, KeyRound, Server, Sparkles, TestTube2 } from "lucide-react";
import { api, type IntegrationHealth, type SecuritySummary } from "../lib/api";
import { useAuth } from "../lib/auth";
import {
  Badge,
  ErrorBanner,
  Loading,
  PageHeader,
  Panel,
  Stat,
  formatDate,
  statusTone,
} from "../components/ui";

export function SystemPage() {
  const { can } = useAuth();
  const health = useQuery({
    queryKey: ["health-integrations"],
    queryFn: () => api.get<IntegrationHealth>("/health/integrations"),
    enabled: can("audit.read"),
    refetchInterval: 30_000,
  });
  const summary = useQuery({
    queryKey: ["security-summary-system"],
    queryFn: () => api.get<SecuritySummary>("/audit/security-summary?window_hours=24"),
    enabled: can("audit.read"),
  });

  if (!can("audit.read")) {
    return <ErrorBanner message="System health requires the audit.read permission." />;
  }

  const data = health.data;

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Operations"
        title="System health & settings"
        description="Live dependency status. Secret values and connection strings are never returned by the API."
        actions={health.dataUpdatedAt ? <Badge tone="neutral">updated {formatDate(new Date(health.dataUpdatedAt).toISOString())}</Badge> : null}
      />

      {health.isLoading ? (
        <Loading label="Checking dependencies" />
      ) : health.isError || !data ? (
        <ErrorBanner message="Integration health could not be loaded." />
      ) : (
        <>
          {data.warnings.length > 0 && (
            <Panel className="border-warning/25 bg-warning/[0.04] p-4">
              <p className="mb-1.5 text-sm font-semibold text-[#f7d9a0]">Action required</p>
              <ul className="space-y-1 text-[12px] text-[#e8cfa0]">
                {data.warnings.map((warning) => (
                  <li key={warning}>• {warning}</li>
                ))}
              </ul>
            </Panel>
          )}

          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            <IntegrationCard
              title="PostgreSQL + pgvector"
              icon={Database}
              status={data.database.status}
              rows={[
                ["Server", data.database.server_version ?? "—"],
                ["pgvector", data.database.pgvector_version ?? "missing"],
                ["Runtime role", data.database.runtime_role ?? "—"],
                ["Tables with RLS", String(data.database.tables_with_rls ?? 0)],
              ]}
            />
            <IntegrationCard
              title="Authentication"
              icon={KeyRound}
              status="up"
              rows={[
                ["Mode", data.auth.mode],
                ["Dev tokens", data.auth.dev_auth_enabled ? "enabled" : "disabled"],
                ["OIDC issuer", data.auth.oidc_issuer_configured ? "configured" : "not configured"],
                ["Tenant source", "X-Tenant-Id + membership check"],
              ]}
            />
            <IntegrationCard
              title="Embeddings"
              icon={Sparkles}
              status={data.embeddings.degraded ? "degraded" : "up"}
              rows={[
                ["Active model", data.embeddings.active_model],
                ["Provider kind", data.embeddings.kind],
                ["Dimension", String(data.embeddings.dimension)],
                ["Fallback", data.embeddings.fallback_reason ?? "none"],
              ]}
            />
            <IntegrationCard
              title="LLM provider"
              icon={Server}
              status={data.llm.status}
              rows={[
                ["Provider", data.llm.provider ?? "not configured"],
                ["Model", data.llm.model ?? "—"],
                ["Is real LLM", data.llm.is_llm === undefined ? "—" : data.llm.is_llm ? "yes" : "no (development stub)"],
                ["Detail", data.llm.detail ?? data.llm.notice ?? "—"],
              ]}
            />
            <IntegrationCard
              title="Object storage"
              icon={HardDrive}
              status={data.storage.status}
              rows={[
                ["Backend", data.storage.backend ?? "—"],
                ["Root / bucket", data.storage.root ?? "—"],
              ]}
            />
            <IntegrationCard
              title="Langfuse observability"
              icon={Activity}
              status={data.langfuse.status}
              rows={[
                ["Configured", data.langfuse.configured ? "yes" : "no"],
                ["Host", data.langfuse.host ?? "—"],
                ["Redaction", "prompts & document text excluded"],
              ]}
            />
          </div>

          <div className="grid gap-4 xl:grid-cols-2">
            <Panel className="p-4">
              <p className="text-sm font-semibold">Request performance</p>
              <p className="text-[11.5px] text-ink-faint">Process-local buffer since the API last restarted.</p>
              <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
                <Mini label="P50" value={summary.data?.metrics.p50_ms} unit="ms" />
                <Mini label="P95" value={summary.data?.metrics.p95_ms} unit="ms" />
                <Mini label="P99" value={summary.data?.metrics.p99_ms} unit="ms" />
                <Mini label="Requests" value={summary.data?.metrics.total_requests} />
              </div>
              <div className="mt-4 max-h-[220px] overflow-y-auto">
                <table className="w-full text-left text-[11.5px]">
                  <thead className="text-ink-faint">
                    <tr className="border-b border-hairline">
                      <th className="py-1.5 font-medium">Route</th>
                      <th className="py-1.5 font-medium text-right">Count</th>
                      <th className="py-1.5 font-medium text-right">P95</th>
                      <th className="py-1.5 font-medium text-right">Errors</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(summary.data?.metrics.routes ?? {}).map(([route, value]) => (
                      <tr key={route} className="border-b border-hairline/50">
                        <td className="max-w-[260px] truncate py-1.5 mono text-ink-muted">{route}</td>
                        <td className="py-1.5 text-right mono">{value.count}</td>
                        <td className="py-1.5 text-right mono">{value.p95_ms ?? "—"}</td>
                        <td className={`py-1.5 text-right mono ${value.errors ? "text-danger" : ""}`}>{value.errors}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Panel>

            <Panel className="p-4">
              <p className="text-sm font-semibold">Configuration snapshot</p>
              <p className="text-[11.5px] text-ink-faint">Non-secret settings exposed for operational clarity.</p>
              <div className="mt-3 space-y-1.5 text-[11.5px]">
                <ConfigRow label="Retrieval cache" value={data.retrieval_cache.enabled ? `enabled · ${data.retrieval_cache.ttl_seconds}s` : "disabled"} />
                <ConfigRow label="Cache key scope" value={data.retrieval_cache.scope} />
                <ConfigRow label="Redis" value={data.redis.detail} />
                <ConfigRow label="Embedding dimension" value={String(data.embeddings.dimension)} />
                <ConfigRow label="Storage backend" value={data.storage.backend ?? "—"} />
              </div>
              <div className="mt-4 grid grid-cols-2 gap-3">
                <Stat label="Retrieval · 24h" value={summary.data?.retrieval.requests ?? "—"} icon={TestTube2} />
                <Stat
                  label="Denied candidates"
                  value={summary.data?.retrieval.denied_candidates ?? "—"}
                  tone="danger"
                  note="Filtered before context assembly"
                />
              </div>
            </Panel>
          </div>
        </>
      )}
    </div>
  );
}

function IntegrationCard({
  title,
  icon: Icon,
  status,
  rows,
}: {
  title: string;
  icon: typeof Database;
  status: string;
  rows: Array<[string, string]>;
}) {
  return (
    <Panel className="p-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <span className="grid h-7 w-7 place-items-center rounded-md border border-hairline bg-white/[0.03]">
            <Icon size={14} className="text-ink-muted" />
          </span>
          <p className="text-[12.5px] font-semibold">{title}</p>
        </div>
        <Badge tone={statusTone(status)}>{status}</Badge>
      </div>
      <dl className="mt-3 space-y-1.5">
        {rows.map(([label, value]) => (
          <div key={label} className="flex items-start justify-between gap-3 text-[11px]">
            <dt className="text-ink-faint">{label}</dt>
            <dd className="max-w-[62%] break-words text-right text-ink-muted">{value}</dd>
          </div>
        ))}
      </dl>
    </Panel>
  );
}

function Mini({ label, value, unit }: { label: string; value?: number | null; unit?: string }) {
  return (
    <div className="rounded-control border border-hairline bg-abyss/40 p-2">
      <p className="label">{label}</p>
      <p className="mt-0.5 text-[15px] font-semibold text-ink">
        {value === null || value === undefined ? "—" : `${value}${unit ? ` ${unit}` : ""}`}
      </p>
    </div>
  );
}

function ConfigRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-start justify-between gap-3 border-b border-hairline/50 py-1.5">
      <span className="text-ink-faint">{label}</span>
      <span className="max-w-[62%] break-words text-right text-ink-muted">{value}</span>
    </div>
  );
}
