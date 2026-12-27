import { createKeyboardStudio } from "./scene";
import type { Appearance3D, LayoutKind } from "./types";

interface Size {
  width: number;
  height: number;
}
interface StudioFrame extends Size {
  dataUrl: string;
  keyCount: number;
  layoutKind: LayoutKind;
  fallback: boolean;
}
type AppearanceInput = Partial<Appearance3D> | null;

declare global {
  interface Window {
    __KM_STUDIO_READY__?: boolean;
    __KM_RENDER_STUDIO__?: (
      appearance: AppearanceInput,
      size?: Size,
    ) => Promise<StudioFrame>;
  }
}

export function mountStudio() {
  const canvas = document.createElement("canvas");
  canvas.style.cssText = "position:fixed;inset:0;display:block";
  canvas.setAttribute("aria-label", "键盘影棚缩略图");
  document.getElementById("root")!.replaceChildren(canvas);
  const output = document.createElement("canvas");
  const ctx = output.getContext("2d", { alpha: false });
  if (!ctx) throw new Error("无法创建影棚导出画布");
  let studio: ReturnType<typeof createKeyboardStudio> | undefined;
  const capture = async (
    appearance: AppearanceInput,
    { width, height }: Size,
  ) => {
    if (![width, height].every((n) => Number.isSafeInteger(n) && n > 0)) {
      throw new Error("影棚画布的宽高必须为正整数");
    }
    if (studio) await studio.updateAppearance(appearance);
    else {
      studio = createKeyboardStudio(canvas, appearance, {
        mode: "studio",
        capture: true,
      });
      await studio.ready;
    }
    canvas.style.width = width + "px";
    canvas.style.height = height + "px";
    studio.resize(width, height, 2);
    studio.renderOnce();
    // WebGL MSAA 后再用两倍线性分辨率缩图，输出尺寸不依赖设备 DPR。
    if (output.width !== width || output.height !== height) {
      output.width = width;
      output.height = height;
    }
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(canvas, 0, 0, width, height);
    return {
      dataUrl: output.toDataURL("image/png"),
      width,
      height,
      keyCount: studio.board.keys.length,
      layoutKind: studio.board.layoutKind,
      fallback: studio.fallback,
    };
  };

  // 所有请求共用一块 WebGL 画布，排队防止异步加载时串帧。
  let queue = Promise.resolve();
  window.__KM_RENDER_STUDIO__ = (
    appearance,
    size = { width: 960, height: 600 },
  ) => {
    const result = queue.then(() => capture(appearance, size));
    queue = result.then(
      () => undefined,
      () => undefined,
    );
    return result;
  };
  window.__KM_STUDIO_READY__ = true;
  window.addEventListener("pagehide", (event) => {
    if (event.persisted) return;
    studio?.dispose();
    delete window.__KM_RENDER_STUDIO__;
    delete window.__KM_STUDIO_READY__;
  });
}
