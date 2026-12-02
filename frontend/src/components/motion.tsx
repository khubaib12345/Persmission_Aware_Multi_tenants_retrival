import {
  AnimatePresence,
  motion,
  useInView,
  useReducedMotion,
  useSpring,
  useMotionValue,
  type MotionStyle,
} from "framer-motion";
import { useEffect, useRef, useState, type ReactNode } from "react";

export const EASE: [number, number, number, number] = [0.22, 1, 0.36, 1];

/**
 * Fade + rise + blur-to-sharp when the element first scrolls into view.
 * Deliberately short (≈0.5s) so dense operational pages never feel slow.
 */
export function Reveal({
  children,
  delay = 0,
  y = 14,
  className = "",
  once = true,
}: {
  children: ReactNode;
  delay?: number;
  y?: number;
  className?: string;
  once?: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const inView = useInView(ref, { once, margin: "-10% 0px -6% 0px" });
  const reduce = useReducedMotion();

  return (
    <motion.div
      ref={ref}
      className={className}
      initial={reduce ? false : { opacity: 0, y, filter: "blur(6px)" }}
      animate={inView ? { opacity: 1, y: 0, filter: "blur(0px)" } : undefined}
      transition={{ duration: 0.52, delay, ease: EASE }}
    >
      {children}
    </motion.div>
  );
}

/** Container that reveals its <StaggerItem> children in sequence. */
export function Stagger({
  children,
  className = "",
  delay = 0,
  gap = 0.045,
}: {
  children: ReactNode;
  className?: string;
  delay?: number;
  gap?: number;
}) {
  return (
    <motion.div
      className={className}
      initial="hidden"
      animate="show"
      variants={{ hidden: {}, show: { transition: { staggerChildren: gap, delayChildren: delay } } }}
    >
      {children}
    </motion.div>
  );
}

export function StaggerItem({
  children,
  className = "",
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <motion.div
      className={className}
      variants={{
        hidden: { opacity: 0, y: 12, filter: "blur(4px)" },
        show: {
          opacity: 1,
          y: 0,
          filter: "blur(0px)",
          transition: { duration: 0.42, ease: EASE },
        },
      }}
    >
      {children}
    </motion.div>
  );
}

/**
 * Pointer-tracked 3D tilt. Perspective lives on the element itself so the
 * parent layout is never displaced. Falls back to a flat card on touch.
 */
export function TiltCard({
  children,
  className = "",
  strength = 7,
  glare = true,
}: {
  children: ReactNode;
  className?: string;
  strength?: number;
  glare?: boolean;
}) {
  const reduce = useReducedMotion();
  const rx = useMotionValue(0);
  const ry = useMotionValue(0);
  const srx = useSpring(rx, { stiffness: 190, damping: 20, mass: 0.4 });
  const sry = useSpring(ry, { stiffness: 190, damping: 20, mass: 0.4 });
  const glareRef = useRef<HTMLDivElement>(null);
  const [active, setActive] = useState(false);

  const style: MotionStyle = reduce
    ? {}
    : {
        rotateX: srx,
        rotateY: sry,
        transformPerspective: 900,
        transformStyle: "preserve-3d",
      };

  return (
    <motion.div
      className={`relative ${className}`}
      style={style}
      onPointerMove={(event) => {
        if (reduce) return;
        const rect = event.currentTarget.getBoundingClientRect();
        const px = (event.clientX - rect.left) / rect.width;
        const py = (event.clientY - rect.top) / rect.height;
        ry.set((px - 0.5) * strength * 2);
        rx.set(-(py - 0.5) * strength * 2);
        if (glareRef.current) {
          glareRef.current.style.background = `radial-gradient(260px circle at ${px * 100}% ${
            py * 100
          }%, rgba(70,217,199,0.12), transparent 62%)`;
        }
      }}
      onPointerEnter={() => setActive(true)}
      onPointerLeave={() => {
        setActive(false);
        rx.set(0);
        ry.set(0);
      }}
    >
      {children}
      {glare && !reduce && (
        <div
          ref={glareRef}
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 rounded-[inherit] transition-opacity duration-300"
          style={{ opacity: active ? 1 : 0 }}
        />
      )}
    </motion.div>
  );
}

/** Count-up animation for KPI values. Honours reduced motion. */
export function Counter({
  value,
  decimals = 0,
  duration = 900,
  className = "",
  prefix = "",
  suffix = "",
}: {
  value: number;
  decimals?: number;
  duration?: number;
  className?: string;
  prefix?: string;
  suffix?: string;
}) {
  const reduce = useReducedMotion();
  const [display, setDisplay] = useState(reduce ? value : 0);

  useEffect(() => {
    if (reduce) {
      setDisplay(value);
      return;
    }
    let frame = 0;
    const start = performance.now();
    const tick = (now: number) => {
      const progress = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - progress, 3);
      setDisplay(value * eased);
      if (progress < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [duration, reduce, value]);

  const formatted =
    decimals > 0
      ? display.toFixed(decimals)
      : Math.round(display).toLocaleString(undefined, { maximumFractionDigits: 0 });

  return (
    <span className={`tabular-nums ${className}`}>
      {prefix}
      {formatted}
      {suffix}
    </span>
  );
}

/** Word-by-word blur reveal, used for the sign-in headline. */
export function SplitWords({
  text,
  className = "",
  delay = 0,
  stagger = 0.055,
}: {
  text: string;
  className?: string;
  delay?: number;
  stagger?: number;
}) {
  const reduce = useReducedMotion();
  const words = text.split(" ");
  return (
    <motion.span
      className={`inline-block ${className}`}
      initial="hidden"
      animate="show"
      variants={{ hidden: {}, show: { transition: { staggerChildren: stagger, delayChildren: delay } } }}
      aria-label={text}
    >
      {words.map((word, index) => (
        <motion.span
          key={`${word}-${index}`}
          className="inline-block"
          aria-hidden="true"
          variants={{
            hidden: reduce ? { opacity: 1 } : { opacity: 0, y: "0.4em", filter: "blur(8px)" },
            show: {
              opacity: 1,
              y: 0,
              filter: "blur(0px)",
              transition: { duration: 0.62, ease: EASE },
            },
          }}
        >
          {word}
          {index < words.length - 1 ? "\u00A0" : ""}
        </motion.span>
      ))}
    </motion.span>
  );
}

/** Radial score gauge for measured metrics. */
export function Gauge({
  value,
  label,
  target,
  size = 128,
  tone = "accent",
}: {
  value: number;
  label: string;
  target?: number;
  size?: number;
  tone?: "accent" | "info";
}) {
  const pct = Math.max(0, Math.min(1, Number.isFinite(value) ? value : 0));
  const radius = size / 2 - 9;
  const circumference = 2 * Math.PI * radius;
  const gradient = tone === "accent" ? "gauge-accent" : "gauge-info";

  return (
    <div className="flex flex-col items-center">
      <div className="relative" style={{ width: size, height: size }}>
        <svg width={size} height={size} className="-rotate-90">
          <defs>
            <linearGradient id="gauge-accent" x1="0" y1="0" x2="1" y2="1">
              <stop offset="0%" stopColor="#46d9c7" />
              <stop offset="100%" stopColor="#2cb9a9" />
            </linearGradient>
            <linearGradient id="gauge-info" x1="0" y1="0" x2="1" y2="1">
              <stop offset="0%" stopColor="#6aa8ff" />
              <stop offset="100%" stopColor="#4267b2" />
            </linearGradient>
          </defs>
          <circle
            cx={size / 2}
            cy={size / 2}
            r={radius}
            fill="none"
            stroke="rgba(255,255,255,0.055)"
            strokeWidth={7}
          />
          <motion.circle
            cx={size / 2}
            cy={size / 2}
            r={radius}
            fill="none"
            stroke={`url(#${gradient})`}
            strokeWidth={7}
            strokeLinecap="round"
            strokeDasharray={circumference}
            initial={{ strokeDashoffset: circumference }}
            animate={{ strokeDashoffset: circumference * (1 - pct) }}
            transition={{ duration: 1.1, ease: EASE }}
          />
          {typeof target === "number" && (
            <circle
              cx={size / 2}
              cy={size / 2}
              r={radius}
              fill="none"
              stroke="rgba(232,238,248,0.35)"
              strokeWidth={1.5}
              strokeDasharray={`2 ${circumference}`}
              strokeDashoffset={circumference * (1 - Math.min(1, target))}
            />
          )}
        </svg>
        <div className="absolute inset-0 grid place-items-center">
          <div className="text-center">
            <p className="text-[19px] font-semibold leading-none tracking-tight text-ink">
              {(pct * 100).toFixed(pct >= 0.995 || pct === 0 ? 0 : 1)}%
            </p>
            <p className="mt-1 text-[9.5px] uppercase tracking-[0.14em] text-ink-faint">{label}</p>
          </div>
        </div>
      </div>
      {typeof target === "number" && (
        <p className="mt-1.5 text-[10px] text-ink-faint">
          gate {Math.round(target * 100)}%
        </p>
      )}
    </div>
  );
}

/** Route-level choreography: exit, then enter with a short lift. */
export function RouteTransition({ routeKey, children }: { routeKey: string; children: ReactNode }) {
  const reduce = useReducedMotion();
  return (
    <AnimatePresence mode="wait" initial={false}>
      <motion.div
        key={routeKey}
        initial={reduce ? false : { opacity: 0, y: 12 }}
        animate={{ opacity: 1, y: 0 }}
        exit={reduce ? undefined : { opacity: 0, y: -8 }}
        transition={{ duration: 0.26, ease: EASE }}
      >
        {children}
      </motion.div>
    </AnimatePresence>
  );
}

/** Small pulsing status dot with an expanding halo. */
export function LiveDot({ tone = "accent" }: { tone?: "accent" | "warning" | "danger" }) {
  const color =
    tone === "danger" ? "bg-danger" : tone === "warning" ? "bg-warning" : "bg-accent";
  return (
    <span className="relative flex h-1.5 w-1.5">
      <span className={`absolute inline-flex h-full w-full animate-ping rounded-full ${color} opacity-60`} />
      <span className={`relative inline-flex h-1.5 w-1.5 rounded-full ${color}`} />
    </span>
  );
}
