import { useEffect, useRef, useState } from "react";
import { useReducedMotion } from "framer-motion";
import * as THREE from "three";

const ACCENT = 0x46d9c7;
const INFO = 0x6aa8ff;

/**
 * The sign-in hero object: a faceted vault core wrapped in a wireframe shell,
 * three orbital authorization rings and billboarded document plates.
 *
 * One object, rendered properly — restrained camera, real material response,
 * capped device pixel ratio. Degrades to the CSS hero when WebGL is absent.
 */
export function ShieldCore({ className = "" }: { className?: string }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [unsupported, setUnsupported] = useState(false);
  const reduce = useReducedMotion();

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({
        antialias: true,
        alpha: true,
        powerPreference: "low-power",
      });
    } catch {
      setUnsupported(true);
      return;
    }

    const width = container.clientWidth || 520;
    const height = container.clientHeight || 520;
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setSize(width, height);
    renderer.setClearColor(0x000000, 0);
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(42, width / height, 0.1, 100);
    camera.position.set(0, 0.35, 7.4);

    scene.add(new THREE.AmbientLight(0x9fc6e8, 0.55));
    const keyLight = new THREE.PointLight(ACCENT, 34, 34);
    keyLight.position.set(4.2, 3.4, 5.4);
    scene.add(keyLight);
    const rimLight = new THREE.PointLight(INFO, 20, 34);
    rimLight.position.set(-5, -2.6, -4);
    scene.add(rimLight);
    const fill = new THREE.DirectionalLight(0xdfeaff, 0.28);
    fill.position.set(-2, 5, 3);
    scene.add(fill);

    const group = new THREE.Group();
    scene.add(group);

    // Faceted core.
    const coreGeometry = new THREE.IcosahedronGeometry(1.5, 1);
    const coreMaterial = new THREE.MeshStandardMaterial({
      color: 0x0a262b,
      emissive: 0x1b8f84,
      emissiveIntensity: 0.42,
      metalness: 0.9,
      roughness: 0.18,
      flatShading: true,
    });
    const core = new THREE.Mesh(coreGeometry, coreMaterial);
    group.add(core);

    // Soft inner halo.
    const haloGeometry = new THREE.SphereGeometry(1.18, 32, 32);
    const haloMaterial = new THREE.MeshBasicMaterial({
      color: ACCENT,
      transparent: true,
      opacity: 0.05,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    });
    group.add(new THREE.Mesh(haloGeometry, haloMaterial));

    // Wireframe cage.
    const cageGeometry = new THREE.IcosahedronGeometry(2.05, 1);
    const cageMaterial = new THREE.MeshBasicMaterial({
      color: ACCENT,
      wireframe: true,
      transparent: true,
      opacity: 0.16,
    });
    const cage = new THREE.Mesh(cageGeometry, cageMaterial);
    group.add(cage);

    // Outer shell, barely visible.
    const shellGeometry = new THREE.IcosahedronGeometry(2.55, 0);
    const shellMaterial = new THREE.MeshBasicMaterial({
      color: INFO,
      wireframe: true,
      transparent: true,
      opacity: 0.07,
    });
    const shell = new THREE.Mesh(shellGeometry, shellMaterial);
    group.add(shell);

    // Orbital authorization rings with travelling grant markers.
    type Ring = { mesh: THREE.Mesh; marker: THREE.Mesh; speed: number };
    const rings: Ring[] = [];
    const ringConfig = [
      { radius: 2.45, color: ACCENT, opacity: 0.5, tilt: [1.15, 0.2, 0.1], speed: 0.32 },
      { radius: 2.95, color: INFO, opacity: 0.34, tilt: [0.5, 0.9, 0.35], speed: -0.24 },
      { radius: 3.45, color: 0x9fe8dc, opacity: 0.2, tilt: [1.5, 0.1, 0.55], speed: 0.18 },
    ] as const;

    ringConfig.forEach((config) => {
      const ringGeometry = new THREE.TorusGeometry(config.radius, 0.0075, 8, 220);
      const ringMaterial = new THREE.MeshBasicMaterial({
        color: config.color,
        transparent: true,
        opacity: config.opacity,
      });
      const mesh = new THREE.Mesh(ringGeometry, ringMaterial);
      mesh.rotation.set(config.tilt[0], config.tilt[1], config.tilt[2]);
      group.add(mesh);

      const markerGeometry = new THREE.SphereGeometry(0.05, 16, 16);
      const markerMaterial = new THREE.MeshBasicMaterial({ color: config.color });
      const marker = new THREE.Mesh(markerGeometry, markerMaterial);
      marker.position.set(config.radius, 0, 0);
      mesh.add(marker);
      rings.push({ mesh, marker, speed: config.speed });
    });

    // Document plates orbiting the vault, always facing the camera.
    type Plate = { group: THREE.Group; angle: number; radius: number; y: number; speed: number };
    const plates: Plate[] = [];
    const platePositions = [
      [0.4, 1.35, 3.2],
      [2.2, 0.55, 3.45],
      [4.1, -0.75, 3.1],
      [5.5, 1.15, 3.6],
      [0.9, -1.35, 3.35],
      [3.3, -1.5, 3.5],
    ] as const;

    platePositions.forEach(([angle, y, radius], index) => {
      const plate = new THREE.Group();
      const plateGeometry = new THREE.PlaneGeometry(0.3, 0.4);
      const plateMaterial = new THREE.MeshStandardMaterial({
        color: 0x0f2331,
        emissive: 0x1d6070,
        emissiveIntensity: 0.55,
        metalness: 0.5,
        roughness: 0.4,
        side: THREE.DoubleSide,
        transparent: true,
        opacity: 0.92,
      });
      plate.add(new THREE.Mesh(plateGeometry, plateMaterial));

      const edgeGeometry = new THREE.EdgesGeometry(plateGeometry);
      const edgeMaterial = new THREE.LineBasicMaterial({
        color: index % 2 === 0 ? ACCENT : INFO,
        transparent: true,
        opacity: 0.55,
      });
      plate.add(new THREE.LineSegments(edgeGeometry, edgeMaterial));
      scene.add(plate);
      plates.push({
        group: plate,
        angle,
        radius,
        y,
        speed: 0.045 + index * 0.006,
      });
    });

    const pointer = { x: 0, y: 0 };
    const onPointer = (event: PointerEvent) => {
      pointer.x = (event.clientX / window.innerWidth) * 2 - 1;
      pointer.y = -((event.clientY / window.innerHeight) * 2 - 1);
    };

    const clock = new THREE.Clock();
    let frame = 0;
    let running = true;

    const renderFrame = () => {
      const t = clock.getElapsedTime();

      if (!reduce) {
        group.rotation.y = t * 0.18 + pointer.x * 0.25;
        group.rotation.x = pointer.y * 0.16;
        core.rotation.x = t * 0.12;
        core.rotation.y = t * 0.16;
        cage.rotation.y = -t * 0.09;
        cage.rotation.z = t * 0.05;
        shell.rotation.y = t * 0.04;

        const breathe = 1 + Math.sin(t * 0.9) * 0.018;
        cage.scale.setScalar(breathe);
        core.scale.setScalar(1 + Math.sin(t * 1.4) * 0.008);

        rings.forEach((ring) => {
          ring.mesh.rotation.z += 0.0016 * (ring.speed > 0 ? 1 : -1);
        });
      }

      plates.forEach((plate) => {
        const angle = plate.angle + (reduce ? 0 : t * plate.speed);
        plate.group.position.set(
          Math.cos(angle) * plate.radius,
          plate.y + (reduce ? 0 : Math.sin(t * 0.5 + plate.angle) * 0.08),
          Math.sin(angle) * plate.radius,
        );
        plate.group.lookAt(camera.position);
      });

      camera.position.x += (pointer.x * 0.55 - camera.position.x) * 0.03;
      camera.position.y += (0.35 + pointer.y * 0.35 - camera.position.y) * 0.03;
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
      window.removeEventListener("pointermove", onPointer);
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
    <div ref={containerRef} aria-hidden="true" className={`h-full w-full ${className}`}>
      {unsupported && (
        <div className="grid h-full w-full place-items-center">
          <div className="h-40 w-40 rounded-full border border-accent/20 bg-accent/[0.04] shadow-[0_0_120px_-20px_rgba(70,217,199,0.55)]" />
        </div>
      )}
    </div>
  );
}

export default ShieldCore;
