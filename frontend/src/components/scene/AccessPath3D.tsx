import { useEffect, useRef, useState } from "react";
import { useReducedMotion } from "framer-motion";
import * as THREE from "three";

export type AccessVerdict = "idle" | "allowed" | "denied";

const GATES = [
  { label: "Tenant membership", x: -1.7 },
  { label: "Role / group ACL", x: 0 },
  { label: "Classification", x: 1.7 },
] as const;

const ACCENT = 0x46d9c7;
const INFO = 0x6aa8ff;
const DANGER = 0xf97066;
const SUBJECT_X = -4.9;
const DOCUMENT_X = 4.9;

/**
 * Visualises the authorization path a request actually takes. The animation is
 * driven by the real result of POST /authorization/check: a denial halts the
 * particle stream at the gate that rejected, so the graphic can never suggest
 * access the policy engine did not grant.
 */
export function AccessPath3D({
  verdict,
  failedGate,
}: {
  verdict: AccessVerdict;
  failedGate: number | null;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const stateRef = useRef({ verdict, failedGate });
  stateRef.current = { verdict, failedGate };
  const [unsupported, setUnsupported] = useState(false);
  const reduce = useReducedMotion();

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: "low-power" });
    } catch {
      setUnsupported(true);
      return;
    }

    const width = container.clientWidth || 640;
    const height = container.clientHeight || 240;
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setSize(width, height);
    renderer.setClearColor(0x000000, 0);
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(40, width / height, 0.1, 100);
    camera.position.set(0, 2.1, 8.6);
    camera.lookAt(0, 0, 0);

    scene.add(new THREE.AmbientLight(0x9fc6e8, 0.7));
    const key = new THREE.PointLight(ACCENT, 26, 30);
    key.position.set(2, 4, 6);
    scene.add(key);
    const back = new THREE.PointLight(INFO, 14, 30);
    back.position.set(-4, -2, -5);
    scene.add(back);

    const group = new THREE.Group();
    scene.add(group);

    // Subject node.
    const subjectMaterial = new THREE.MeshStandardMaterial({
      color: INFO,
      emissive: INFO,
      emissiveIntensity: 0.55,
      metalness: 0.4,
      roughness: 0.3,
    });
    const subject = new THREE.Mesh(new THREE.IcosahedronGeometry(0.34, 2), subjectMaterial);
    subject.position.set(SUBJECT_X, 0, 0);
    group.add(subject);

    const subjectHalo = new THREE.Mesh(
      new THREE.RingGeometry(0.44, 0.47, 64),
      new THREE.MeshBasicMaterial({ color: INFO, transparent: true, opacity: 0.4, side: THREE.DoubleSide }),
    );
    subjectHalo.position.copy(subject.position);
    group.add(subjectHalo);

    // Document node.
    const documentMaterial = new THREE.MeshStandardMaterial({
      color: 0x0f2331,
      emissive: ACCENT,
      emissiveIntensity: 0.5,
      metalness: 0.6,
      roughness: 0.32,
    });
    const documentMesh = new THREE.Mesh(new THREE.BoxGeometry(0.46, 0.6, 0.1), documentMaterial);
    documentMesh.position.set(DOCUMENT_X, 0, 0);
    group.add(documentMesh);
    documentMesh.add(
      new THREE.LineSegments(
        new THREE.EdgesGeometry(new THREE.BoxGeometry(0.46, 0.6, 0.1)),
        new THREE.LineBasicMaterial({ color: ACCENT, transparent: true, opacity: 0.6 }),
      ),
    );

    // Gate rings.
    const gateMaterials = GATES.map((gate) => {
      const material = new THREE.MeshBasicMaterial({
        color: 0x3d5a78,
        transparent: true,
        opacity: 0.55,
      });
      const mesh = new THREE.Mesh(new THREE.TorusGeometry(0.78, 0.018, 8, 96), material);
      mesh.position.set(gate.x, 0, 0);
      mesh.rotation.y = Math.PI / 2;
      group.add(mesh);
      return material;
    });

    // Denial barrier, shown only when the backend denies.
    const barrierMaterial = new THREE.MeshBasicMaterial({
      color: DANGER,
      transparent: true,
      opacity: 0,
      side: THREE.DoubleSide,
    });
    const barrier = new THREE.Mesh(new THREE.CircleGeometry(0.78, 48), barrierMaterial);
    barrier.rotation.y = Math.PI / 2;
    barrier.position.set(0, 0, 0);
    group.add(barrier);

    // The path itself.
    const pathMaterial = new THREE.MeshBasicMaterial({
      color: 0x2f5a78,
      transparent: true,
      opacity: 0.55,
    });
    const path = new THREE.Mesh(new THREE.CylinderGeometry(0.012, 0.012, 9.8, 8), pathMaterial);
    path.rotation.z = Math.PI / 2;
    group.add(path);

    // Travelling packets.
    const packetMaterial = new THREE.MeshBasicMaterial({ color: ACCENT, transparent: true, opacity: 0.9 });
    type Packet = { mesh: THREE.Mesh; offset: number };
    const packets: Packet[] = [];
    const packetGeometry = new THREE.SphereGeometry(0.048, 12, 12);
    for (let index = 0; index < 18; index += 1) {
      const mesh = new THREE.Mesh(packetGeometry, packetMaterial.clone());
      group.add(mesh);
      packets.push({ mesh, offset: index / 18 });
    }

    const clock = new THREE.Clock();
    let frame = 0;
    let running = true;

    const renderFrame = () => {
      const t = clock.getElapsedTime();
      const { verdict: currentVerdict, failedGate: currentGate } = stateRef.current;

      const gateProgress =
        currentGate !== null ? (GATES[currentGate]?.x ?? 0) : 0;
      const stopAt = currentVerdict === "denied" ? (gateProgress + SUBJECT_X) / (DOCUMENT_X - SUBJECT_X) : 1;

      gateMaterials.forEach((material, index) => {
        const passed =
          currentVerdict === "allowed" ||
          (currentVerdict === "denied" && currentGate !== null && index < currentGate);
        const failed = currentVerdict === "denied" && currentGate === index;
        const color = failed ? DANGER : passed ? ACCENT : 0x3d5a78;
        material.color.setHex(color);
        const targetOpacity = failed ? 0.95 : passed ? 0.8 : 0.5;
        material.opacity += (targetOpacity - material.opacity) * 0.08;
      });

      const barrierX = currentGate !== null ? (GATES[currentGate]?.x ?? 0) : 0;
      barrier.position.x += (barrierX - barrier.position.x) * 0.1;
      const barrierTarget = currentVerdict === "denied" ? 0.16 + Math.sin(t * 4) * 0.05 : 0;
      barrierMaterial.opacity += (barrierTarget - barrierMaterial.opacity) * 0.1;

      const pathColor =
        currentVerdict === "allowed" ? ACCENT : currentVerdict === "denied" ? DANGER : 0x2f5a78;
      pathMaterial.color.setHex(pathColor);
      pathMaterial.opacity += ((currentVerdict === "idle" ? 0.4 : 0.7) - pathMaterial.opacity) * 0.06;

      packets.forEach((packet) => {
        const raw = reduce ? 1 : (t * 0.16 + packet.offset) % 1;
        const progress = raw * stopAt;
        packet.mesh.position.set(SUBJECT_X + progress * (DOCUMENT_X - SUBJECT_X), 0, 0);
        const material = packet.mesh.material as THREE.MeshBasicMaterial;
        material.color.setHex(packetColor(currentVerdict));
        const fade = Math.sin(raw * Math.PI);
        material.opacity = 0.1 + fade * 0.8;
        const scale = 0.7 + fade * 0.6;
        packet.mesh.scale.setScalar(scale);
      });

      if (!reduce) {
        subject.rotation.y = t * 0.5;
        subject.rotation.x = t * 0.3;
        documentMesh.rotation.y = Math.sin(t * 0.6) * 0.35;
        subjectHalo.scale.setScalar(1 + Math.sin(t * 1.8) * 0.06);
        group.rotation.y = Math.sin(t * 0.22) * 0.09;
      }

      renderer.render(scene, camera);
    };

    const animate = () => {
      frame = requestAnimationFrame(animate);
      renderFrame();
    };

    if (reduce) {
      renderFrame();
    } else {
      animate();
    }

    const onVisibility = () => {
      if (reduce) return;
      if (document.hidden) {
        running = false;
        cancelAnimationFrame(frame);
      } else if (!running) {
        running = true;
        animate();
      }
    };
    document.addEventListener("visibilitychange", onVisibility);

    const onResize = () => {
      const nextWidth = container.clientWidth;
      const nextHeight = container.clientHeight;
      if (!nextWidth || !nextHeight) return;
      camera.aspect = nextWidth / nextHeight;
      camera.updateProjectionMatrix();
      renderer.setSize(nextWidth, nextHeight);
      if (reduce) renderFrame();
    };
    const observer = new ResizeObserver(onResize);
    observer.observe(container);

    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      document.removeEventListener("visibilitychange", onVisibility);
      scene.traverse((object) => {
        if (object instanceof THREE.Mesh || object instanceof THREE.LineSegments) {
          object.geometry.dispose();
          const material = object.material;
          if (Array.isArray(material)) material.forEach((item) => item.dispose());
          else material.dispose();
        }
      });
      renderer.dispose();
      if (renderer.domElement.parentElement === container) {
        container.removeChild(renderer.domElement);
      }
    };
  }, [reduce]);

  return (
    <div className="relative">
      <div ref={containerRef} className="h-[200px] w-full" aria-hidden="true" />
      {unsupported && (
        <div className="grid h-[200px] place-items-center text-[12px] text-ink-faint">
          WebGL unavailable — the decision path is described below.
        </div>
      )}
      <div className="pointer-events-none absolute inset-x-0 bottom-0 flex justify-between text-[9.5px] uppercase tracking-[0.12em] text-ink-faint">
        <span>Subject</span>
        {GATES.map((gate) => (
          <span key={gate.label}>{gate.label.split(" ")[0]}</span>
        ))}
        <span>Document</span>
      </div>
    </div>
  );
}

function packetColor(verdict: AccessVerdict): number {
  if (verdict === "denied") return DANGER;
  if (verdict === "allowed") return ACCENT;
  return INFO;
}

export default AccessPath3D;
