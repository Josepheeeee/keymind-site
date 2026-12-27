import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import type { Appearance3D, KeyboardBoardSpec, KeySpec } from "./types";

// Hanggesimida/keyboard-designer，MIT 许可随 public/models/keyboard3d 一起分发。
const root = "/models/keyboard3d/";
const MX_PITCH_METERS = 0.01905;
const MODEL_SCALE = 1 / MX_PITCH_METERS;
const loader = new GLTFLoader();
type Part = { geometry: THREE.BufferGeometry; materialName: string };
const cache = new Map<string, Promise<Part[] | null>>();
let wood: Promise<THREE.Texture | undefined> | undefined;

// 标准键帽的顶面和侧裙在同一位置导出了两组法线。仅过渡上沿约 0.45 mm
// 内的高光，保留 Blender 的真实曲面、间距、底部和轴心。MOA 原本就有圆肩。
function softenLip(geometry: THREE.BufferGeometry) {
  const { position, normal } = geometry.attributes;
  const first = new Map<string, THREE.Vector3>();
  const seams: { point: THREE.Vector3; direction: THREE.Vector3 }[] = [];
  const point = new THREE.Vector3();
  const direction = new THREE.Vector3();
  const upper: number[] = [];
  for (let i = 0; i < position.count; i++) {
    if (position.getY(i) < 0.15 || normal.getY(i) < 0) continue;
    upper.push(i);
    point.fromBufferAttribute(position, i);
    direction.fromBufferAttribute(normal, i);
    const id = point
      .toArray()
      .map((n) => n.toFixed(5))
      .join(",");
    const other = first.get(id);
    if (!other) first.set(id, direction.clone());
    else if (Math.abs(other.y - direction.y) > 0.2) {
      seams.push({
        point: point.clone(),
        direction: direction.clone().add(other).normalize(),
      });
    }
  }
  const radius = 0.00045 * MODEL_SCALE;
  for (const i of upper) {
    point.fromBufferAttribute(position, i);
    let closest = radius * radius;
    let target: THREE.Vector3 | undefined;
    for (const seam of seams) {
      const distance = point.distanceToSquared(seam.point);
      if (distance < closest) {
        closest = distance;
        target = seam.direction;
      }
    }
    if (!target) continue;
    const weight =
      1 - THREE.MathUtils.smoothstep(Math.sqrt(closest), 0, radius);
    direction.fromBufferAttribute(normal, i).lerp(target, weight).normalize();
    normal.setXYZ(i, direction.x, direction.y, direction.z);
  }
}

async function parseModel(path: string) {
  const { scene } = await loader.loadAsync(root + path);
  const parts: Part[] = [];
  // GLB 的脚垫、USB 开口有独立变换，且多个节点共用同一份源顶点。
  // 每个模具只在解析时烘焙一次，运行时同排同尺寸的所有按键共享几何。
  scene.scale.setScalar(MODEL_SCALE);
  scene.updateMatrixWorld();
  const originals = new Set<THREE.Material | THREE.BufferGeometry>();
  scene.traverse((node) => {
    if (!(node instanceof THREE.Mesh)) return;
    const geometry = node.geometry.clone().applyMatrix4(node.matrixWorld);
    if (path.startsWith("keycaps/standard/")) softenLip(geometry);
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
    .loadAsync(root + "textures/wood-grain.webp")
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
