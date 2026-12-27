import * as THREE from "three";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import { loadKeyboardAssets } from "./assets";
import { buildMaterials, createResources, keycapProfile } from "./materials";
import type { Appearance3D, KeyboardBoardSpec, KeySpec } from "./types";

// 离线或模具损坏时，仅为缺失的尺寸绘制简化键帽。
function fallbackCap(key: KeySpec, profile: string) {
  const { height, slope, inset, radius, dish } = keycapProfile(
    profile,
    key.row,
  );
  const positions: number[] = [];
  const indices: number[] = [];
  const steps = 4;
  const count = (steps + 1) * 4;

  function ring(margin: number, y: number, round: number, scale = 1) {
    const start = positions.length / 3;
    for (let i = 0; i < count; i++) {
      const corner = Math.floor(i / (steps + 1));
      const angle = ((corner + (i % (steps + 1)) / steps) * Math.PI) / 2;
      const x =
        scale *
        ((key.width / 2 - margin - round) *
          (corner === 1 || corner === 2 ? -1 : 1) +
          round * Math.cos(angle));
      const z =
        scale *
        ((key.height / 2 - margin - round) * (corner < 2 ? 1 : -1) +
          round * Math.sin(angle));
      positions.push(x, y > 0.05 ? y - slope * z : y, z);
      if (start > 0) {
        const a = start + i;
        const b = start + ((i + 1) % count);
        indices.push(a - count, a, b - count, a, b, b - count);
      }
    }
  }

  ring(0.012, 0, 0.075);
  ring(0, 0.03, 0.085);
  ring(inset - 0.038, height - 0.056, radius + 0.025);
  ring(inset - 0.025, height - 0.018, radius + 0.018);
  ring(inset, height, radius);
  ring(inset, height - 0.7 * dish, radius, 0.56);
  const center = positions.length / 3;
  positions.push(0, height - dish, 0);
  for (let i = 0; i < count; ++i) {
    indices.push(
      center,
      center - count + ((i + 1) % count),
      center - count + i,
    );
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute(
    "position",
    new THREE.Float32BufferAttribute(positions, 3),
  );
  geometry.setIndex(indices);
  geometry.computeVertexNormals();
  return geometry;
}

function caseFrame({ width, depth, bezel }: KeyboardBoardSpec["caseBounds"]) {
  function rounded(path: THREE.Path, margin: number, r: number) {
    const x = width / 2 - margin;
    const y = depth / 2 - margin;
    path.moveTo(-x + r, -y);
    path.lineTo(x - r, -y);
    path.quadraticCurveTo(x, -y, x, -y + r);
    path.lineTo(x, y - r);
    path.quadraticCurveTo(x, y, x - r, y);
    path.lineTo(-x + r, y);
    path.quadraticCurveTo(-x, y, -x, y - r);
    path.lineTo(-x, -y + r);
    path.quadraticCurveTo(-x, -y, -x + r, -y);
  }
  const shape = new THREE.Shape();
  const opening = new THREE.Path();
  rounded(shape, 0.045, 0.2);
  rounded(opening, bezel - 0.045, 0.15);
  shape.holes.push(opening);
  return new THREE.ExtrudeGeometry(shape, {
    depth: 0.45,
    bevelSize: 0.045,
    bevelThickness: 0.045,
    bevelSegments: 3,
    curveSegments: 5,
  }).rotateX(-Math.PI / 2);
}

function caseBase({ width, depth, tiltDeg }: KeyboardBoardSpec["caseBounds"]) {
  // 上盖随键盘倾斜，下壳底面反向补偿，确保整条底边与桌面接触。
  const base = new RoundedBoxGeometry(width - 0.08, 0.6, depth - 0.08, 3, 0.1);
  const vertices = base.attributes.position;
  const slope = Math.tan(THREE.MathUtils.degToRad(tiltDeg));
  for (let i = 0; i < vertices.count; ++i) {
    const y = vertices.getY(i);
    if (y < 0) vertices.setY(i, y - (depth / 2 - vertices.getZ(i)) * slope);
  }
  return base;
}

export async function buildKeyboardModel(
  board: KeyboardBoardSpec,
  appearance: Appearance3D,
) {
  const group = new THREE.Group();
  const keys = new Map<string, THREE.Object3D>();
  const resources = createResources();
  const { track, dispose } = resources;
  function mesh(
    geometry: THREE.BufferGeometry,
    material: THREE.Material,
    x: number,
    y: number,
    z: number,
  ) {
    const mesh = new THREE.Mesh(geometry, material);
    mesh.position.set(x, y, z);
    mesh.receiveShadow = mesh.castShadow = true;
    group.add(mesh);
    return mesh;
  }
  function part(
    geometry: THREE.BufferGeometry,
    material: THREE.Material,
    x: number,
    y: number,
    z: number,
  ) {
    return mesh(track(geometry), material, x, y, z);
  }
  try {
    const { caseBounds, screen, knob } = board;
    const { width, depth, bezel } = caseBounds;
    const assets = track(await loadKeyboardAssets(board, appearance));
    const materials = buildMaterials(resources, board, appearance, assets.wood);
    const plate = track(
      new THREE.MeshStandardMaterial({ color: "#16181c", roughness: 0.72 }),
    );
    // 原始外壳已包含按真实开口切割的定位板、脚垫和 USB 接口。
    if (assets.frame) {
      for (const { geometry, materialName } of assets.frame) {
        const material =
          materialName === "CaseBody_Anodized_Navy"
            ? materials.frame
            : materialName === "CaseEdge_Anodized"
              ? materials.base
              : materialName === "Plate_Dark_Satin"
                ? plate
                : materials.socket;
        mesh(geometry, material, 0, 0, 0).name = materialName;
      }
    } else {
      part(caseBase(caseBounds), materials.frame, 0, -0.735, 0);
      part(caseFrame(caseBounds), materials.frame, 0, -0.39, 0);
      part(
        new THREE.BoxGeometry(width - bezel, 0.15, depth - bezel),
        plate,
        0,
        -0.364,
        0,
      );
    }

    const switches = track(
      new THREE.InstancedMesh(
        track(new THREE.BoxGeometry(0.54, 0.23, 0.54)),
        materials.socket,
        board.keys.length,
      ),
    );
    const matrix = new THREE.Matrix4();
    board.keys.forEach((key, index) => {
      switches.setMatrixAt(index, matrix.makeTranslation(key.x, -0.175, key.y));
      const geometry = assets.cap(key);
      const cap = mesh(
        geometry ?? track(fallbackCap(key, appearance.keycap_profile)),
        materials.cap(key),
        key.x,
        0,
        key.y,
      );
      if (geometry) cap.scale.y = assets.scaleY;
      cap.name = key.id;
      keys.set(key.id, cap);
    });
    group.add(switches);
    if (knob && materials.metal && materials.accent) {
      const { x, y, radius, height } = knob;
      const top = height;
      part(
        new THREE.CylinderGeometry(radius, radius, 0.34, 48),
        materials.socket,
        x,
        -0.13,
        y,
      );
      part(
        new THREE.CylinderGeometry(radius, radius, 0.05, 48),
        materials.accent,
        x,
        0.065,
        y,
      );
      // 交错内外半径形成实体滚花，在斜视角下也能看到细齿高光。
      const segments = 64;
      const grip = new THREE.CylinderGeometry(
        radius,
        radius,
        height - 0.14,
        segments,
        1,
        true,
      );
      const vertices = grip.attributes.position;
      for (let i = 0; i < vertices.count; i++) {
        if ((i % (segments + 1)) % 2)
          vertices.setXYZ(
            i,
            vertices.getX(i) * 0.945,
            vertices.getY(i),
            vertices.getZ(i) * 0.945,
          );
      }
      part(grip, materials.metal, x, top - height / 2 + 0.02, y);
      // 车削边缘的细槽让金属顶盖在不同俯仰角下都能捕捉到轮廓光。
      const lid = [
        [radius, -0.05],
        [radius - 0.04, 0],
        [radius - 0.065, 0],
        [radius - 0.08, -0.024],
        [radius - 0.105, -0.008],
        [0, -0.008],
      ].map(([r, h]) => new THREE.Vector2(r, h));
      part(new THREE.LatheGeometry(lid, segments), materials.metal, x, top, y);
      part(
        new RoundedBoxGeometry(0.035, 0.012, 0.145, 1, 0.006),
        materials.socket,
        x,
        top - 0.005,
        y - radius * 0.53,
      );
    }
    if (screen && materials.display) {
      const { x, y, width, height } = screen;
      part(
        new RoundedBoxGeometry(width, 0.49, height, 3, 0.085),
        materials.socket,
        x,
        -0.045,
        y,
      );
      const panel = part(
        new THREE.PlaneGeometry(width - 0.14, height - 0.14).rotateX(
          -Math.PI / 2,
        ),
        materials.display,
        x,
        0.202,
        y,
      );
      panel.receiveShadow = panel.castShadow = false;
    }
    return { group, keys, dispose, fallback: assets.fallback };
  } catch (error) {
    dispose();
    throw error;
  }
}
