import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BookOpen,
  Download,
  FilePlus2,
  Filter,
  RefreshCw,
  Search,
  ShieldCheck,
  Trash2,
  UploadCloud,
} from "lucide-react";
import { useMemo, useRef, useState } from "react";
import {
  ApiFailure,
  api,
  downloadDocument,
  type DocumentDetail,
  type DocumentSummary,
  type Paged,
} from "../lib/api";
import { useAuth } from "../lib/auth";
import {
  Badge,
  EmptyState,
  ErrorBanner,
  Field,
  Loading,
  Modal,
  PageHeader,
  Pagination,
  Panel,
  formatBytes,
  formatDate,
  statusTone,
} from "../components/ui";

type Job = {
  id: string;
  document_id: string;
  status: string;
  stage: string;
  chunk_count: number;
  error_code: string | null;
  error_message: string | null;
  created_at: string;
  metrics: Record<string, unknown>;
};

type Chunk = {
  id: string;
  chunk_index: number;
  section_title: string | null;
  token_count: number;
  classification: string;
  content: string;
  has_embedding: boolean;
  embedding_model: string | null;
};

const CLASSIFICATIONS = ["PUBLIC_INTERNAL", "INTERNAL", "CONFIDENTIAL", "RESTRICTED", "SECRET"];
const ROLES = [
  "EMPLOYEE",
  "MANAGER",
  "HR",
  "FINANCE",
  "ENGINEERING",
  "OPERATIONS",
  "COMPLIANCE",
  "LEGAL",
  "EXECUTIVE",
  "TENANT_ADMIN",
];

