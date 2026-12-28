import * as THREE from "three";
import { boardGeometry, MODEL_SCALE, softenLip } from "./geometry";
import { buildBoardSpec } from "./layouts";
import { modelLoader } from "./modelLoader";
import { normalizeAppearance3D } from "./types";
import type { Appearance3D, KeyboardBoardSpec, KeySpec } from "./types";

// Hanggesimida/keyboard-designer，MIT 许可随 public/models/keyboard3d 一起分发。
// 重烤模型或更新贴图时同步递增。预拉与正式加载必须使用同一缓存键。
const ASSET_VERSION = "2";
const assetUrl = (path: string) =>
  `/models/keyboard3d/${path}?v=${ASSET_VERSION}`;
type Part = { geometry: THREE.BufferGeometry; materialName: string };
const cache = new Map<string, Promise<Part[] | null>>();
let wood: Promise<THREE.Texture | undefined> | undefined;

async function parseModel(path: string) {
  const { scene, asset } = await modelLoader.loadAsync(assetUrl(path));
  const needsLip =
    path.startsWith("keycaps/standard/") &&
    asset.extras?.keymindSoftenLipBaked !== true;
  const parts: Part[] = [];
  // GLB 的脚垫、USB 开口有独立变换，且多个节点共用同一份源顶点。
  // 每个模具只在解析时烘焙一次，运行时同排同尺寸的所有按键共享几何。
  scene.scale.setScalar(MODEL_SCALE);
  scene.updateMatrixWorld();
  const originals = new Set<THREE.Material | THREE.BufferGeometry>();
  scene.traverse((node) => {
    if (!(node instanceof THREE.Mesh)) return;
    const geometry = boardGeometry(node);
    if (needsLip) softenLip(geometry);
    parts.push({ geometry, materialName: node.material.name });
    originals.add(node.material);
    originals.add(node.geometry);
  });
  for (const resource of originals) resource.dispose();
  if (!parts.length) throw new Error("模型不含可绘制网格");
  return parts;
}

function loadModel(path: string) {
  // 缓存进行中的 Promise，避免多个画布同时首次加载同一 GLB。
  let pending = cache.get(path);
  if (!pending) {
    pending = parseModel(path).catch((error) => {
      cache.delete(path);
      console.warn("键盘模具加载失败，使用备用几何", path, error);
      return null;
    });
    cache.set(path, pending);
  }
  return pending;
}

function loadWood() {
  wood ??= new THREE.TextureLoader()
    .loadAsync(assetUrl("textures/wood-grain.webp"))
    .catch((error) => {
      wood = undefined;
      console.warn("木纹加载失败，使用外壳底色", error);
      return undefined;
    });
  return wood;
}

function keycapPath(key: KeySpec, spherical: boolean) {
  const vertical = key.unitHeight === 2;
  const size = vertical
    ? "2u_Vertical"
    : String(key.unitWidth).replace(".", "_") + "u";
  if (spherical) return `keycaps/moa/MOA_${size}.glb`;
  // 小键盘 + 跨 R3/R2，竖向回车跨两个 R1。
  const row = vertical && key.rowLevel === "R3" ? "R2-R3" : key.rowLevel;
  return `keycaps/standard/${row}_${size}.glb`;
}

// 只预热 HTTP 缓存，不解析模具、不创建 GPU 对象。限制并发为两条，
// 用户已主动打开的型号由 loadModel 接管。
export async function prefetchCommonKeyboardAssets(signal?: AbortSignal) {
  const boards = [75, 80].map((layout_pct) =>
    buildBoardSpec(normalizeAppearance3D({ layout_pct })),
  );
  const paths = new Set(boards.map((board) => `cases/${board.caseModel}.glb`));
  for (const board of boards)
    for (const key of board.keys) paths.add(keycapPath(key, false));

  const queue = paths.values();
  async function fetchNext() {
    for (const path of queue) {
      if (signal?.aborted) return;
      if (cache.has(path)) continue;
      try {
        const response = await fetch(assetUrl(path), {
          priority: "low",
          signal,
        });
        await response.arrayBuffer();
      } catch {
        // 预取失败不污染 loader 的缓存，正常打开时仍可重试。
      }
    }
  }
  await Promise.all([fetchNext(), fetchNext()]);
}

const heightScales: Record<string, number> = {
  cherry: 1,
  oem: 1.12,
  sa: 1.32,
  low_profile: 0.58,
  moa: 1,
  xda: 0.8,
  mda: 0.92,
};

// 缓存只需保留有限的 CPU 模板。最后一个使用者离开时释放对应的显存。
type Shared = THREE.BufferGeometry | THREE.Texture;
const users = new WeakMap<Shared, number>();

export async function loadKeyboardAssets(
  board: KeyboardBoardSpec,
  appearance: Appearance3D,
) {
  const profile = appearance.keycap_profile;
  const spherical = ["moa", "xda", "mda"].includes(profile);
  const paths = new Set(board.keys.map((key) => keycapPath(key, spherical)));
  const [frame, caps, texture] = await Promise.all([
    loadModel(`cases/${board.caseModel}.glb`),
    Promise.all(
      [...paths].map(
        async (path) => [path, (await loadModel(path))?.[0].geometry] as const,
      ),
    ),
    appearance.case_material === "wood" ? loadWood() : undefined,
  ]);
  const geometries = new Map(caps);
  const shared = new Set<Shared>();
  for (const part of frame ?? []) shared.add(part.geometry);
  for (const geometry of geometries.values())
    if (geometry) shared.add(geometry);
  if (texture) shared.add(texture);
  for (const resource of shared)
    users.set(resource, (users.get(resource) ?? 0) + 1);

  return {
    frame,
    wood: texture,
    cap: (key: KeySpec) => geometries.get(keycapPath(key, spherical)),
    scaleY: Object.hasOwn(heightScales, profile) ? heightScales[profile] : 1,
    fallback:
      !frame ||
      caps.some(([, geometry]) => !geometry) ||
      (appearance.case_material === "wood" && !texture),
    dispose() {
      for (const resource of shared) {
        const remaining = users.get(resource)! - 1;
        if (remaining) users.set(resource, remaining);
        else {
          users.delete(resource);
          resource.dispose();
        }
      }
      shared.clear();
    },
  };
}
