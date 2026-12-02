import { AnimatePresence, motion } from "framer-motion";
import {
  AlertTriangle,
  ChevronLeft,
  ChevronRight,
  Loader2,
  X,
  type LucideIcon,
} from "lucide-react";
import { useEffect, type ReactNode } from "react";

export function Panel({
  children,
  className = "",
  quiet = false,
}: {
  children: ReactNode;
  className?: string;
  quiet?: boolean;
}) {
  return <div className={`${quiet ? "panel-quiet" : "panel"} ${className}`}>{children}</div>;
}

export function PageHeader({
  eyebrow,
  title,
  description,
  actions,
}: {
  eyebrow?: string;
  title: string;
  description?: string;
  actions?: ReactNode;
}) {
  return (
    <header className="flex flex-col gap-4 border-b border-hairline pb-5 md:flex-row md:items-end md:justify-between">
      <div className="min-w-0">
        {eyebrow && <p className="label mb-2">{eyebrow}</p>}
        <h1 className="text-[26px] font-semibold tracking-[-0.02em] text-ink md:text-[30px]">
          {title}
        </h1>
        {description && (
          <p className="mt-2 max-w-2xl text-[13px] leading-relaxed text-ink-muted">{description}</p>
        )}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  );
}

type Tone = "neutral" | "accent" | "success" | "warning" | "danger" | "info";

const toneClasses: Record<Tone, string> = {
  neutral: "bg-white/5 text-ink-muted border-hairline",
  accent: "bg-accent/10 text-accent border-accent/30",
  success: "bg-success/10 text-success border-success/30",
  warning: "bg-warning/10 text-warning border-warning/30",
  danger: "bg-danger/10 text-danger border-danger/30",
  info: "bg-info/10 text-info border-info/30",
};

