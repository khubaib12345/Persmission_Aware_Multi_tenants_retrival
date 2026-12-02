import { AnimatePresence, motion } from "framer-motion";
import {
  ArrowRight,
  Fingerprint,
  KeyRound,
  Layers,
  Loader2,
  Lock,
  ShieldCheck,
} from "lucide-react";
import { useEffect, useState } from "react";
import { EASE, LiveDot, SplitWords, Stagger, StaggerItem, TiltCard } from "../components/motion";
import { ShieldCore } from "../components/scene/ShieldCore";
import { ErrorBanner } from "../components/ui";
import { fetchPublicAuthStatus, type PublicAuthStatus } from "../lib/api";
import { useAuth } from "../lib/auth";

const highlights = [
  { icon: Layers, label: "Tenant isolation", value: "RLS + policy" },
  { icon: Fingerprint, label: "Access decisions", value: "Server-side" },
  { icon: Lock, label: "Audit trail", value: "Append-only" },
];

export function LoginPage() {
  const { login, loading, error } = useAuth();
  const [email, setEmail] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const [authStatus, setAuthStatus] = useState<PublicAuthStatus | null>(null);

  useEffect(() => {
    let active = true;
    fetchPublicAuthStatus().then((status) => {
      if (active) setAuthStatus(status);
    });
    return () => {
      active = false;
    };
  }, []);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setLocalError(null);
    if (!email.includes("@")) {
      setLocalError("Enter the email address of a provisioned account.");
      return;
    }
    setSubmitting(true);
    try {
      await login(email.trim().toLowerCase());
    } catch {
      /* error surfaced by provider */
    } finally {
      setSubmitting(false);
    }
  };

  const busy = submitting || loading;

  return (
    <div className="relative min-h-screen overflow-hidden">
      <div className="grid-veil pointer-events-none absolute inset-0 opacity-70" aria-hidden="true" />

      <div className="relative z-10 mx-auto grid min-h-screen w-full max-w-[1560px] lg:grid-cols-[1.06fr_0.94fr]">
        {/* ── Hero ─────────────────────────────────────────────────────── */}
        <section className="relative hidden flex-col justify-between overflow-hidden px-10 py-9 lg:flex xl:px-14">
          <div
            aria-hidden="true"
            className="pointer-events-none absolute -right-32 top-1/2 h-[640px] w-[640px] -translate-y-1/2 opacity-90 [mask-image:radial-gradient(circle_at_50%_50%,#000_52%,transparent_76%)] xl:-right-24 xl:h-[720px] xl:w-[720px]"
          >
            <ShieldCore />
          </div>

          <motion.div
            className="relative flex items-center gap-2.5"
            initial={{ opacity: 0, y: -8 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.5, ease: EASE }}
          >
            <div className="relative grid h-9 w-9 place-items-center rounded-lg border border-accent/30 bg-accent/10">
              <ShieldCheck size={18} className="text-accent" />
              <span className="absolute inset-0 rounded-lg ring-1 ring-accent/20" />
            </div>
            <div>
              <p className="text-sm font-semibold tracking-tight">SecureRAG Enterprise</p>
              <p className="text-[10px] uppercase tracking-[0.18em] text-ink-faint">
                Permission-aware retrieval
              </p>
            </div>
          </motion.div>

          <div className="relative max-w-[430px] pb-4">
            <motion.div
              className="mb-5 inline-flex items-center gap-2 rounded-full border border-hairline bg-abyss/50 px-2.5 py-1 backdrop-blur"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              transition={{ delay: 0.2, duration: 0.5 }}
            >
              <LiveDot />
              <span className="text-[10px] uppercase tracking-[0.14em] text-ink-muted">
                Authorization enforced in the database
              </span>
            </motion.div>

            <h1 className="text-[42px] font-semibold leading-[1.04] tracking-[-0.04em] xl:text-[46px]">
              <SplitWords text="Your organization's knowledge," delay={0.18} />
              <span className="mt-1 block">
                <SplitWords text="scoped to authority." className="text-gradient" delay={0.42} />
              </span>
            </h1>

            <motion.p
              className="mt-5 text-[13.5px] leading-relaxed text-ink-muted"
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: 0.6, duration: 0.6, ease: EASE }}
            >
              Every answer is grounded in documents the requesting user is authorized to read.
              Authorization runs in PostgreSQL and the policy service before any content reaches the
              model.
            </motion.p>

            <Stagger className="mt-9 grid grid-cols-3 gap-3" delay={0.75} gap={0.07}>
              {highlights.map((item) => (
                <StaggerItem key={item.label}>
                  <TiltCard strength={6} className="h-full">
                    <div className="panel-quiet group h-full p-3 transition-colors duration-300 hover:border-accent/25">
                      <item.icon
                        size={14}
                        className="text-ink-faint transition-colors duration-300 group-hover:text-accent"
                      />
                      <p className="label mt-2.5 leading-tight">{item.label}</p>
                      <p className="mt-1 text-[12px] font-medium text-ink">{item.value}</p>
                    </div>
                  </TiltCard>
                </StaggerItem>
              ))}
            </Stagger>
          </div>

          <motion.p
            className="relative max-w-md text-[11px] leading-relaxed text-ink-faint"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ delay: 1, duration: 0.6 }}
          >
            Synthetic dataset environment. Accounts, organizations, documents and audit events are
            fictional and generated for security engineering evaluation.
          </motion.p>
        </section>

        {/* ── Sign-in ──────────────────────────────────────────────────── */}
        <section className="relative flex items-center justify-center border-hairline px-5 py-12 sm:px-8 lg:border-l">
          <div className="w-full max-w-[420px]">
            <div className="mb-8 flex items-center gap-2 lg:hidden">
              <ShieldCheck size={18} className="text-accent" />
              <p className="text-sm font-semibold">SecureRAG Enterprise</p>
            </div>

            <motion.div
              className="glass p-6 sm:p-7"
              initial={{ opacity: 0, y: 22, scale: 0.985 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              transition={{ duration: 0.72, ease: EASE, delay: 0.12 }}
            >
              <div className="mb-6">
                <p className="label mb-2 flex items-center gap-1.5">
                  <KeyRound size={11} className="text-accent" /> Enterprise access
                </p>
                <h2 className="text-[20px] font-semibold tracking-tight">Sign in to your workspace</h2>
                <p className="mt-1.5 text-[12.5px] leading-relaxed text-ink-muted">
                  Identity is verified by the backend, then resolved against organization membership
                  in PostgreSQL.
                </p>
              </div>

              <AnimatePresence initial={false}>
                {(localError || error) && (
                  <motion.div
                    className="mb-4"
                    initial={{ opacity: 0, height: 0 }}
                    animate={{ opacity: 1, height: "auto" }}
                    exit={{ opacity: 0, height: 0 }}
                    transition={{ duration: 0.22, ease: EASE }}
                  >
                    <ErrorBanner message={localError ?? error ?? "Sign-in failed."} />
                  </motion.div>
                )}
              </AnimatePresence>

              <Stagger delay={0.35} gap={0.08} className="space-y-4">
                <StaggerItem>
                  <label className="block">
                    <span className="label mb-1.5 block">Work email</span>
                    <div className="relative">
                      <KeyRound
                        size={14}
                        className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink-faint"
                      />
                      <input
                        type="email"
                        autoComplete="username"
                        autoFocus
                        required
                        value={email}
                        onChange={(event) => setEmail(event.target.value)}
                        placeholder="you@your-organization.example"
                        className="field py-2.5 pl-8 text-[13px]"
                      />
                    </div>
                  </label>
                </StaggerItem>

                <StaggerItem>
                  <motion.button
                    type="submit"
                    className="btn btn-primary w-full py-2.5"
                    disabled={busy}
                    onClick={submit}
                    whileHover={busy ? undefined : { y: -1 }}
                    whileTap={busy ? undefined : { scale: 0.99 }}
                  >
                    {submitting ? (
                      <>
                        <Loader2 size={14} className="animate-spin" /> Verifying…
                      </>
                    ) : (
                      <>
                        Continue
                        <motion.span
                          className="inline-flex"
                          initial={false}
                          whileHover={{ x: 3 }}
                          transition={{ type: "spring", stiffness: 380, damping: 22 }}
                        >
                          <ArrowRight size={14} />
                        </motion.span>
                      </>
                    )}
                  </motion.button>
                </StaggerItem>
              </Stagger>

              <div className="mt-5 flex items-start gap-2 border-t border-hairline pt-4 text-[11px] leading-relaxed text-ink-faint">
                <Lock size={13} className="mt-[1px] shrink-0" />
                <p>
                  Development authentication issues a short-lived signed token. In production this
                  screen redirects to Keycloak (OIDC) and tokens are validated against the realm JWKS.
                </p>
              </div>
            </motion.div>

            <motion.p
              className="mt-4 text-center text-[11px] text-ink-faint"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              transition={{ delay: 0.8, duration: 0.6 }}
            >
              Seeded accounts use <span className="mono">*.example.test</span> addresses. Ask your
              administrator which account to use.
            </motion.p>

            {authStatus && (
              <div className="mt-3 rounded-control border border-hairline bg-abyss/40 px-3 py-2 text-[10.5px] leading-relaxed text-ink-muted">
                <p className="label mb-1">Authentication status · reported by the API</p>
                <p>
                  Development login:{" "}
                  <span className="text-ink">
                    {authStatus.development_login_enabled ? "active" : "disabled"}
                  </span>{" "}
                  · Production OIDC:{" "}
                  <span className={authStatus.oidc_configured ? "text-ink" : "text-warning"}>
                    {authStatus.oidc_configured
                      ? "configured"
                      : "not configured in this environment"}
                  </span>
                </p>
              </div>
            )}

            <motion.div
              className="mt-6 flex items-center justify-center gap-2.5 text-[10px] uppercase tracking-[0.12em] text-ink-faint"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              transition={{ delay: 1, duration: 0.6 }}
            >
              <span className="flex items-center gap-1.5">
                <LiveDot /> server-enforced
              </span>
              <span className="opacity-40">·</span>
              <span>row-level security</span>
              <span className="opacity-40">·</span>
              <span>append-only audit</span>
            </motion.div>
          </div>
        </section>
      </div>
    </div>
  );
}
