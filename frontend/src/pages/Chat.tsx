import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowUp,
  Copy,
  FileText,
  Loader2,
  MessageSquarePlus,
  PanelRightClose,
  PanelRightOpen,
  Search,
  ShieldCheck,
  Square,
  Trash2,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  ApiFailure,
  api,
  downloadDocument,
  streamChat,
  type Citation,
  type Conversation,
  type Message,
  type StreamDone,
  type StreamMeta,
} from "../lib/api";
import { useAuth } from "../lib/auth";
import {
  Badge,
  ErrorBanner,
  InfoBanner,
  Loading,
  Modal,
  Panel,
  formatDate,
} from "../components/ui";

type ConversationDetail = Conversation & { messages: Message[] };

export function ChatPage() {
  const { activeTenant } = useAuth();
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [streamText, setStreamText] = useState("");
  const [meta, setMeta] = useState<StreamMeta | null>(null);
  const [done, setDone] = useState<StreamDone | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [lastPrompt, setLastPrompt] = useState<string | null>(null);
  const [showContext, setShowContext] = useState(true);
  const [citationPreview, setCitationPreview] = useState<Citation | null>(null);
  const [copyState, setCopyState] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const composerRef = useRef<HTMLTextAreaElement>(null);

  const conversations = useQuery({
    queryKey: ["conversations", activeTenant?.id, search],
    queryFn: () =>
      api.get<Conversation[]>(
        `/chat/conversations${search ? `?search=${encodeURIComponent(search)}` : ""}`,
      ),
  });

  const detail = useQuery({
    queryKey: ["conversation", selectedId],
    queryFn: () => api.get<ConversationDetail>(`/chat/conversations/${selectedId}`),
    enabled: Boolean(selectedId),
  });

  const createConversation = useMutation({
    mutationFn: () => api.post<Conversation>("/chat/conversations", {}),
    onSuccess: (conversation) => {
      setSelectedId(conversation.id);
      setMeta(null);
      setDone(null);
      setError(null);
      setStreamText("");
      void queryClient.invalidateQueries({ queryKey: ["conversations"] });
    },
  });

  const removeConversation = useMutation({
    mutationFn: (id: string) => api.delete(`/chat/conversations/${id}`),
    onSuccess: () => {
      setSelectedId(null);
      void queryClient.invalidateQueries({ queryKey: ["conversations"] });
    },
  });

  const retryMetadata = useQuery({
    queryKey: ["citations", done?.assistant_message_id],
    queryFn: () => api.get<Citation[]>(`/chat/messages/${done?.assistant_message_id}/citations`),
    enabled: Boolean(done?.assistant_message_id),
  });

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, [detail.data?.messages.length, streamText, streaming]);

  const messages = detail.data?.messages ?? [];
  const organizationName = activeTenant?.name ?? "your organization";
  const showWelcome =
    !detail.isLoading &&
    !detail.isError &&
    !streaming &&
    !streamText &&
    !error &&
    messages.length === 0;

  // The streamed text and the persisted assistant message are the same answer, so hide
  // the streamed copy once the conversation query has the stored message back.
  const streamedMessageId = done?.assistant_message_id ?? meta?.assistant_message_id ?? null;
  const showStreamedAnswer =
    Boolean(streaming || streamText) &&
    !(streamedMessageId && messages.some((message) => message.id === streamedMessageId));

  const send = async (contentOverride?: string) => {
    const content = (contentOverride ?? draft).trim();
    if (!content || streaming) return;
    let conversationId = selectedId;
    setError(null);
    setLastPrompt(content);
    setDone(null);
    setMeta(null);
    setStreamText("");
    setDraft("");

    try {
      if (!conversationId) {
        const conversation = await api.post<Conversation>("/chat/conversations", {});
        conversationId = conversation.id;
        setSelectedId(conversation.id);
        void queryClient.invalidateQueries({ queryKey: ["conversations"] });
      }
      setStreaming(true);
      const controller = new AbortController();
      abortRef.current = controller;
      await streamChat(
        conversationId,
        content,
        {
          onMeta: (payload) => setMeta(payload),
          onToken: (text) => setStreamText((previous) => previous + text),
          onDone: (payload) => setDone(payload),
          onError: (code, message) => setError(`${message} (${code})`),
        },
        controller.signal,
      );
    } catch (err) {
      if (err instanceof ApiFailure) {
        setError(
          err.error.code === "llm_not_configured"
            ? "No LLM provider is configured. Set LLM_PROVIDER=ollama or openai_compatible on the backend, then retry."
            : err.error.message,
        );
      } else if ((err as Error).name !== "AbortError") {
        setError("The response stream ended unexpectedly.");
      }
    } finally {
      setStreaming(false);
      abortRef.current = null;
      void queryClient.invalidateQueries({ queryKey: ["conversation", conversationId] });
      void queryClient.invalidateQueries({ queryKey: ["conversations"] });
    }
  };

  const stop = () => {
    abortRef.current?.abort();
    setStreaming(false);
  };

  const citations: Citation[] = useMemo(() => {
    if (retryMetadata.data && done) return retryMetadata.data;
    return (meta?.citations ?? []).map((citation) => ({
      id: citation.chunk_id,
      document_id: citation.document_id,
      chunk_id: citation.chunk_id,
      title: citation.title,
      file_name: null,
      classification: citation.classification,
      document_version: 1,
      similarity: citation.similarity,
      quote: null,
      accessible: true,
      denied_reason: null,
    }));
  }, [done, meta, retryMetadata.data]);

  const openSource = async (documentId: string) => {
    try {
      const blob = await downloadDocument(documentId);
      const url = URL.createObjectURL(blob);
      window.open(url, "_blank", "noopener,noreferrer");
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (err) {
      setError(
        err instanceof ApiFailure
          ? `Source unavailable: ${err.error.message}`
          : "Source could not be opened.",
      );
    }
  };

  const copy = async (text: string, id: string) => {
    await navigator.clipboard.writeText(text);
    setCopyState(id);
    setTimeout(() => setCopyState(null), 1500);
  };

  return (
    <div className="grid h-[calc(100vh-104px)] min-h-[560px] grid-cols-1 gap-4 lg:grid-cols-[240px_minmax(0,1fr)]">
      {/* Conversations */}
      <Panel className="hidden min-h-0 flex-col overflow-hidden lg:flex">
        <div className="border-b border-hairline p-3">
          <button
            className="btn btn-secondary w-full"
            onClick={() => createConversation.mutate()}
            disabled={createConversation.isPending}
          >
            <MessageSquarePlus size={14} /> New conversation
          </button>
          <div className="relative mt-2">
            <Search size={13} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-faint" />
            <input
              className="field py-1.5 pl-7 text-[12px]"
              placeholder="Search"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              aria-label="Search conversations"
            />
          </div>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto p-2">
          {conversations.isLoading ? (
            <Loading />
          ) : conversations.data && conversations.data.length > 0 ? (
            <ul className="space-y-1">
              {conversations.data.map((conversation) => (
                <li key={conversation.id}>
                  <button
                    onClick={() => {
                      setSelectedId(conversation.id);
                      setMeta(null);
                      setDone(null);
                      setStreamText("");
                      setError(null);
                    }}
                    className={`group flex w-full items-start gap-2 rounded-control px-2.5 py-2 text-left transition-colors ${
                      selectedId === conversation.id
                        ? "bg-accent/[0.08] text-ink"
                        : "text-ink-muted hover:bg-white/[0.04]"
                    }`}
                  >
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-[12px] font-medium">{conversation.title}</p>
                      <p className="mt-0.5 truncate text-[10.5px] text-ink-faint">
                        {conversation.message_count} messages · {formatDate(conversation.updated_at)}
                      </p>
                    </div>
                    <span
                      role="button"
                      tabIndex={0}
                      aria-label="Delete conversation"
                      onClick={(event) => {
                        event.stopPropagation();
                        removeConversation.mutate(conversation.id);
                      }}
                      onKeyDown={(event) => {
                        if (event.key === "Enter") {
                          event.stopPropagation();
                          removeConversation.mutate(conversation.id);
                        }
                      }}
                      className="rounded p-1 opacity-0 transition-opacity hover:bg-danger/20 hover:text-danger group-hover:opacity-100"
                    >
                      <Trash2 size={12} />
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="px-2 py-6 text-center text-[11.5px] text-ink-faint">
              No conversations yet.
            </p>
          )}
        </div>
      </Panel>

      {/* Messages */}
      <Panel className="flex min-h-0 flex-col overflow-hidden">
        <div className="flex items-center gap-3 border-b border-hairline px-4 py-2.5">
          <div className="min-w-0">
            <p className="truncate text-[13px] font-semibold">
              {detail.data?.title ??
                (activeTenant ? `${activeTenant.name} workspace` : "AI knowledge workspace")}
            </p>
            <p className="text-[11px] text-ink-faint">
              {meta
                ? `${meta.retrieval.chunk_count} authorized chunks · ${meta.retrieval.denied_count} denied candidates · ${meta.retrieval.duration_ms} ms retrieval`
                : `Answers are grounded only in documents from ${organizationName} that you are authorized to read.`}
            </p>
          </div>
          <div className="ml-auto flex items-center gap-2">
            {meta && (
              <Badge tone={meta.is_llm ? "success" : "warning"}>
                {meta.is_llm ? meta.provider : "extractive dev provider"}
              </Badge>
            )}
            <button
              className="btn btn-ghost p-1.5"
              onClick={() => setShowContext((value) => !value)}
              aria-label={showContext ? "Hide retrieval panel" : "Show retrieval panel"}
            >
              {showContext ? <PanelRightClose size={15} /> : <PanelRightOpen size={15} />}
            </button>
          </div>
        </div>

        {meta && !meta.is_llm && (
          <div className="border-b border-hairline px-4 py-2">
            <InfoBanner>
              This environment is running the deterministic <strong>extractive</strong> development
              provider: answers quote authorized passages and are not model-generated. Configure an
              LLM for production answers.
            </InfoBanner>
          </div>
        )}
        {meta?.retrieval.sufficient && /couldn't find this information/i.test(streamText) && (
          <div className="border-b border-hairline px-4 py-2">
            <ErrorBanner message="Evidence available, but the generated answer did not use the supporting context." />
          </div>
        )}

        <div className={`grid min-h-0 flex-1 ${showContext ? "lg:grid-cols-[minmax(0,1fr)_290px]" : "grid-cols-1"}`}>
          <div className="flex min-h-0 flex-col">
            <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
              {showWelcome ? (
                <WelcomeScreen organizationName={organizationName} />
              ) : (
                <div className="space-y-5">
                  {detail.isLoading && <Loading label="Loading messages" />}
                  {messages.map((message) => (
                    <MessageBubble
                      key={message.id}
                      message={message}
                      onCopy={() => copy(message.content, message.id)}
                      copied={copyState === message.id}
                    />
                  ))}
                  {showStreamedAnswer && (
                    <div className="flex gap-3">
                      <div className="mt-0.5 grid h-7 w-7 shrink-0 place-items-center rounded-md border border-accent/25 bg-accent/[0.08]">
                        <ShieldCheck size={13} className="text-accent" />
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="prose-invert max-w-none text-[13.5px] leading-relaxed text-ink [&_p]:mb-2 [&_li]:ml-4 [&_li]:list-disc">
                          {streamText ? (
                            <ReactMarkdown remarkPlugins={[remarkGfm]}>{streamText}</ReactMarkdown>
                          ) : (
                            <p className="flex items-center gap-2 text-ink-muted">
                              <Loader2 size={13} className="animate-spin" /> Authorizing context and
                              generating…
                            </p>
                          )}
                        </div>
                      </div>
                    </div>
                  )}
                  {error && (
                    <div className="space-y-2">
                      <ErrorBanner message={error} />
                      {lastPrompt && (
                        <button className="btn btn-secondary" onClick={() => void send(lastPrompt)}>
                          Retry request
                        </button>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>

            <div className="border-t border-hairline p-3">
              <div className="flex items-end gap-2">
                <textarea
                  ref={composerRef}
                  className="field max-h-32 min-h-[42px] resize-y"
                  rows={1}
                  placeholder={
                    activeTenant
                      ? `Ask about a ${activeTenant.name} policy, process or document…`
                      : "Ask about a policy, process or document…"
                  }
                  value={draft}
                  onChange={(event) => setDraft(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" && !event.shiftKey) {
                      event.preventDefault();
                      void send();
                    }
                  }}
                  aria-label="Message"
                />
                {streaming ? (
                  <button className="btn btn-secondary" onClick={stop} aria-label="Stop generation">
                    <Square size={13} />
                  </button>
                ) : (
                  <button
                    className="btn btn-primary px-3"
                    onClick={() => void send()}
                    disabled={!draft.trim()}
                    aria-label="Send message"
                  >
                    <ArrowUp size={15} />
                  </button>
                )}
              </div>
              <p className="mt-1.5 text-[10.5px] text-ink-faint">
                Enter to send · Shift+Enter for a new line. Answers cite only documents you may read.
              </p>
            </div>
          </div>

          {showContext && (
            <aside className="hidden min-h-0 flex-col border-l border-hairline lg:flex">
              <div className="border-b border-hairline px-3 py-2.5">
                <p className="label">Retrieval context</p>
              </div>
              <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-3">
                {meta ? (
                  <>
                    <div className="space-y-1.5 rounded-control border border-hairline bg-abyss/40 p-2.5 text-[11px]">
                      {meta.retrieval.named_document_requested && (
                        <>
                          <Row label="Requested" value={meta.retrieval.named_document_title ?? "unresolved"} />
                          <Row
                            label="Resolved ID"
                            value={meta.retrieval.named_document_id?.slice(0, 8) ?? "—"}
                            mono
                          />
                          <Row
                            label="Resolution"
                            value={
                              meta.retrieval.named_document_ambiguous
                                ? "ambiguous"
                                : meta.retrieval.named_document_resolved
                                  ? "resolved"
                                  : "not found"
                            }
                          />
                          <Row
                            label="Authorized"
                            value={meta.retrieval.named_document_authorized ? "yes" : "no"}
                            danger={!meta.retrieval.named_document_authorized}
                          />
                        </>
                      )}
                      <Row label="Candidates" value={String(meta.retrieval.candidate_count)} />
                      <Row label="Authorized" value={String(meta.retrieval.chunk_count)} />
                      <Row label="Relevant" value={String(meta.retrieval.relevant_count ?? meta.retrieval.chunk_count)} />
                      <Row label="Context-selected" value={String(meta.retrieval.context_selected ?? meta.retrieval.chunk_count)} />
                      <Row label="Cited" value={String(citations.length)} />
                      <Row label="Denied" value={String(meta.retrieval.denied_count)} danger={meta.retrieval.denied_count > 0} />
                      <Row label="Sufficient" value={meta.retrieval.sufficient === undefined ? "—" : meta.retrieval.sufficient ? "yes" : "no"} />
                      <Row label="Status" value={meta.retrieval.status ?? "—"} />
                      <Row label="Retrieval" value={`${meta.retrieval.duration_ms} ms`} />
                      <Row label="Policy" value={meta.retrieval.policy_version.slice(0, 22)} mono />
                      <Row label="Prompt" value={meta.prompt_version} mono />
                    </div>
                    <div>
                      <p className="label mb-1.5">Citations</p>
                      {citations.length === 0 ? (
                        <p className="text-[11.5px] text-ink-faint">
                          No authorized sources were relevant to this question.
                        </p>
                      ) : (
                        <ul className="space-y-2">
                          {citations.map((citation, index) => (
                            <li key={`${citation.document_id}-${index}`}>
                              <button
                                onClick={() => setCitationPreview(citation)}
                                className="w-full rounded-control border border-hairline bg-white/[0.02] p-2 text-left transition-colors hover:border-hairline-strong"
                              >
                                <div className="flex items-center justify-between gap-2">
                                  <span className="mono text-accent">[{index + 1}]</span>
                                  <Badge tone={citation.accessible ? "success" : "danger"}>
                                    {citation.accessible ? "authorized" : "revoked"}
                                  </Badge>
                                </div>
                                <p className="mt-1 line-clamp-2 text-[11.5px] font-medium text-ink">
                                  {citation.title}
                                </p>
                                <p className="mt-0.5 text-[10.5px] text-ink-faint">
                                  {citation.classification ?? "—"}
                                  {typeof citation.similarity === "number" &&
                                    ` · ${(citation.similarity * 100).toFixed(0)}% match`}
                                </p>
                              </button>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  </>
                ) : (
                  <p className="text-[11.5px] leading-relaxed text-ink-faint">
                    Retrieval metrics appear here after the first answer. Only authorized chunk
                    identifiers and counts are shown.
                  </p>
                )}
              </div>
            </aside>
          )}
        </div>
      </Panel>

      <Modal
        open={Boolean(citationPreview)}
        onClose={() => setCitationPreview(null)}
        title={citationPreview?.title ?? "Source"}
        description={`Classification ${citationPreview?.classification ?? "unknown"} · document v${citationPreview?.document_version ?? 1}`}
        footer={
          citationPreview ? (
            <>
              <button className="btn btn-secondary" onClick={() => setCitationPreview(null)}>
                Close
              </button>
              <button
                className="btn btn-primary"
                disabled={!citationPreview.accessible}
                onClick={() => citationPreview && void openSource(citationPreview.document_id)}
              >
                <FileText size={13} /> Open source
              </button>
            </>
          ) : null
        }
      >
        {citationPreview && (
          <div className="space-y-3">
            {!citationPreview.accessible && (
              <ErrorBanner
                message={`Access to this source has been revoked (${citationPreview.denied_reason ?? "policy changed"}).`}
              />
            )}
            <div className="rounded-control border border-hairline bg-abyss/50 p-3 text-[12.5px] leading-relaxed text-ink-muted">
              {citationPreview.quote ?? "The cited passage is available in the source document."}
            </div>
            <p className="text-[11px] text-ink-faint">
              Opening a source re-runs authorization on the backend. A citation stored in an older
              conversation never preserves access that has since been revoked.
            </p>
          </div>
        )}
      </Modal>
    </div>
  );
}

function WelcomeScreen({ organizationName }: { organizationName: string }) {
  const opener = ["Hi,", "I'm", "your", "internal", "organization", "bot", "for"];
  const step = 90;

  return (
    <div className="flex h-full items-center justify-center px-3 py-8 sm:px-6">
      <div className="w-full max-w-xl">
        <h2 className="text-[19px] font-semibold leading-relaxed text-ink sm:text-[21px]">
          {opener.map((word, index) => (
            <span
              key={`${word}-${index}`}
              className="text-in inline-block"
              style={{ animationDelay: `${index * step}ms` }}
            >
              {word}&nbsp;
            </span>
          ))}
          <span
            className="text-in inline-block text-accent"
            style={{ animationDelay: `${opener.length * step}ms` }}
          >
            {organizationName}.
          </span>
        </h2>

        <p
          className="text-in mt-3 text-[13px] leading-relaxed text-ink-muted"
          style={{ animationDelay: `${(opener.length + 1) * step + 140}ms` }}
        >
          I can answer questions using {organizationName}&apos;s internal documents, scoped to what
          your identity, roles and permissions allow. How can I help you today?
        </p>
      </div>
    </div>
  );
}

function Row({
  label,
  value,
  danger,
  mono,
}: {
  label: string;
  value: string;
  danger?: boolean;
  mono?: boolean;
}) {
  return (
    <div className="flex items-center justify-between gap-2">
      <span className="text-ink-faint">{label}</span>
      <span className={`${mono ? "mono" : ""} ${danger ? "text-danger" : "text-ink"}`}>{value}</span>
    </div>
  );
}

function MessageBubble({
  message,
  onCopy,
  copied,
}: {
  message: Message;
  onCopy: () => void;
  copied: boolean;
}) {
  const isUser = message.role === "USER";
  if (isUser) {
    return (
      <div className="flex justify-end">
        <div className="max-w-[85%] rounded-xl rounded-br-sm border border-hairline-strong bg-surface-2 px-3.5 py-2.5 text-[13px] leading-relaxed text-ink whitespace-pre-wrap">
          {message.content}
        </div>
      </div>
    );
  }
  return (
    <div className="group flex gap-3">
      <div className="mt-0.5 grid h-7 w-7 shrink-0 place-items-center rounded-md border border-accent/25 bg-accent/[0.08]">
        <ShieldCheck size={13} className="text-accent" />
      </div>
      <div className="min-w-0 flex-1">
        <div className="prose-invert max-w-none text-[13.5px] leading-relaxed text-ink [&_a]:text-accent [&_code]:rounded [&_code]:bg-white/5 [&_code]:px-1 [&_code]:py-0.5 [&_code]:text-[12px] [&_h1]:mb-2 [&_h1]:text-lg [&_h2]:mb-2 [&_h2]:text-base [&_h3]:mb-1 [&_h3]:text-sm [&_li]:ml-4 [&_li]:list-disc [&_ol_li]:list-decimal [&_p]:mb-2 [&_pre]:overflow-x-auto [&_pre]:rounded-control [&_pre]:border [&_pre]:border-hairline [&_pre]:bg-abyss [&_pre]:p-3 [&_strong]:text-ink [&_table]:my-2 [&_table]:w-full [&_td]:border [&_td]:border-hairline [&_td]:px-2 [&_td]:py-1 [&_th]:border [&_th]:border-hairline [&_th]:px-2 [&_th]:py-1">
          {message.content ? (
            <ReactMarkdown remarkPlugins={[remarkGfm]}>{message.content}</ReactMarkdown>
          ) : (
            <span className="text-ink-faint">No answer was generated.</span>
          )}
        </div>
        <div className="mt-1 flex flex-wrap items-center gap-2 text-[10.5px] text-ink-faint">
          {message.status === "FAILED" && (
            <Badge tone="danger">
              <AlertTriangle size={10} /> failed{message.error_code ? ` · ${message.error_code}` : ""}
            </Badge>
          )}
          {message.provider && (
            <span className="mono">
              {message.provider} · {message.model}
            </span>
          )}
          {message.latency_ms !== null && <span>{message.latency_ms} ms</span>}
          {message.prompt_version && <span className="mono">prompt {message.prompt_version}</span>}
          <button
            onClick={onCopy}
            className="ml-auto flex items-center gap-1 rounded px-1.5 py-0.5 opacity-0 transition-opacity hover:bg-white/5 hover:text-ink group-hover:opacity-100"
          >
            <Copy size={11} /> {copied ? "Copied" : "Copy"}
          </button>
        </div>
      </div>
    </div>
  );
}
