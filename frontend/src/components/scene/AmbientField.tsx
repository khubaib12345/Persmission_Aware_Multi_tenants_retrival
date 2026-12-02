import { useEffect, useRef } from "react";
import { useReducedMotion } from "framer-motion";
import * as THREE from "three";

const COUNT = 720;

/**
 * Fixed, non-interactive WebGL backdrop: a slow drifting point field that gives
 * the whole application depth without touching layout or the accessibility tree.
 *
 * Performance budget: low-power renderer, DPR capped at 1.5, no shadows, no
 * post-processing, rendering suspended while the tab is hidden.
 */
export function AmbientField() {
  const containerRef = useRef<HTMLDivElement>(null);
  const reduce = useReducedMotion();

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({
        antialias: false,
        alpha: true,
        powerPreference: "low-power",
      });
    } catch {
      return; // CSS gradient backdrop remains in place.
    }

    const width = container.clientWidth || window.innerWidth;
    const height = container.clientHeight || window.innerHeight;
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.5));
    renderer.setSize(width, height);
    renderer.setClearColor(0x000000, 0);
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(55, width / height, 0.1, 80);
    camera.position.set(0, 0, 15);

    const positions = new Float32Array(COUNT * 3);
    for (let index = 0; index < COUNT; index += 1) {
      const radius = 8 + Math.random() * 15;
      const theta = Math.random() * Math.PI * 2;
      const phi = Math.acos(2 * Math.random() - 1);
      positions[index * 3] = radius * Math.sin(phi) * Math.cos(theta);
      positions[index * 3 + 1] = radius * Math.cos(phi) * 0.5;
      positions[index * 3 + 2] = radius * Math.sin(phi) * Math.sin(theta);
    }

    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.BufferAttribute(positions, 3));

    const material = new THREE.PointsMaterial({
      color: 0x8fd8ff,
      size: 0.07,
      sizeAttenuation: true,
      transparent: true,
      opacity: 0.42,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });
    const points = new THREE.Points(geometry, material);
    scene.add(points);

    // Faint orbital ring far behind the content, for a sense of scale.
    const ringGeometry = new THREE.TorusGeometry(11, 0.008, 4, 220);
    const ringMaterial = new THREE.MeshBasicMaterial({
      color: 0x2b6fa6,
      transparent: true,
      opacity: 0.28,
    });
    const ring = new THREE.Mesh(ringGeometry, ringMaterial);
    ring.rotation.x = Math.PI / 2.35;
    ring.position.y = -3.4;
    scene.add(ring);

    const pointer = { x: 0, y: 0 };
    const onPointer = (event: PointerEvent) => {
      pointer.x = (event.clientX / window.innerWidth) * 2 - 1;
      pointer.y = -((event.clientY / window.innerHeight) * 2 - 1);
    };

    const clock = new THREE.Clock();
    let frame = 0;
    let running = true;

    const renderFrame = () => {
      const elapsed = clock.getElapsedTime();
      points.rotation.y = elapsed * 0.012;
      points.rotation.x = Math.sin(elapsed * 0.06) * 0.05;
      ring.rotation.z = elapsed * 0.02;
      camera.position.x += (pointer.x * 1.3 - camera.position.x) * 0.03;
      camera.position.y += (pointer.y * 0.8 - camera.position.y) * 0.03;
      camera.lookAt(0, 0, 0);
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
      window.addEventListener("pointermove", onPointer, { passive: true });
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
      const nextWidth = container.clientWidth || window.innerWidth;
      const nextHeight = container.clientHeight || window.innerHeight;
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
      window.removeEventListener("pointermove", onPointer);
      geometry.dispose();
      material.dispose();
      ringGeometry.dispose();
      ringMaterial.dispose();
      renderer.dispose();
      if (renderer.domElement.parentElement === container) {
        container.removeChild(renderer.domElement);
      }
    };
  }, [reduce]);

  return (
    <div
      ref={containerRef}
      aria-hidden="true"
      className="pointer-events-none fixed inset-0 z-0 overflow-hidden [&>canvas]:h-full [&>canvas]:w-full"
    />
  );
}

export default AmbientField;
