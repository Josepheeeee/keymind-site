import * as THREE from "three";
import {
  createKeyboardCamera,
  defaultElevation,
  defaultYaw,
  frameCamera,
} from "./camera";
import { buildBoardSpec, typingKeyOffsets } from "./layouts";
import { createResources } from "./materials";
import { buildKeyboardModel } from "./model";
import {
  normalizeAppearance3D,
  type Appearance3D,
  type Keyboard3DMode,
  type KeyboardBoardSpec,
} from "./types";

type AppearanceInput = Partial<Appearance3D> | null | undefined;
interface StudioOptions {
  mode?: Keyboard3DMode;
  active?: boolean;
  reducedMotion?: boolean;
  offsetMs?: number;
  capture?: boolean;
  onError?: () => void;
  onFirstRender?: () => void;
  onKeyPress?: (keyId: string) => void;
  onDragChange?: (dragging: boolean) => void;
}

const radians = THREE.MathUtils.degToRad;

function createSoftboxEnvironment(renderer: THREE.WebGLRenderer) {
  const room = new THREE.Scene();
  // 暗墙与地面在所有方向只返回炭灰色，避免额外的亮斑和倒影。
  room.background = new THREE.Color(0x111316);
  const { track, dispose } = createResources();
  try {
    const pmrem = track(new THREE.PMREMGenerator(renderer));
    const panel = track(new THREE.PlaneGeometry());
    // 无光照材质直接写入线性 HDR 辐亮度，三块灯板共用平面。
    const ceiling = track(
      new THREE.MeshBasicMaterial({
        color: new THREE.Color(0xffffff).multiplyScalar(2.6),
      }),
    );
    const bounce = track(
      new THREE.MeshBasicMaterial({
        color: new THREE.Color(0xf4f5f7).multiplyScalar(0.75),
      }),
    );
    const softbox = new THREE.Mesh(panel, ceiling);
    softbox.position.y = 8;
    softbox.rotation.x = Math.PI / 2;
    softbox.scale.set(18, 11, 1);
    room.add(softbox);
    for (const z of [-8, 8]) {
      const strip = new THREE.Mesh(panel, bounce);
      strip.position.set(0, 2, z);
      strip.scale.set(16, 2.5, 1);
      strip.lookAt(0, 0, 0);
      room.add(strip);
    }
    return pmrem.fromScene(room, 0.04);
  } finally {
    dispose();
  }
}

