import * as THREE from "three";
import type { Keyboard3DMode, KeyboardBoardSpec } from "./types";

export const defaultYaw = THREE.MathUtils.degToRad(8);
export const defaultElevation = THREE.MathUtils.degToRad(48);

export function createKeyboardCamera(mode: Keyboard3DMode) {
  if (mode !== "studio") return new THREE.PerspectiveCamera(26, 1, 0.1, 200);
  // 俯拍时画面上方指向键盘后沿，避免默认 up 与镜头光轴平行。
  const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.1, 200);
  camera.position.set(0, 30, 0);
  camera.up.set(0, 0, -1);
  camera.lookAt(0, 0, 0);
  camera.updateMatrixWorld();
  return camera;
}

export function frameCamera(
  camera: THREE.OrthographicCamera | THREE.PerspectiveCamera,
  aspect: number,
  { width, depth, tiltDeg }: KeyboardBoardSpec["caseBounds"],
  keyBedY: number,
  yaw = defaultYaw,
  elevation = defaultElevation,
  zoom = 1,
) {
  if (camera instanceof THREE.OrthographicCamera) {
    // 默认按外壳宽度留出左右各 8%，超宽画幅则按纵向留白限制，避免裁掉边框。
    const halfWidth = Math.max(width / 0.84, (depth * aspect) / 0.86) / 2;
    camera.left = -halfWidth;
    camera.right = halfWidth;
    camera.top = halfWidth / aspect;
    camera.bottom = -camera.top;
    camera.updateProjectionMatrix();
    return;
  }

  // 实时模式沿用透视机位，按倾斜后的包围盒平移取景框。
  camera.aspect = aspect;
  const tilt = THREE.MathUtils.degToRad(tiltDeg);
  const frameTop = keyBedY + 2 / 19.05;
  const target = new THREE.Vector3(0, frameTop / 2, 0);
  camera.position
    .setFromSphericalCoords(width * 1.66, Math.PI / 2 - elevation, yaw)
    .add(target);
  camera.lookAt(target);
  camera.updateMatrixWorld();
  camera.zoom = 1;
  camera.clearViewOffset();
  const bounds = new THREE.Box2();
  for (const x of [-width / 2, width / 2]) {
    for (const z of [-depth / 2, depth / 2]) {
      // 楔形下壳的底面水平，顶面前低后高。直接用键帽最高点会在两侧留白过多。
      for (const y of [0, frameTop - z * Math.sin(tilt)]) {
        const point = new THREE.Vector3(x, y, z).project(camera);
        bounds.expandByPoint(new THREE.Vector2(point.x, point.y));
      }
    }
  }
  const center = bounds.getCenter(new THREE.Vector2());
  const size = bounds.getSize(new THREE.Vector2());
  camera.zoom = zoom * Math.min(1.65 / size.x, 1.76 / size.y);
  const w = 2 * camera.aspect;
  camera.setViewOffset(
    w,
    2,
    center.x * camera.aspect * camera.zoom,
    -center.y * camera.zoom,
    w,
    2,
  );
}
