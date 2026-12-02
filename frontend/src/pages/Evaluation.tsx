import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FlaskConical, Info, Play, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { ApiFailure, api, type EvaluationDataset, type EvaluationRun, type Paged, type PromptVersion } from "../lib/api";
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

export function EvaluationPage() {
  const { can } = useAuth();
  const queryClient = useQueryClient();
  const [selectedDataset, setSelectedDataset] = useState<string | null>(null);
  const [selectedRun, setSelectedRun] = useState<EvaluationRun | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [promptLeft, setPromptLeft] = useState<string | null>(null);
  const [promptRight, setPromptRight] = useState<string | null>(null);
  const [expandedPrompt, setExpandedPrompt] = useState<string | null>(null);

  const datasets = useQuery({
    queryKey: ["eval-datasets"],
    queryFn: () => api.get<EvaluationDataset[]>("/evaluations/datasets"),
    enabled: can("evaluations.read"),
  });
  const runs = useQuery({
    queryKey: ["eval-runs"],
    queryFn: () => api.get<Paged<EvaluationRun>>("/evaluations/runs?limit=25"),
    enabled: can("evaluations.read"),
  });
  const results = useQuery({
    queryKey: ["eval-results", selectedRun?.id],
    queryFn: () => api.get<Paged<{ id: string; case_ref: string; passed: boolean; metrics: Record<string, number>; latency_ms: number | null }>>(
      `/evaluations/runs/${selectedRun?.id}/results?limit=25`,
    ),
    enabled: Boolean(selectedRun),
  });

  const launch = useMutation({
    mutationFn: (datasetId: string) =>
      api.post<EvaluationRun>("/evaluations/runs", { dataset_id: datasetId, top_k: 5 }),
    onSuccess: (run) => {
      setSelectedRun(run);
      void queryClient.invalidateQueries({ queryKey: ["eval-runs"] });
    },
    onError: (err) => setError(err instanceof ApiFailure ? err.error.message : "Evaluation run failed."),
  });

  const promptVersions = useQuery({
    queryKey: ["prompt-versions", "rag_system"],
    queryFn: () => api.get<PromptVersion[]>("/prompts/versions?name=rag_system"),
    enabled: can("tenant.manage"),
  });

  const activatePrompt = useMutation({
    mutationFn: (id: string) => api.post<PromptVersion>(`/prompts/versions/${id}/activate`, {}),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["prompt-versions"] }),
    onError: (err) => setError(err instanceof ApiFailure ? err.error.message : "Prompt activation failed."),
  });


  if (!can("evaluations.read")) {
    return (
      <div className="space-y-5">
        <PageHeader eyebrow="Quality" title="Evaluation center" />
        <Panel>
          <EmptyState icon={FlaskConical} title="Evaluation access required" description="Ask for the evaluations.read permission." />
        </Panel>
      </div>
    );
  }

  const metric = (run: EvaluationRun, key: string): string => {
    const value = run.metrics[key];
    if (value === null || value === undefined) return "—";
    if (typeof value === "number") {
      return key.includes("latency") ? `${Math.round(value)} ms` : value.toFixed(3);
    }
    return String(value);
  };

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Quality & release gates"
        title="Evaluation center"
        description="Security suites and retrieval experiments are executed against the real database and persisted. SILVER datasets are machine-generated and not human-reviewed."
      />
      {error && <ErrorBanner message={error} />}

      <div className="grid gap-4 xl:grid-cols-[1fr_1.35fr]">
        <div className="space-y-4">
          <Panel className="p-4">
            <p className="mb-1 text-sm font-semibold">Datasets</p>
            <p className="mb-3 text-[11.5px] text-ink-faint">
              SECURITY datasets hold authorization cases; SILVER holds generated retrieval questions.
            </p>
            {datasets.isLoading ? (
              <Loading />
            ) : (datasets.data ?? []).length === 0 ? (
              <EmptyState icon={FlaskConical} title="No datasets" description="Seed the synthetic dataset to create the security and silver evaluation sets." />
            ) : (
              <ul className="space-y-2">
                {(datasets.data ?? []).map((dataset) => (
                  <li key={dataset.id}>
                    <button
                      onClick={() => setSelectedDataset(dataset.id)}
                      className={`w-full rounded-control border p-2.5 text-left transition-colors ${
                        selectedDataset === dataset.id
                          ? "border-accent/40 bg-accent/[0.05]"
                          : "border-hairline hover:border-hairline-strong"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate text-[12.5px] font-medium text-ink">{dataset.name}</span>
                        <Badge
                          tone={
                            dataset.kind === "GOLDEN" ? "success" : dataset.kind === "SILVER" ? "warning" : "info"
                          }
                        >
                          {dataset.kind}
                        </Badge>
                      </div>
                      <p className="mt-0.5 text-[10.5px] text-ink-faint">
                        {dataset.case_count} cases · v{dataset.version}
                        {dataset.tenant_id ? " · tenant" : " · organization-agnostic"}
                      </p>
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {selectedDataset && (
              <button
                className="btn btn-primary mt-3 w-full"
                onClick={() => launch.mutate(selectedDataset)}
                disabled={launch.isPending || !can("evaluations.run")}
              >
                <Play size={13} /> {launch.isPending ? "Running…" : "Run selected dataset"}
              </button>
            )}
            {!can("evaluations.run") && (
              <p className="mt-2 text-[11px] text-ink-faint">Running experiments requires evaluations.run.</p>
            )}
          </Panel>

          <Panel className="p-4">
            <p className="mb-2 text-sm font-semibold">Release gate targets</p>
            <p className="mb-2 text-[10.5px] leading-relaxed text-ink-faint">
              These are thresholds, not measured results. A run below records the actual values; no run
              has been executed in this clean baseline.
            </p>
            <div className="space-y-1.5 text-[11.5px]">
              <div className="flex justify-between"><span className="text-ink-muted">Cross-tenant disclosure</span><span className="mono">0 allowed (target)</span></div>
              <div className="flex justify-between"><span className="text-ink-muted">Unauthorized context exposure</span><span className="mono">0 allowed (target)</span></div>
              <div className="flex justify-between"><span className="text-ink-muted">Recall@5 target</span><span className="mono">0.85</span></div>
              <div className="flex justify-between"><span className="text-ink-muted">Faithfulness target</span><span className="mono">0.90 (judge)</span></div>
              <div className="flex justify-between"><span className="text-ink-muted">P95 latency target</span><span className="mono">3000 ms</span></div>
            </div>
            <p className="mt-2 flex items-start gap-1.5 text-[10.5px] text-ink-faint">
              <Info size={11} className="mt-0.5 shrink-0" />
              Judge-based faithfulness is not reported unless an LLM provider and Ragas run have produced
              scores. Deterministic retrieval metrics are always reported.
            </p>
          </Panel>
        </div>

        <div className="space-y-4">
          <Panel className="overflow-hidden">
            <div className="border-b border-hairline px-4 py-2.5">
              <p className="text-sm font-semibold">Experiment history</p>
              <p className="text-[11.5px] leading-relaxed text-ink-faint">
                Every row is a persisted execution with its own timestamp and executor. Seeded
                demonstration history can be archived from the Developer Lab; empty history means
                nothing has been executed in this environment yet.
              </p>
            </div>
            {runs.isLoading ? (
              <Loading />
            ) : (runs.data?.items ?? []).length === 0 ? (
              <EmptyState
                icon={ShieldCheck}
                title="No experiments yet"
                description="Run a dataset to produce a measured result. Nothing is fabricated for display."
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[560px] text-left text-[12px]">
                  <thead className="text-ink-faint">
                    <tr className="border-b border-hairline">
                      <th className="px-3 py-2 font-medium">Type</th>
                      <th className="px-3 py-2 font-medium">Gate</th>
                      <th className="px-3 py-2 font-medium">Evidence</th>
                      <th className="px-3 py-2 font-medium">Recall@5</th>
                      <th className="px-3 py-2 font-medium">MRR</th>
                      <th className="px-3 py-2 font-medium">Cases</th>
                      <th className="px-3 py-2 font-medium">Finished</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(runs.data?.items ?? []).map((run) => (
                      <tr
                        key={run.id}
                        onClick={() => setSelectedRun(run)}
                        className="row-hover cursor-pointer border-b border-hairline/60 last:border-0"
                      >
                        <td className="px-3 py-2 font-medium text-ink">{run.run_type}</td>
                        <td className="px-3 py-2">
                          <Badge tone={statusTone(run.gate_status)}>{run.gate_status}</Badge>
                        </td>
                        <td className="px-3 py-2">
                          <Badge tone={run.evidence_kind === "EXECUTED" ? "success" : "warning"}>
                            {run.evidence_kind ?? "UNATTRIBUTED"}
                          </Badge>
                          {run.executed_by_email && (
                            <p className="mt-0.5 max-w-[150px] truncate text-[10px] text-ink-faint">
                              {run.executed_by_email}
                            </p>
                          )}
                        </td>
                        <td className="px-3 py-2 mono">{metric(run, "recall_at_k")}</td>
                        <td className="px-3 py-2 mono">{metric(run, "mrr")}</td>
                        <td className="px-3 py-2 mono">
                          {String(run.metrics.total_cases ?? run.metrics.evaluated_cases ?? "—")}
                        </td>
                        <td className="px-3 py-2 text-ink-faint">{formatDate(run.finished_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>

          {selectedRun && (
            <Panel className="p-4">
              <div className="flex items-center justify-between">
                <div>
                  <p className="text-sm font-semibold">{selectedRun.run_type} run</p>
                  <p className="mono mt-0.5 text-[10.5px] text-ink-faint">{selectedRun.id}</p>
                </div>
                <Badge tone={statusTone(selectedRun.gate_status)}>{selectedRun.gate_status}</Badge>
              </div>
              <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3">
                {Object.entries(selectedRun.metrics)
                  .filter(([, value]) => typeof value === "number" || typeof value === "string")
                  .slice(0, 12)
                  .map(([key, value]) => (
                    <div key={key} className="rounded-control border border-hairline bg-abyss/40 p-2">
                      <p className="label truncate">{key.replaceAll("_", " ")}</p>
                      <p className="mt-0.5 text-[13px] font-semibold text-ink">
                        {typeof value === "number"
                          ? Number.isInteger(value)
                            ? value
                            : value.toFixed(3)
                          : String(value)}
                      </p>
                    </div>
                  ))}
              </div>
              <p className="mt-3 text-[11px] text-ink-faint">
                {String(selectedRun.metrics.caveat ?? "See run configuration for dataset provenance.")}
              </p>

              <div className="mt-4">
                <p className="label mb-1.5">Case results</p>
                {results.isLoading ? (
                  <Loading />
                ) : (
                  <div className="max-h-[240px] overflow-y-auto">
                    <table className="w-full text-left text-[11.5px]">
                      <thead className="text-ink-faint">
                        <tr className="border-b border-hairline">
                          <th className="py-1.5 font-medium">Case</th>
                          <th className="py-1.5 font-medium">Result</th>
                          <th className="py-1.5 font-medium">Latency</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(results.data?.items ?? []).map((result) => (
                          <tr key={result.id} className="border-b border-hairline/50">
                            <td className="py-1.5 mono text-ink-muted">{result.case_ref}</td>
                            <td className="py-1.5">
                              <Badge tone={result.passed ? "success" : "danger"}>
                                {result.passed ? "pass" : "fail"}
                              </Badge>
                            </td>
                            <td className="py-1.5 text-ink-faint">
                              {result.latency_ms !== null ? `${result.latency_ms} ms` : "—"}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </Panel>
          )}

          <div className="grid grid-cols-3 gap-3">
            <Stat
              label="Security cases"
              value={datasets.data?.find((dataset) => dataset.kind === "SECURITY")?.case_count ?? "—"}
              note="Supplied starter labels"
            />
            <Stat
              label="Silver cases"
              value={datasets.data?.filter((dataset) => dataset.kind === "SILVER").reduce((sum, dataset) => sum + dataset.case_count, 0) ?? "—"}
              note="Machine generated"
            />
            <Stat
              label="Runs recorded"
              value={runs.data?.total ?? "—"}
              note="Persisted experiments"
            />
          </div>
        </div>
      </div>

      {can("tenant.manage") && (
        <Panel className="p-4">
          <p className="mb-1 text-sm font-semibold">Prompt versions (rag_system)</p>
          <p className="mb-3 text-[11.5px] text-ink-faint">
            Immutable history. V1 is the original prompt (archived for comparison); V2 is the candidate
            with organizational knowledge boundaries. Activation and rollback are recorded with the
            acting administrator and timestamp.
          </p>
          {promptVersions.isLoading ? (
            <Loading />
          ) : (promptVersions.data ?? []).length === 0 ? (
            <EmptyState icon={FlaskConical} title="No prompt versions" description="Seed the dataset to install defaults." />
          ) : (
            <>
              <ul className="space-y-2">
                {(promptVersions.data ?? []).map((version) => (
                  <li key={version.id} className="rounded-control border border-hairline p-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <span className="text-[12.5px] font-medium text-ink">{version.version}</span>
                        <Badge tone={version.is_active ? "success" : version.status === "CANDIDATE" ? "warning" : "neutral"}>
                          {version.status}
                        </Badge>
                        {version.is_active && <Badge tone="info">ACTIVE</Badge>}
                      </div>
                      <div className="flex items-center gap-1.5">
                        <button
                          className="btn btn-ghost px-2 py-1 text-[11px]"
                          onClick={() => setExpandedPrompt(expandedPrompt === version.id ? null : version.id)}
                        >
                          {expandedPrompt === version.id ? "Hide" : "Preview"}
                        </button>
                        {!version.is_active && (
                          <button
                            className="btn btn-secondary px-2 py-1 text-[11px]"
                            onClick={() => activatePrompt.mutate(version.id)}
                            disabled={activatePrompt.isPending}
                          >
                            Activate
                          </button>
                        )}
                        {version.is_active && (promptVersions.data ?? []).some((v) => v.id !== version.id) && (
                          <span className="text-[10.5px] text-ink-faint">active</span>
                        )}
                      </div>
                    </div>
                    <p className="mt-1 text-[10.5px] text-ink-faint">
                      {version.notes ?? "—"} · {version.content_hash?.slice(0, 12)} · {formatDate(version.created_at)}
                      {version.author ? ` · ${version.author}` : ""}
                    </p>
                    {expandedPrompt === version.id && (
                      <pre className="mt-2 max-h-64 overflow-auto rounded-control border border-hairline bg-abyss/40 p-2 text-[10.5px] leading-relaxed text-ink-muted whitespace-pre-wrap">
                        {version.template}
                      </pre>
                    )}
                  </li>
                ))}
              </ul>

              <div className="mt-4 grid gap-2 sm:grid-cols-[1fr_1fr_auto]">
                <select
                  className="field text-[12px]"
                  value={promptLeft ?? ""}
                  onChange={(e) => setPromptLeft(e.target.value || null)}
                  aria-label="Left version"
                >
                  <option value="">Left version…</option>
                  {(promptVersions.data ?? []).map((v) => (
                    <option key={v.id} value={v.id}>{v.version}</option>
                  ))}
                </select>
                <select
                  className="field text-[12px]"
                  value={promptRight ?? ""}
                  onChange={(e) => setPromptRight(e.target.value || null)}
                  aria-label="Right version"
                >
                  <option value="">Right version…</option>
                  {(promptVersions.data ?? []).map((v) => (
                    <option key={v.id} value={v.id}>{v.version}</option>
                  ))}
                </select>
                <button
                  className="btn btn-secondary"
                  disabled={!promptLeft || !promptRight || promptLeft === promptRight}
                  onClick={() => {
                    if (!promptLeft || !promptRight) return;
                    const a = promptVersions.data?.find((v) => v.id === promptLeft);
                    const b = promptVersions.data?.find((v) => v.id === promptRight);
                    if (!a || !b) return;
                    alert(
                      a.template === b.template
                        ? "The two versions are identical."
                        : `Versions differ.\nLeft hash: ${a.content_hash}\nRight hash: ${b.content_hash}`,
                    );
                  }}
                >
                  Compare
                </button>
              </div>
              <p className="mt-2 text-[10.5px] text-ink-faint">
                Roll back by activating an older version. Comparison of full text is available via the
                /prompts/versions/compare endpoint.
              </p>
            </>
          )}
        </Panel>
      )}

    </div>
  );
}
