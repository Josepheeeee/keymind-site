import * as THREE from "three";

export const MODEL_SCALE = 1 / 0.01905; // 米 → u，供离线烘焙与实时加载共用。

// 标准键帽的顶面和侧裙在同一位置导出了两组法线。仅过渡上沿约 0.45 mm
// 内的高光，保留 Blender 的真实曲面、间距、底部和轴心。MOA 原本就有圆肩。
export function softenLip(geometry: THREE.BufferGeometry) {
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

// KHR_mesh_quantization 会用归一化整数保存位置。直接在原数组上乘矩阵
// 会把超过 1u 的坐标截断。先还原为浮点数，再应用节点变换。
export function boardGeometry(node: THREE.Mesh) {
  const geometry = node.geometry.clone();
  const position = geometry.getAttribute("position");
  if (position.normalized) {
    const values = new Float32Array(position.count * 3);
    const point = new THREE.Vector3();
    for (let i = 0; i < position.count; ++i) {
      point.fromBufferAttribute(position, i).toArray(values, i * 3);
    }
    geometry.setAttribute("position", new THREE.BufferAttribute(values, 3));
  }
  return geometry.applyMatrix4(node.matrixWorld);
}