export function Badge({
  children,
  tone = "neutral",
  className = "",
}: {
  children: ReactNode;
  tone?: Tone;
  className?: string;
}) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-[2px] text-[10.5px] font-semibold uppercase tracking-[0.06em] ${toneClasses[tone]} ${className}`}
    >
      {children}
    </span>
  );
}

export function decisionTone(decision: string): Tone {
  if (decision === "ALLOW") return "success";
  if (decision === "DENY") return "danger";
  return "neutral";
}

export function statusTone(status: string): Tone {
  switch (status) {
    case "ACTIVE":
    case "SUCCEEDED":
    case "INDEXED":
    case "COMPLETED":
    case "PASSED":
    case "up":
      return "success";
    case "RUNNING":
    case "PROCESSING":
    case "QUEUED":
    case "STREAMING":
    case "degraded":
    case "configured":
      return "warning";
    case "FAILED":
    case "SUSPENDED":
    case "REMOVED":
    case "down":
    case "not_configured":
    case "misconfigured":
      return "danger";
    default:
      return "neutral";
  }
}

export function Stat({
  label,
  value,
  note,
  icon: Icon,
  tone = "accent",
}: {
  label: string;
  value: ReactNode;
  note?: ReactNode;
  icon?: LucideIcon;
  tone?: Tone;
}) {
  return (
    <Panel className="p-4">
      <div className="flex items-start justify-between gap-2">
        <p className="label">{label}</p>
        {Icon && (
          <span className={`rounded-md border p-1.5 ${toneClasses[tone]}`}>
            <Icon size={14} strokeWidth={2} />
          </span>
        )}
      </div>
      <div className="stat-value mt-3 text-ink">{value}</div>
      {note && <p className="mt-1.5 text-[11.5px] leading-snug text-ink-faint">{note}</p>}
    </Panel>
  );
}

export function EmptyState({
  icon: Icon,
  title,
  description,
  action,
}: {
  icon?: LucideIcon;
  title: string;
  description: string;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center gap-3 px-6 py-14 text-center">
      {Icon && (
        <div className="rounded-xl border border-hairline bg-white/[0.02] p-3 text-ink-faint">
          <Icon size={22} />
        </div>
      )}
      <div>
        <p className="text-sm font-semibold text-ink">{title}</p>
        <p className="mx-auto mt-1 max-w-md text-[12.5px] leading-relaxed text-ink-faint">
          {description}
        </p>
      </div>
      {action}
    </div>
  );
}

export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 px-1 py-6 text-[12.5px] text-ink-muted">
      <Loader2 size={15} className="animate-spin" />
      {label}…
    </div>
  );
}

export function ErrorBanner({ message, code }: { message: string; code?: string }) {
  return (
    <div
      role="alert"
      className="flex items-start gap-2.5 rounded-control border border-danger/30 bg-danger/[0.07] px-3 py-2.5 text-[12.5px] text-[#ffc0ba]"
    >
      <AlertTriangle size={15} className="mt-[1px] shrink-0 text-danger" />
      <div>
        <span>{message}</span>
        {code && <span className="mono ml-2 text-danger/80">{code}</span>}
      </div>
    </div>
  );
}

export function InfoBanner({
  children,
  tone = "warning",
}: {
  children: ReactNode;
  tone?: "warning" | "info";
}) {
  return (
    <div
      className={`flex items-start gap-2.5 rounded-control border px-3 py-2.5 text-[12.5px] leading-relaxed ${
        tone === "warning"
          ? "border-warning/25 bg-warning/[0.06] text-[#f7d9a0]"
          : "border-info/25 bg-info/[0.06] text-[#bcd6ff]"
      }`}
    >
      <AlertTriangle size={15} className={`mt-[1px] shrink-0 ${tone === "warning" ? "text-warning" : "text-info"}`} />
      <div>{children}</div>
    </div>
  );
}

export function Modal({
  open,
  onClose,
  title,
  description,
  children,
  footer,
  wide = false,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  description?: string;
  children: ReactNode;
  footer?: ReactNode;
  wide?: boolean;
}) {
  useEffect(() => {
    if (!open) return;
    const handler = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", handler);
    return () => document.removeEventListener("keydown", handler);
  }, [onClose, open]);

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-abyss/80 p-4 pt-[7vh] backdrop-blur-sm"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) onClose();
          }}
        >
          <motion.div
            role="dialog"
            aria-modal="true"
            aria-label={title}
            className={`panel w-full ${wide ? "max-w-3xl" : "max-w-xl"} p-5`}
            style={{ boxShadow: "var(--shadow-float)" }}
            initial={{ opacity: 0, y: 10, scale: 0.99 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 6, scale: 0.99 }}
            transition={{ duration: 0.16 }}
          >
            <div className="flex items-start justify-between gap-4">
              <div>
                <h2 className="text-base font-semibold text-ink">{title}</h2>
                {description && <p className="mt-1 text-[12.5px] text-ink-muted">{description}</p>}
              </div>
              <button className="btn btn-ghost -mr-2 -mt-1 p-1.5" onClick={onClose} aria-label="Close dialog">
                <X size={16} />
              </button>
            </div>
            <div className="mt-4">{children}</div>
            {footer && <div className="mt-5 flex justify-end gap-2">{footer}</div>}
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

export function Pagination({
  total,
  limit,
  offset,
  onChange,
}: {
  total: number;
  limit: number;
  offset: number;
  onChange: (offset: number) => void;
}) {
  const page = Math.floor(offset / limit) + 1;
  const pages = Math.max(1, Math.ceil(total / limit));
  return (
    <div className="flex items-center justify-between gap-3 border-t border-hairline px-4 py-2.5 text-[11.5px] text-ink-faint">
      <span>
        {total === 0 ? "0" : `${offset + 1}–${Math.min(offset + limit, total)}`} of {total}
      </span>
      <div className="flex items-center gap-1">
        <button
          className="btn btn-secondary px-2 py-1"
          disabled={offset === 0}
          onClick={() => onChange(Math.max(0, offset - limit))}
          aria-label="Previous page"
        >
          <ChevronLeft size={14} />
        </button>
        <span className="px-2 tabular-nums">
          {page} / {pages}
        </span>
        <button
          className="btn btn-secondary px-2 py-1"
          disabled={offset + limit >= total}
          onClick={() => onChange(offset + limit)}
          aria-label="Next page"
        >
          <ChevronRight size={14} />
        </button>
      </div>
    </div>
  );
}

export function Field({
  label,
  children,
  hint,
}: {
  label: string;
  children: ReactNode;
  hint?: string;
}) {
  return (
    <label className="block">
      <span className="label mb-1.5 block">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-[11px] text-ink-faint">{hint}</span>}
    </label>
  );
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
