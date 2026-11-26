"use client";
import { useEffect, useRef, useState } from "react";
import { Maximize, RotateCcw, Play, Pause, Box } from "lucide-react";
export default function Viewer({ url }: { url: string }) {
  const host = useRef<HTMLDivElement>(null);
  const reset = useRef<() => void>(() => {});
  const pause = useRef(true);
  const [playing, setPlaying] = useState(false);
  const [status, setStatus] = useState("Загрузка 3D-модели…");
  useEffect(() => {
    let dead = false,
      cleanup = () => {};
    const abort = new AbortController();
    (async () => {
      const THREE = await import("three");
      const { GLTFLoader } =
        await import("three/examples/jsm/loaders/GLTFLoader.js");
      const { OrbitControls } =
        await import("three/examples/jsm/controls/OrbitControls.js");
      if (dead || !host.current) return;
      const el = host.current;
      const scene = new THREE.Scene();
      scene.background = new THREE.Color("#e9e8e3");
      const camera = new THREE.PerspectiveCamera(38, 1, 0.01, 1000);
      const renderer = new THREE.WebGLRenderer({
        antialias: true,
        alpha: false,
      });
      renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
      renderer.setSize(el.clientWidth, el.clientHeight);
      renderer.outputColorSpace = THREE.SRGBColorSpace;
      el.prepend(renderer.domElement);
      const controls = new OrbitControls(camera, renderer.domElement);
      controls.enableDamping = true;
      scene.add(new THREE.HemisphereLight(0xffffff, 0x666666, 3));
      const light = new THREE.DirectionalLight(0xffffff, 4);
      light.position.set(4, 6, 4);
      scene.add(light);
      let object: import("three").Object3D | undefined,
        mixer: import("three").AnimationMixer | undefined,
        frame = 0;
      const clock = new THREE.Clock();
      const resize = new ResizeObserver(() => {
        if (!el.clientWidth) return;
        camera.aspect = el.clientWidth / el.clientHeight;
        camera.updateProjectionMatrix();
        renderer.setSize(el.clientWidth, el.clientHeight);
      });
      resize.observe(el);
      function dispose(o: import("three").Object3D) {
        o.traverse((n: any) => {
          n.geometry?.dispose();
          const materials = n.material
            ? Array.isArray(n.material)
              ? n.material
              : [n.material]
            : [];
          for (const m of materials) {
            for (const val of Object.values(m)) {
              if (val instanceof THREE.Texture) val.dispose();
            }
            m.dispose();
          }
        });
      }
      cleanup = () => {
        cancelAnimationFrame(frame);
        resize.disconnect();
        controls.dispose();
        if (object) dispose(object);
        renderer.dispose();
        renderer.forceContextLoss();
        renderer.domElement.remove();
      };
      const loop = () => {
        if (dead) return;
        frame = requestAnimationFrame(loop);
        const delta = Math.min(clock.getDelta(), 0.05);
        if (mixer && !pause.current) mixer.update(delta);
        controls.update();
        renderer.render(scene, camera);
      };
      loop();
      const response = await fetch(url, {
        signal: abort.signal,
        credentials: "same-origin",
        cache: "no-store",
      });
      if (!response.ok)
        throw new Error("Модель недоступна или доступ был отозван.");
      const bytes = await response.arrayBuffer();
      if (dead) return;
      const gltf = await new GLTFLoader().parseAsync(bytes, "");
      object = gltf.scene;
      if (dead) {
        dispose(object);
        return;
      }
      scene.add(object);
      const bounds = new THREE.Box3().setFromObject(object);
      const size = bounds.getSize(new THREE.Vector3()).length();
      if (!Number.isFinite(size) || size === 0)
        throw new Error("В модели нет видимой геометрии.");
      const center = bounds.getCenter(new THREE.Vector3());
      reset.current = () => {
        camera.position
          .copy(center)
          .add(new THREE.Vector3(size * 0.9, size * 0.5, size * 1.6));
        camera.near = size / 1000;
        camera.far = size * 100;
        camera.updateProjectionMatrix();
        controls.target.copy(center);
        controls.minDistance = size * 0.15;
        controls.maxDistance = size * 6;
        controls.update();
      };
      reset.current();
      if (gltf.animations.length) {
        mixer = new THREE.AnimationMixer(object);
        gltf.animations.forEach((a) => mixer!.clipAction(a).play());
      }
      setStatus("");
    })().catch((e) => {
      if (!dead)
        setStatus(
          e.name === "AbortError"
            ? ""
            : e.message ||
                "Не удалось открыть модель. Попробуйте другой браузер.",
        );
    });
    return () => {
      dead = true;
      abort.abort();
      cleanup();
    };
  }, [url]);
  return (
    <div
      className="viewer"
      ref={host}
      aria-label="Интерактивный просмотр 3D-модели"
    >
      {status && (
        <div className="viewer-status">
          <Box size={32} />
          {status}
        </div>
      )}
      <div className="viewer-tools">
        <span>GLB · вращайте мышью, масштабируйте колёсиком</span>
        <button onClick={() => reset.current()} title="Сбросить вид">
          <RotateCcw size={17} />
        </button>
        <button
          onClick={() => {
            pause.current = !pause.current;
            setPlaying(!pause.current);
          }}
          title="Анимация"
        >
          {playing ? <Pause size={17} /> : <Play size={17} />}
        </button>
        <button
          onClick={() => host.current?.requestFullscreen()}
          title="Полный экран"
        >
          <Maximize size={17} />
        </button>
      </div>
    </div>
  );
}