// 柔和的近场遮蔽沿机身边缘衰减，方向光负责投射键帽和外壳的真实阴影。
function createStudioSet(
  scene: THREE.Scene,
  renderer: THREE.WebGLRenderer,
  { track }: ReturnType<typeof createResources>,
  overhead: boolean,
) {
  // 同一个摄影棚贯穿批渲染，只生成一次预过滤环境贴图。
  scene.environment = track(createSoftboxEnvironment(renderer)).texture;
  const key = new THREE.DirectionalLight(0xfffdf9, overhead ? 1.52 : 1.75);
  if (overhead) key.position.set(0.6, 22, -3.2);
  else key.position.set(-7, 16, 2);
  key.castShadow = true;
  const shadow = track(key.shadow);
  shadow.mapSize.set(2048, 2048);
  Object.assign(shadow.camera, {
    left: -13,
    right: 13,
    top: 13,
    bottom: -13,
    near: 2,
    far: 38,
  });
  shadow.camera.updateProjectionMatrix();
  shadow.bias = -0.0002;
  shadow.normalBias = 0.012;
  shadow.radius = 4;
  if (overhead) {
    const fill = new THREE.DirectionalLight(0xf6f8fc, 0.58);
    fill.position.set(-1.2, 18, 4.2);
    scene.add(key, fill, new THREE.HemisphereLight(0xfdfcfa, 0x1c1e22, 0.34));
  } else {
    const rim = new THREE.DirectionalLight(0xe3eeff, 0.85);
    rim.position.set(6, 7, -10);
    scene.add(key, rim, new THREE.HemisphereLight(0xfdfbf7, 0x26282c, 0.42));
  }

  const plane = track(new THREE.PlaneGeometry(1, 1));
  // 俯拍时楔形外壳被摆平，脚垫与桌面不再平行。桌面只保留紧贴机身的柔影，
  // 方向光仍为所有键帽和边框投影，避免在机身下方出现第二道轮廓。
  if (!overhead) {
    const shadowMaterial = track(
      new THREE.ShadowMaterial({
        color: 0x413a31,
        opacity: 0.14,
        toneMapped: false,
        depthWrite: false,
      }),
    );
    const desk = new THREE.Mesh(plane, shadowMaterial);
    desk.rotation.x = -Math.PI / 2;
    desk.scale.setScalar(80);
    desk.receiveShadow = true;
    scene.add(desk);
  }

  const pad = document.createElement("canvas");
  pad.width = 512;
  pad.height = 224;
  const ctx = pad.getContext("2d")!;
  if (overhead) {
    ctx.fillStyle = "#282839";
    ctx.filter = "blur(1.0px)";
  } else {
    const gradient = ctx.createRadialGradient(256, 112, 0, 256, 112, 255);
    gradient.addColorStop(0, "#342d24");
    gradient.addColorStop(1, "#342d2499");
    ctx.fillStyle = gradient;
    ctx.shadowColor = "#342d24";
    ctx.shadowBlur = 19;
  }
  ctx.roundRect(42, 32, 428, 160, overhead ? 6 : 10);
  ctx.fill();
  const texture = track(new THREE.CanvasTexture(pad));
  texture.colorSpace = THREE.SRGBColorSpace;
  const contactMaterial = track(
    new THREE.MeshBasicMaterial({
      map: texture,
      toneMapped: false,
      transparent: true,
      opacity: overhead ? 0.11 : 0.48,
      depthWrite: false,
    }),
  );
  const contact = new THREE.Mesh(plane, contactMaterial);
  contact.rotation.x = -Math.PI / 2;
  contact.position.set(0, 0.002, overhead ? 0.02 : 0);
  scene.add(contact);
  return contact;
}