export function KnowledgePage() {
  const { can, activeTenant } = useAuth();
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [classification, setClassification] = useState("");
  const [indexStatus, setIndexStatus] = useState("");
  const [offset, setOffset] = useState(0);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [selected, setSelected] = useState<DocumentSummary | null>(null);
  const [tab, setTab] = useState<"overview" | "chunks" | "versions">("overview");
  const [error, setError] = useState<string | null>(null);
  const limit = 20;

  const query = new URLSearchParams({ limit: String(limit), offset: String(offset) });
  if (search) query.set("search", search);
  if (classification) query.set("classification", classification);
  if (indexStatus) query.set("index_status", indexStatus);

  const documents = useQuery({
    queryKey: ["documents", activeTenant?.id, query.toString()],
    queryFn: () => api.get<Paged<DocumentSummary>>(`/documents?${query.toString()}`),
  });

  const detail = useQuery({
    queryKey: ["document", selected?.id],
    queryFn: () => api.get<DocumentDetail>(`/documents/${selected?.id}`),
    enabled: Boolean(selected),
  });

  const chunks = useQuery({
    queryKey: ["chunks", selected?.id],
    queryFn: () => api.get<Paged<Chunk>>(`/documents/${selected?.id}/chunks?limit=25`),
    enabled: Boolean(selected) && tab === "chunks",
  });

  const versions = useQuery({
    queryKey: ["versions", selected?.id],
    queryFn: () =>
      api.get<Array<{ id: string; version: number; checksum_sha256: string; size_bytes: number; change_note: string | null; created_at: string }>>(
        `/documents/${selected?.id}/versions`,
      ),
    enabled: Boolean(selected) && tab === "versions",
  });

  const archive = useMutation({
    mutationFn: (id: string) => api.delete(`/documents/${id}`),
    onSuccess: () => {
      setSelected(null);
      void queryClient.invalidateQueries({ queryKey: ["documents"] });
    },
    onError: (err) =>
      setError(err instanceof ApiFailure ? err.error.message : "Archive failed."),
  });

  const reindex = useMutation({
    mutationFn: (id: string) => api.post<Job>(`/documents/${id}/reindex`),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["documents"] });
      void queryClient.invalidateQueries({ queryKey: ["document"] });
    },
    onError: (err) =>
      setError(err instanceof ApiFailure ? err.error.message : "Reindex failed."),
  });

  const items = documents.data?.items ?? [];
  const totals = useMemo(
    () => ({
      documents: documents.data?.total ?? 0,
      chunks: items.reduce((sum, item) => sum + item.chunk_count, 0),
    }),
    [documents.data?.total, items],
  );

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Knowledge base"
        title="Documents & ingestion"
        description="Uploads are staged, parsed, chunked and embedded before becoming retrievable. Every chunk carries its tenant, classification and policy reference."
        actions={
          can("documents.upload") && (
            <button className="btn btn-primary" onClick={() => setUploadOpen(true)}>
              <FilePlus2 size={14} /> Upload document
            </button>
          )
        }
      />

      {error && <ErrorBanner message={error} />}

      <Panel className="flex flex-wrap items-center gap-2 p-3">
        <div className="relative min-w-[200px] flex-1">
          <Search size={13} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-faint" />
          <input
            className="field py-1.5 pl-7 text-[12.5px]"
            placeholder="Search title or file name"
            value={search}
            onChange={(event) => {
              setSearch(event.target.value);
              setOffset(0);
            }}
            aria-label="Search documents"
          />
        </div>
        <select
          className="field w-auto py-1.5 text-[12px]"
          value={classification}
          onChange={(event) => {
            setClassification(event.target.value);
            setOffset(0);
          }}
          aria-label="Filter classification"
        >
          <option value="">All classifications</option>
          {CLASSIFICATIONS.map((value) => (
            <option key={value} value={value}>
              {value}
            </option>
          ))}
        </select>
        <select
          className="field w-auto py-1.5 text-[12px]"
          value={indexStatus}
          onChange={(event) => {
            setIndexStatus(event.target.value);
            setOffset(0);
          }}
          aria-label="Filter ingestion status"
        >
          <option value="">All ingestion states</option>
          {["PENDING", "PROCESSING", "INDEXED", "FAILED"].map((value) => (
            <option key={value} value={value}>
              {value}
            </option>
          ))}
        </select>
        <Badge tone="neutral">
          <Filter size={10} /> {totals.documents} documents
        </Badge>
      </Panel>

      <Panel className="overflow-hidden">
        {documents.isLoading ? (
          <Loading label="Loading documents" />
        ) : documents.isError ? (
          <ErrorBanner message="Documents could not be loaded." />
        ) : items.length === 0 ? (
          <EmptyState
            icon={BookOpen}
            title="No documents yet"
            description="Upload a PDF, DOCX, Markdown, TXT or CSV file. It becomes searchable only after ingestion and policy validation succeed."
            action={
              can("documents.upload") ? (
                <button className="btn btn-primary" onClick={() => setUploadOpen(true)}>
                  <UploadCloud size={14} /> Upload
                </button>
              ) : undefined
            }
          />
        ) : (
          <>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[860px] text-left text-[12.5px]">
                <thead className="text-ink-faint">
                  <tr className="border-b border-hairline">
                    <th className="px-4 py-2.5 font-medium">Document</th>
                    <th className="px-3 py-2.5 font-medium">Classification</th>
                    <th className="px-3 py-2.5 font-medium">Department</th>
                    <th className="px-3 py-2.5 font-medium">Ingestion</th>
                    <th className="px-3 py-2.5 font-medium text-right">Chunks</th>
                    <th className="px-3 py-2.5 font-medium">Owner ref</th>
                    <th className="px-4 py-2.5 font-medium">Created</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((document) => (
                    <tr
                      key={document.id}
                      className="row-hover cursor-pointer border-b border-hairline/60 last:border-0"
                      onClick={() => {
                        setSelected(document);
                        setTab("overview");
                      }}
                    >
                      <td className="max-w-[340px] px-4 py-2.5">
                        <p className="truncate font-medium text-ink">{document.title}</p>
                        <p className="truncate text-[10.5px] text-ink-faint">
                          {document.file_name} · {formatBytes(document.size_bytes)}
                        </p>
                      </td>
                      <td className="px-3 py-2.5">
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
                      <td className="px-3 py-2.5 text-ink-muted">{document.department}</td>
                      <td className="px-3 py-2.5">
                        <Badge tone={statusTone(document.index_status)}>{document.index_status}</Badge>
                      </td>
                      <td className="px-3 py-2.5 text-right mono">{document.chunk_count}</td>
                      <td className="max-w-[150px] truncate px-3 py-2.5 mono text-ink-faint">
                        {document.external_ref ?? "—"}
                      </td>
                      <td className="px-4 py-2.5 text-ink-faint">{formatDate(document.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination
              total={documents.data?.total ?? 0}
              limit={limit}
              offset={offset}
              onChange={setOffset}
            />
          </>
        )}
      </Panel>

      <UploadModal
        open={uploadOpen}
        onClose={() => setUploadOpen(false)}
        onUploaded={() => {
          setUploadOpen(false);
          setOffset(0);
          void queryClient.invalidateQueries({ queryKey: ["documents"] });
        }}
      />

      <Modal
        open={Boolean(selected)}
        onClose={() => setSelected(null)}
        title={selected?.title ?? "Document"}
        description={
          selected
            ? `${selected.file_name} · v${selected.current_version} · ${selected.classification}`
            : undefined
        }
        wide
        footer={
          selected ? (
            <>
              <button
                className="btn btn-secondary"
                onClick={() => void downloadDocument(selected.id).then((blob) => window.open(URL.createObjectURL(blob), "_blank"))}
              >
                <Download size={13} /> Download
              </button>
              {can("documents.update") && (
                <button
                  className="btn btn-secondary"
                  onClick={() => reindex.mutate(selected.id)}
                  disabled={reindex.isPending}
                >
                  <RefreshCw size={13} className={reindex.isPending ? "animate-spin" : ""} /> Reindex
                </button>
              )}
              {can("documents.delete") && (
                <button
                  className="btn btn-danger"
                  onClick={() => {
                    if (window.confirm(`Archive "${selected.title}"? It will stop being retrievable.`)) {
                      archive.mutate(selected.id);
                    }
                  }}
                >
                  <Trash2 size={13} /> Archive
                </button>
              )}
            </>
          ) : null
        }
      >
        {selected && (
          <div className="space-y-4">
            <div className="flex gap-1 rounded-control border border-hairline bg-abyss/40 p-1">
              {(["overview", "chunks", "versions"] as const).map((value) => (
                <button
                  key={value}
                  onClick={() => setTab(value)}
                  className={`flex-1 rounded-[6px] px-2 py-1.5 text-[11.5px] font-medium capitalize transition-colors ${
                    tab === value ? "bg-white/[0.06] text-ink" : "text-ink-faint hover:text-ink-muted"
                  }`}
                >
                  {value}
                </button>
              ))}
            </div>

            {tab === "overview" && (
              <div className="space-y-3">
                <div className="grid grid-cols-2 gap-2 text-[12px]">
                  <Info label="Document ID" value={selected.id} mono />
                  <Info
                    label="Checksum"
                    value={`${(detail.data?.checksum_sha256 ?? selected.id).slice(0, 16)}…`}
                    mono
                  />
                  <Info label="Department" value={selected.department} />
                  <Info label="Type" value={selected.document_type} />
                  <Info label="Chunks" value={String(selected.chunk_count)} />
                  <Info label="Ingested" value={formatDate(selected.updated_at)} />
                </div>
                {detail.data?.ingestion_job && (
                  <div className="rounded-control border border-hairline bg-abyss/40 p-3">
                    <p className="label mb-1.5">Latest ingestion job</p>
                    <div className="flex items-center gap-2 text-[12px]">
                      <Badge tone={statusTone(detail.data.ingestion_job.status)}>
                        {detail.data.ingestion_job.status}
                      </Badge>
                      <span className="text-ink-muted">{detail.data.ingestion_job.stage}</span>
                      {detail.data.ingestion_job.error_code && (
                        <span className="mono text-danger">{detail.data.ingestion_job.error_code}</span>
                      )}
                    </div>
                    {detail.data.ingestion_job.error_message && (
                      <p className="mt-1 text-[11.5px] text-ink-faint">
                        {detail.data.ingestion_job.error_message}
                      </p>
                    )}
                  </div>
                )}
                {detail.data?.access_policy && (
                  <div className="rounded-control border border-hairline bg-abyss/40 p-3">
                    <p className="label mb-1.5 flex items-center gap-1.5">
                      <ShieldCheck size={11} /> Access policy
                    </p>
                    <div className="space-y-1 text-[11.5px]">
                      <div className="flex flex-wrap gap-1">
                        {detail.data.access_policy.allowed_roles.map((role) => (
                          <Badge key={role} tone="accent">
                            {role}
                          </Badge>
                        ))}
                      </div>
                      <p className="mono text-ink-faint">
                        {detail.data.access_policy.policy_version} · explicit grant:{" "}
                        {String(detail.data.access_policy.requires_explicit_grant)}
                      </p>
                      <p className="text-ink-faint">
                        {detail.data.access_policy.allowed_user_count} named user(s) ·{" "}
                        {detail.data.access_policy.denied_user_count} denied
                      </p>
                    </div>
                  </div>
                )}
              </div>
            )}

            {tab === "chunks" &&
              (chunks.isLoading ? (
                <Loading />
              ) : (
                <div className="max-h-[46vh] space-y-2 overflow-y-auto pr-1">
                  {(chunks.data?.items ?? []).map((chunk) => (
                    <div key={chunk.id} className="rounded-control border border-hairline bg-abyss/50 p-2.5">
                      <div className="mb-1 flex items-center justify-between text-[10.5px] text-ink-faint">
                        <span className="mono">
                          #{chunk.chunk_index} · {chunk.token_count} tokens
                          {chunk.section_title ? ` · ${chunk.section_title}` : ""}
                        </span>
                        <Badge tone={chunk.has_embedding ? "success" : "warning"}>
                          {chunk.has_embedding ? "embedded" : "no vector"}
                        </Badge>
                      </div>
                      <p className="line-clamp-4 whitespace-pre-wrap text-[11.5px] leading-relaxed text-ink-muted">
                        {chunk.content}
                      </p>
                    </div>
                  ))}
                </div>
              ))}

            {tab === "versions" &&
              (versions.isLoading ? (
                <Loading />
              ) : (
                <table className="w-full text-left text-[12px]">
                  <thead className="text-ink-faint">
                    <tr className="border-b border-hairline">
                      <th className="py-2 font-medium">Version</th>
                      <th className="py-2 font-medium">Size</th>
                      <th className="py-2 font-medium">Note</th>
                      <th className="py-2 font-medium">Created</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(versions.data ?? []).map((version) => (
                      <tr key={version.id} className="border-b border-hairline/60">
                        <td className="py-2 mono">v{version.version}</td>
                        <td className="py-2">{formatBytes(version.size_bytes)}</td>
                        <td className="py-2 text-ink-muted">{version.change_note ?? "—"}</td>
                        <td className="py-2 text-ink-faint">{formatDate(version.created_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ))}
          </div>
        )}
      </Modal>
    </div>
  );
}

function Info({ label, value, mono }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="rounded-control border border-hairline bg-abyss/40 p-2">
      <p className="label">{label}</p>
      <p className={`mt-1 truncate ${mono ? "mono" : ""} text-ink`}>{value}</p>
    </div>
  );
}

function UploadModal({
  open,
  onClose,
  onUploaded,
}: {
  open: boolean;
  onClose: () => void;
  onUploaded: () => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [department, setDepartment] = useState("Operations");
  const [classification, setClassification] = useState("INTERNAL");
  const [roles, setRoles] = useState<string[]>(["EMPLOYEE", "MANAGER", "TENANT_ADMIN"]);
  const [explicitGrant, setExplicitGrant] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [progress, setProgress] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const submit = async () => {
    if (!file) {
      setError("Choose a file to upload.");
      return;
    }
    setError(null);
    setProgress(true);
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("title", title || file.name.replace(/\.[^.]+$/, ""));
      form.append("department", department);
      form.append("classification", classification);
      form.append("requires_explicit_grant", String(explicitGrant));
      for (const role of roles) form.append("allowed_roles", role);
      await api.upload("/documents/upload", form);
      setFile(null);
      setTitle("");
      onUploaded();
    } catch (err) {
      setError(err instanceof ApiFailure ? err.error.message : "Upload failed.");
    } finally {
      setProgress(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Upload a document"
      description="Files are validated, stored in object storage, parsed, chunked and embedded. Retrieval is enabled only after the access policy is attached."
      footer={
        <>
          <button className="btn btn-secondary" onClick={onClose}>
            Cancel
          </button>
          <button className="btn btn-primary" onClick={() => void submit()} disabled={progress}>
            {progress ? "Ingesting…" : "Upload & ingest"}
          </button>
        </>
      }
    >
      <div className="space-y-3">
        {error && <ErrorBanner message={error} />}
        <div
          onDragOver={(event) => {
            event.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(event) => {
            event.preventDefault();
            setDragging(false);
            setFile(event.dataTransfer.files[0] ?? null);
          }}
          onClick={() => inputRef.current?.click()}
          className={`flex cursor-pointer flex-col items-center justify-center gap-2 rounded-control border border-dashed px-4 py-7 text-center transition-colors ${
            dragging ? "border-accent/60 bg-accent/[0.06]" : "border-hairline-strong bg-abyss/40"
          }`}
        >
          <UploadCloud size={20} className="text-accent" />
          <p className="text-[12.5px] text-ink">
            {file ? file.name : "Drop a PDF, DOCX, MD, TXT or CSV file here"}
          </p>
          <p className="text-[10.5px] text-ink-faint">
            {file ? formatBytes(file.size) : "Maximum 20 MB · validated by signature, not extension alone"}
          </p>
          <input
            ref={inputRef}
            type="file"
            className="hidden"
            accept=".pdf,.docx,.md,.markdown,.txt,.csv"
            onChange={(event) => setFile(event.target.files?.[0] ?? null)}
          />
        </div>

        <Field label="Title">
          <input className="field" value={title} onChange={(event) => setTitle(event.target.value)} placeholder="Document title" />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Department">
            <input className="field" value={department} onChange={(event) => setDepartment(event.target.value)} />
          </Field>
          <Field label="Classification">
            <select className="field" value={classification} onChange={(event) => setClassification(event.target.value)}>
              {CLASSIFICATIONS.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </Field>
        </div>
        <div>
          <p className="label mb-1.5">Allowed roles</p>
          <div className="flex flex-wrap gap-1.5">
            {ROLES.map((role) => {
              const active = roles.includes(role);
              return (
                <button
                  key={role}
                  onClick={() =>
                    setRoles((previous) =>
                      previous.includes(role) ? previous.filter((item) => item !== role) : [...previous, role],
                    )
                  }
                  className={`rounded-full border px-2.5 py-1 text-[10.5px] font-medium transition-colors ${
                    active
                      ? "border-accent/40 bg-accent/10 text-accent"
                      : "border-hairline text-ink-faint hover:text-ink-muted"
                  }`}
                  aria-pressed={active}
                >
                  {role}
                </button>
              );
            })}
          </div>
        </div>
        <label className="flex items-center gap-2 text-[12px] text-ink-muted">
          <input
            type="checkbox"
            checked={explicitGrant}
            onChange={(event) => setExplicitGrant(event.target.checked)}
            className="accent-[#46d9c7]"
          />
          Require an explicit named-user or group grant (roles alone will not grant access)
        </label>
      </div>
    </Modal>
  );
}
