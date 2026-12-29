import {
  useEffect,
  useEffectEvent,
  useImperativeHandle,
  useRef,
  useState,
  type Ref,
} from "react";
import { transientStore } from "../../app/transientStore";
import { createKeyboardStudio } from "./scene";
import type { Appearance3D, Keyboard3DMode } from "./types";

export type Keyboard3DHandle = Pick<
  ReturnType<typeof createKeyboardStudio>,
  "resetView" | "zoomBy" | "pressKey"
>;

export interface Keyboard3DCanvasProps {
  ref?: Ref<Keyboard3DHandle>;
  appearance?: Partial<Appearance3D> | null;
  mode: Keyboard3DMode;
  active?: boolean;
  offsetMs?: number;
  className?: string;
  label?: string;
  onKeyPress?: (keyId: string) => void;
  onReady?: () => void;
  onError?: () => void;
}

export function Keyboard3DCanvas({
  ref,
  appearance,
  mode,
  active = mode === "typing",
  offsetMs = 0,
  className,
  label = "3D 键盘预览",
  onKeyPress,
  onReady,
  onError,
}: Keyboard3DCanvasProps) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const studio = useRef<ReturnType<typeof createKeyboardStudio> | null>(null);
  useImperativeHandle(
    ref,
    () => ({
      pressKey: (keyId) => studio.current?.pressKey(keyId),
      resetView: () => studio.current?.resetView(),
      zoomBy: (factor) => studio.current?.zoomBy(factor),
    }),
    [],
  );
  const [failed, setFailed] = useState(false);
  const notifyKey = useEffectEvent((keyId: string) => onKeyPress?.(keyId));
  const notifyReady = useEffectEvent(() => onReady?.());
  const notifyError = useEffectEvent(() => onError?.());
  function fail() {
    setFailed(true);
  }

  const resize = useEffectEvent(
    (
      element: HTMLCanvasElement,
      box: DOMRectReadOnly,
      reducedMotion: boolean,
    ) => {
      if (box.width <= 0 || box.height <= 0) return;
      try {
        if (!studio.current) {
          const scene = createKeyboardStudio(element, appearance, {
            mode,
            active,
            offsetMs,
            reducedMotion,
            onError: fail,
            onKeyPress: notifyKey,
            onDragChange: transientStore.drag.set,
            onFirstRender: () => {
              if (studio.current !== scene || canvas.current !== element)
                return;
              element.dataset.ready = "true";
              notifyReady();
            },
          });
          studio.current = scene;
          void scene.ready.catch(() => {
            if (studio.current === scene) fail();
          });
        }
        studio.current.resize(
          box.width,
          box.height,
          Math.min(window.devicePixelRatio, 2),
        );
      } catch {
        fail();
      }
    },
  );

  useEffect(() => {
    const element = canvas.current;
    if (!element) return;
    const preference = window.matchMedia("(prefers-reduced-motion: reduce)");
    function motionChanged() {
      studio.current?.setReducedMotion(preference.matches);
    }
    // 首次量到可见尺寸再占用上下文，避免 StrictMode 预挂载申请两次。
    const observer = new ResizeObserver(([entry]) => {
      if (canvas.current === element)
        resize(element, entry.contentRect, preference.matches);
    });
    observer.observe(element);
    preference.addEventListener("change", motionChanged);
    element.addEventListener("webglcontextlost", fail);
    return () => {
      observer.disconnect();
      preference.removeEventListener("change", motionChanged);
      element.removeEventListener("webglcontextlost", fail);
      studio.current?.dispose();
      studio.current = null;
    };
  }, [mode, failed]);

  useEffect(() => {
    if (failed) notifyError();
  }, [failed]);
  useEffect(() => {
    const scene = studio.current;
    void scene?.updateAppearance(appearance).catch(() => {
      if (studio.current === scene) fail();
    });
  }, [appearance]);
  useEffect(() => {
    studio.current?.setActive(active);
  }, [active]);
  useEffect(() => {
    studio.current?.setOffsetMs(offsetMs);
  }, [offsetMs]);

  if (failed)
    return (
      <span className={className} role="status">
        {label}暂不可用
      </span>
    );
  return (
    <canvas
      key={mode}
      ref={canvas}
      role="img"
      aria-label={label}
      className={className}
      style={{
        display: "block",
        width: "100%",
        height: "100%",
        aspectRatio: "8 / 5",
      }}
    />
  );
}

export default Keyboard3DCanvas;