export function createKeyboardStudio(
  canvas: HTMLCanvasElement,
  appearance: AppearanceInput,
  {
    mode = "studio",
    active = mode === "typing",
    reducedMotion = false,
    offsetMs = 0,
    capture = false,
    onError,
    onFirstRender,
    onKeyPress,
    onDragChange,
  }: StudioOptions = {},
) {
  const overhead = mode === "studio";
  const renderer = new THREE.WebGLRenderer({
    canvas,
    antialias: true,
    preserveDrawingBuffer: capture,
  });
  renderer.shadowMap.enabled = true;
  // r188 已移除 PCFSoftShadowMap，由 PCF 的 radius 控制柔化范围。
  renderer.shadowMap.type = THREE.PCFShadowMap;
  renderer.toneMapping = THREE.AgXToneMapping;
  renderer.toneMappingExposure = overhead ? 0.98 : 1.04;
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  const scene = new THREE.Scene();
  const camera = createKeyboardCamera(mode);
  let aspect = canvas.width / canvas.height;
  const resources = createResources();
  let contact: THREE.Mesh;
  let current = "";
  let revision = 0;
  let board: KeyboardBoardSpec;
  let model: Awaited<ReturnType<typeof buildKeyboardModel>>;
  const rest = new Map<string, number>();
  const pressed = new Map<string, number>();
  let start = performance.now();
  let frame: number | undefined;
  let disposed = false;
  let yaw = defaultYaw;
  let elevation = defaultElevation;
  let zoom = 1;

  function renderOnce() {
    if (disposed || !model) return;
    if (capture) {
      const gl = renderer.getContext();
      if (
        gl.isContextLost() ||
        gl.drawingBufferWidth !== canvas.width ||
        gl.drawingBufferHeight !== canvas.height
      ) {
        throw new Error("WebGL 上下文丢失或影棚画布超出可绘制尺寸");
      }
    }
    const now = performance.now();
    if (mode !== "studio") {
      const offsets =
        active && !reducedMotion
          ? typingKeyOffsets(board, now - start + offsetMs)
          : undefined;
      for (const [id, key] of model.keys) {
        let depth = offsets?.get(id) ?? 0;
        const down = pressed.get(id);
        if (down !== undefined) {
          const elapsed = now - down;
          if (elapsed >= 260) pressed.delete(id);
          else
            depth =
              elapsed < 30
                ? Math.sin((Math.PI * elapsed) / 60)
                : elapsed < 55
                  ? 1
                  : Math.exp(-(elapsed - 55) / 50) *
                    Math.cos((elapsed - 55) / 45);
        }
        key.position.y = rest.get(id)! - depth * 0.16;
      }
    }
    try {
      renderer.render(scene, camera);
    } catch (error) {
      if (!onError || capture) throw error;
      dispose();
      onError();
      return;
    }
    // ready 只保证模型已装入，实时画布要等这一帧绘制成功才可覆盖静图。
    if (onFirstRender) {
      const notify = onFirstRender;
      onFirstRender = undefined;
      notify();
    }
  }

  // 影棚由调用方显式截帧。实时模式只在状态变化、播放或按键回弹时重绘。
  function invalidate() {
    if (disposed || !model || capture || frame !== undefined) return;
    frame = requestAnimationFrame(() => {
      frame = undefined;
      renderOnce();
      if ((!overhead && active && !reducedMotion) || pressed.size) invalidate();
    });
  }

  function reframe() {
    if (!model) return;
    frameCamera(
      camera,
      aspect,
      board.caseBounds,
      model.group.position.y,
      yaw,
      elevation,
      zoom,
    );
    invalidate();
  }

  async function updateAppearance(next: AppearanceInput) {
    if (disposed) return;
    const request = ++revision;
    const normalized = normalizeAppearance3D(next);
    const signature = JSON.stringify(normalized);
    if (current === signature) return;
    const nextBoard = buildBoardSpec(normalized);
    const nextModel = await buildKeyboardModel(
      nextBoard,
      normalized,
      scene.environment,
    );
    // 并发切换配色或卸载时，迟到的纹理不能替换新画面。
    if (disposed || request !== revision) {
      nextModel.dispose();
      return;
    }
    if (model) {
      scene.remove(model.group);
      model.dispose();
    }
    current = signature;
    board = nextBoard;
    model = nextModel;
    pressed.clear();
    rest.clear();
    for (const [id, obj] of model.keys) rest.set(id, obj.position.y);
    const { width, depth, tiltDeg } = board.caseBounds;
    model.group.rotation.x = overhead ? 0 : radians(tiltDeg);
    // 旋转后以脚垫的实际最低点为准，包围盒角点不能代替楔形下壳的底面。
    model.group.position.y = -new THREE.Box3().setFromObject(model.group, true)
      .min.y;
    // 旧清单或人工设置的底色只用于实时预览。静态商品卡始终使用纯白。
    scene.background = new THREE.Color(
      overhead ? "#ffffff" : normalized.studio_bg,
    );
    scene.add(model.group);
    contact.scale.set((width * 512) / 428, (depth * 224) / 160, 1);
    reframe();
  }

  function resize(width: number, height: number, dpr = 1) {
    if (disposed || width <= 0 || height <= 0) return;
    if (
      canvas.width === Math.floor(width * dpr) &&
      canvas.height === Math.floor(height * dpr) &&
      aspect === width / height
    )
      return;
    renderer.setDrawingBufferSize(width, height, dpr);
    aspect = width / height;
    reframe();
  }

  function resetView() {
    yaw = defaultYaw;
    elevation = defaultElevation;
    zoom = 1;
    reframe();
  }

  function pressKey(keyId: string) {
    if (disposed || !model || reducedMotion || mode !== "interactive") return;
    // 紧凑配列的 Esc 复用反引号槽位。
    const id = keyId === "KC_ESC" && !model.keys.has(keyId) ? "KC_GRV" : keyId;
    if (!model.keys.has(id)) return;
    pressed.set(id, performance.now());
    invalidate();
  }

  let origin: PointerEvent | undefined;
  let drag: PointerEvent | undefined;
  let orbiting = false;
  function pointerDown(event: PointerEvent) {
    if (!model || event.button !== 0 || drag) return;
    origin = drag = event;
    orbiting = false;
    canvas.setPointerCapture(event.pointerId);
  }
  function moved(event: PointerEvent) {
    return (
      !origin ||
      Math.hypot(
        event.clientX - origin.clientX,
        event.clientY - origin.clientY,
      ) > 6
    );
  }
  function tap(event: PointerEvent) {
    const rect = canvas.getBoundingClientRect();
    const ray = new THREE.Raycaster();
    ray.setFromCamera(
      new THREE.Vector2(
        (2 * (event.clientX - rect.left)) / rect.width - 1,
        1 - (2 * (event.clientY - rect.top)) / rect.height,
      ),
      camera,
    );
    const hit = ray.intersectObject(model.group)[0];
    if (!hit) return;
    for (const [id, key] of model.keys) {
      if (key.getObjectById(hit.object.id)) {
        pressKey(id);
        onKeyPress?.(id);
        break;
      }
    }
  }
  function pointerMove(event: PointerEvent) {
    if (drag?.pointerId !== event.pointerId) return;
    if (!orbiting) {
      if (!moved(event)) return;
      orbiting = true;
      onDragChange?.(true);
    }
    yaw -= (event.clientX - drag.clientX) * 0.009;
    elevation = THREE.MathUtils.clamp(
      elevation + (event.clientY - drag.clientY) * 0.008,
      radians(16),
      radians(82),
    );
    drag = event;
    reframe();
  }
  function pointerUp(event: PointerEvent) {
    if (event.pointerId !== drag?.pointerId) return;
    const click = event.type === "pointerup" && !orbiting && !moved(event);
    origin = drag = undefined;
    if (orbiting) onDragChange?.(false);
    orbiting = false;
    if (click) tap(event);
  }
  function zoomBy(factor: number) {
    zoom = THREE.MathUtils.clamp(zoom * factor, 0.7, 1.85);
    reframe();
  }
  function wheel(event: WheelEvent) {
    event.preventDefault();
    zoomBy(Math.exp(-event.deltaY * 0.001));
  }

  const events = new AbortController();
  const oldTouchAction = canvas.style.touchAction;
  function dispose() {
    if (disposed) return;
    disposed = true;
    if (frame !== undefined) cancelAnimationFrame(frame);
    events.abort();
    if (orbiting) onDragChange?.(false);
    if (drag && canvas.hasPointerCapture(drag.pointerId))
      canvas.releasePointerCapture(drag.pointerId);
    canvas.style.touchAction = oldTouchAction;
    model?.dispose();
    resources.dispose();
    scene.clear();
    renderer.dispose();
    // WebGLRenderer 仍有内部占位纹理。彻底归还这个专用画布的上下文。
    if (!renderer.getContext().isContextLost()) renderer.forceContextLoss();
  }

  let ready: Promise<void>;
  try {
    contact = createStudioSet(scene, renderer, resources, overhead);
    ready = updateAppearance(appearance);
    if (mode === "interactive") {
      canvas.style.touchAction = "none";
      const { signal } = events;
      canvas.addEventListener("pointerdown", pointerDown, { signal });
      canvas.addEventListener("pointermove", pointerMove, { signal });
      canvas.addEventListener("pointerup", pointerUp, { signal });
      canvas.addEventListener("pointercancel", pointerUp, { signal });
      canvas.addEventListener("lostpointercapture", pointerUp, { signal });
      canvas.addEventListener("wheel", wheel, { signal, passive: false });
      canvas.addEventListener("dblclick", resetView, { signal });
    }
  } catch (error) {
    dispose();
    throw error;
  }

  return {
    ready,
    get fallback() {
      return model.fallback;
    },
    get board() {
      return board;
    },
    updateAppearance,
    resize,
    resetView,
    zoomBy,
    pressKey,
    renderOnce,
    dispose,
    setActive(value: boolean) {
      if (active === value) return;
      if (value) start = performance.now();
      else {
        offsetMs += performance.now() - start;
      }
      active = value;
      invalidate();
    },
    setOffsetMs(value: number) {
      offsetMs = value;
      start = performance.now();
      invalidate();
    },
    setReducedMotion(value: boolean) {
      reducedMotion = value;
      if (value) pressed.clear();
      invalidate();
    },
  };
}
