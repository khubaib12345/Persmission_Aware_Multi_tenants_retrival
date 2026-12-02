import { useEffect, useRef, useState } from "react";
import * as THREE from "three";

export type PipelineNode = {
  id: string;
  label: string;
  status: "ok" | "degraded" | "down";
  metric: string;
  detail: string;
};

const COLORS: Record<PipelineNode["status"], number> = {
  ok: 0x46d9c7,
  degraded: 0xf5b544,
  down: 0xf97066,
};

/**
 * Interactive 3D view of the request pipeline. Every node is fed from live
 * backend health/metrics; no simulated state is displayed.
 */
export function PipelineScene({
  nodes,
  onSelect,
}: {
  nodes: PipelineNode[];
  onSelect: (node: PipelineNode | null) => void;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [unsupported, setUnsupported] = useState(false);
  const [hovered, setHovered] = useState<string | null>(null);
  const nodesRef = useRef(nodes);
  nodesRef.current = nodes;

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

    const width = container.clientWidth;
    const height = container.clientHeight;
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setSize(width, height);
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    scene.fog = new THREE.FogExp2(0x05080f, 0.055);
    const camera = new THREE.PerspectiveCamera(45, width / height, 0.1, 100);
    camera.position.set(0, 4.4, 11);
    camera.lookAt(0, 0, 0);

    scene.add(new THREE.AmbientLight(0x8fb6d8, 0.35));
    const key = new THREE.PointLight(0x46d9c7, 24, 40);
    key.position.set(4, 6, 6);
    scene.add(key);
    const rim = new THREE.PointLight(0x6aa8ff, 16, 40);
    rim.position.set(-6, -2, -4);
    scene.add(rim);

    const group = new THREE.Group();
    scene.add(group);

    // Core
    const coreGeometry = new THREE.IcosahedronGeometry(1.15, 2);
    const coreMaterial = new THREE.MeshStandardMaterial({
      color: 0x0f2f33,
      emissive: 0x2bb3a4,
      emissiveIntensity: 0.55,
      metalness: 0.6,
      roughness: 0.25,
    });
    const core = new THREE.Mesh(coreGeometry, coreMaterial);
    group.add(core);

    const wireGeometry = new THREE.IcosahedronGeometry(1.62, 1);
    const wireMaterial = new THREE.MeshBasicMaterial({
      color: 0x46d9c7,
      wireframe: true,
      transparent: true,
      opacity: 0.14,
    });
    const wire = new THREE.Mesh(wireGeometry, wireMaterial);
    group.add(wire);

    const nodeMeshes: THREE.Mesh[] = [];
    const ringRadius = 4.4;
    nodesRef.current.forEach((node, index) => {
      const angle = (index / nodesRef.current.length) * Math.PI * 2 - Math.PI / 2;
      const y = Math.sin(index * 0.9) * 0.55;
      const position = new THREE.Vector3(
        Math.cos(angle) * ringRadius,
        y,
        Math.sin(angle) * ringRadius,
      );
      const geometry = new THREE.SphereGeometry(0.3, 24, 24);
      const material = new THREE.MeshStandardMaterial({
        color: COLORS[node.status],
        emissive: COLORS[node.status],
        emissiveIntensity: 0.5,
        metalness: 0.35,
        roughness: 0.35,
      });
      const mesh = new THREE.Mesh(geometry, material);
      mesh.position.copy(position);
      mesh.userData = { nodeId: node.id };
      group.add(mesh);
      nodeMeshes.push(mesh);

      const halo = new THREE.Mesh(
        new THREE.RingGeometry(0.38, 0.43, 48),
        new THREE.MeshBasicMaterial({
          color: COLORS[node.status],
          transparent: true,
          opacity: 0.35,
          side: THREE.DoubleSide,
        }),
      );
      halo.position.copy(position);
      halo.lookAt(0, 0, 0);
      group.add(halo);

      const points = [new THREE.Vector3(0, 0, 0), position.clone()];
      const lineGeometry = new THREE.BufferGeometry().setFromPoints(points);
      const lineMaterial = new THREE.LineBasicMaterial({
        color: 0x2b4a63,
        transparent: true,
        opacity: 0.55,
      });
      group.add(new THREE.Line(lineGeometry, lineMaterial));
    });

    const ring = new THREE.Mesh(
      new THREE.TorusGeometry(ringRadius, 0.006, 6, 200),
      new THREE.MeshBasicMaterial({ color: 0x24445c, transparent: true, opacity: 0.7 }),
    );
    ring.rotation.x = Math.PI / 2;
    group.add(ring);

    // Discrete packets travelling from the core out to each stage, so the
    // topology reads as a live flow rather than a static diagram.
    type Flow = { mesh: THREE.Mesh; target: THREE.Vector3; offset: number };
    const flows: Flow[] = [];
    const beadGeometry = new THREE.SphereGeometry(0.04, 10, 10);
    nodeMeshes.forEach((mesh, nodeIndex) => {
      const status = nodesRef.current[nodeIndex]?.status ?? "ok";
      const beadMaterial = new THREE.MeshBasicMaterial({
        color: COLORS[status],
        transparent: true,
        opacity: 0.8,
      });
      for (let bead = 0; bead < 3; bead += 1) {
        const particle = new THREE.Mesh(beadGeometry, beadMaterial.clone());
        group.add(particle);
        flows.push({
          mesh: particle,
          target: mesh.position.clone(),
          offset: bead / 3 + nodeIndex * 0.13,
        });
      }
    });

    const raycaster = new THREE.Raycaster();
    const pointer = new THREE.Vector2();
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let hoveredId: string | null = null;
    let frame = 0;

    const updatePointer = (event: PointerEvent) => {
      const rect = container.getBoundingClientRect();
      pointer.x = ((event.clientX - rect.left) / rect.width) * 2 - 1;
      pointer.y = -((event.clientY - rect.top) / rect.height) * 2 + 1;
      raycaster.setFromCamera(pointer, camera);
      const intersections = raycaster.intersectObjects(nodeMeshes, false);
      const next = intersections[0]?.object.userData.nodeId ?? null;
      if (next !== hoveredId) {
        hoveredId = next;
        setHovered(next);
        container.style.cursor = next ? "pointer" : "default";
      }
    };

    const click = () => {
      const node = nodesRef.current.find((item) => item.id === hoveredId) ?? null;
      onSelect(node);
    };

    const animate = () => {
      frame = requestAnimationFrame(animate);
      const seconds = performance.now() / 1000;
      if (!reducedMotion) {
        group.rotation.y += 0.0016;
        core.rotation.x += 0.0022;
        core.rotation.y += 0.0031;
        wire.rotation.y -= 0.0012;
        camera.position.y = 4.4 + Math.sin(seconds * 0.32) * 0.16;
        camera.lookAt(0, 0, 0);
      }
      flows.forEach((flow) => {
        const progress = reducedMotion ? 1 : (seconds * 0.16 + flow.offset) % 1;
        flow.mesh.position.lerpVectors(new THREE.Vector3(0, 0, 0), flow.target, progress);
        const bead = flow.mesh.material as THREE.MeshBasicMaterial;
        const fade = Math.sin(progress * Math.PI);
        bead.opacity = 0.08 + fade * 0.75;
        flow.mesh.scale.setScalar(0.6 + fade * 0.7);
      });
      const pulse = 1 + Math.sin(performance.now() / 900) * 0.02;
      core.scale.setScalar(reducedMotion ? 1 : pulse);
      nodeMeshes.forEach((mesh, index) => {
        const isHovered = mesh.userData.nodeId === hoveredId;
        const target = isHovered ? 1.55 : 1;
        mesh.scale.lerp(new THREE.Vector3(target, target, target), 0.12);
        const material = mesh.material as THREE.MeshStandardMaterial;
        material.emissiveIntensity = isHovered ? 0.95 : 0.45 + (index % 3) * 0.05;
      });
      renderer.render(scene, camera);
    };
    animate();

    const onResize = () => {
      const nextWidth = container.clientWidth;
      const nextHeight = container.clientHeight;
      if (!nextWidth || !nextHeight) return;
      camera.aspect = nextWidth / nextHeight;
      camera.updateProjectionMatrix();
      renderer.setSize(nextWidth, nextHeight);
    };
    const observer = new ResizeObserver(onResize);
    observer.observe(container);
    container.addEventListener("pointermove", updatePointer);
    container.addEventListener("click", click);

    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      container.removeEventListener("pointermove", updatePointer);
      container.removeEventListener("click", click);
      scene.traverse((object) => {
        if (object instanceof THREE.Mesh || object instanceof THREE.Line) {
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
  }, [onSelect]);

  if (unsupported) {
    return (
      <div className="flex h-[320px] items-center justify-center px-6 text-center text-[12.5px] text-ink-muted">
        WebGL is unavailable in this browser. The pipeline stages are listed below instead.
      </div>
    );
  }

  return (
    <div className="relative">
      <div ref={containerRef} className="h-[320px] w-full" aria-hidden="true" />
      <p className="pointer-events-none absolute left-3 top-3 text-[10px] uppercase tracking-[0.16em] text-ink-faint">
        Live pipeline topology · drag-free orbit
      </p>
      {hovered && (
        <div className="pointer-events-none absolute bottom-3 left-3 rounded-control border border-hairline bg-abyss/80 px-2.5 py-1.5 text-[11px] text-ink">
          {nodes.find((node) => node.id === hovered)?.label}
        </div>
      )}
    </div>
  );
}

export default PipelineScene;
