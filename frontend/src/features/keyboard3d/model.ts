import * as THREE from "three";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import { loadKeyboardAssets } from "./assets";
import {
  buildMaterials,
  createResources,
  keycapProfile,
  screenInset,
} from "./materials";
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

function roundedFrame(
  {
    width,
    depth,
    bezel,
  }: Pick<KeyboardBoardSpec["caseBounds"], "width" | "depth" | "bezel">,
  thickness = 0.45,
  bevel = 0.045,
  radius = 0.2,
  circular = false,
) {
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
  rounded(shape, bevel, radius);
  if (circular) opening.absarc(0, 0, width / 2 - bezel + bevel, 0, Math.PI * 2);
  else rounded(opening, bezel - bevel, radius * 0.75);
  shape.holes.push(opening);
  return new THREE.ExtrudeGeometry(shape, {
    depth: thickness,
    bevelSize: bevel,
    bevelThickness: bevel,
    bevelSegments: 3,
    curveSegments: circular ? 48 : 5,
  }).rotateX(-Math.PI / 2);
}

function knurledBarrel(radius: number, height: number, segments: number) {
  // 顶部一圈保持正圆，贴合切削倒角。其下每两个面组成一道滚花。
  const geometry = new THREE.CylinderGeometry(
    radius,
    radius,
    height,
    segments,
    2,
    true,
  );
  const vertices = geometry.attributes.position;
  for (let i = segments + 1; i < vertices.count; ++i) {
    const scale = (i % (segments + 1)) % 2 ? 1 - 0.01 / radius : 1;
    const y = i < 2 * (segments + 1) ? height / 2 - 0.01 : -height / 2;
    vertices.setXYZ(i, vertices.getX(i) * scale, y, vertices.getZ(i) * scale);
  }
  return geometry;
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
  environment: THREE.Texture | null = null,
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
    const materials = buildMaterials(
      resources,
      board,
      appearance,
      assets.wood,
      environment,
    );
    // 原始外壳已包含按真实开口切割的定位板、脚垫和 USB 接口。
    if (assets.frame) {
      for (const { geometry, materialName } of assets.frame) {
        const material =
          materialName === "CaseBody_Anodized_Navy" ||
          materialName === "CaseEdge_Anodized"
            ? materials.frame
            : materialName === "Plate_Dark_Satin"
              ? materials.plate
              : materials.socket;
        mesh(geometry, material, 0, 0, 0).name = materialName;
      }
    } else {
      part(caseBase(caseBounds), materials.frame, 0, -0.735, 0);
      part(roundedFrame(caseBounds), materials.frame, 0, -0.39, 0);
      part(
        new THREE.BoxGeometry(width - bezel, 0.15, depth - bezel),
        materials.plate,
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
    if (knob && materials.knob) {
      const { x, y, radius, height } = knob;
      const { well, barrel, ring, face } = materials.knob;
      const segments = 2 * 72;
      const outer = radius - 0.035;
      const inner = outer - 0.028;
      if (board.layoutKind === "75" && assets.frame) {
        // 80 键模具的独立方孔宽 21.8 mm，嵌入同色圆孔盖板。
        const size = 21.8 / 19.05;
        part(
          roundedFrame(
            { width: size, depth: size, bezel: size / 2 - radius },
            0.37,
            0.008,
            0.08,
            true,
          ),
          materials.frame,
          x,
          -0.273,
          y,
        );
      }
      part(
        new THREE.CylinderGeometry(radius, radius, 0.34, segments),
        well,
        x,
        -0.13,
        y,
      );
      const barrelHeight = height - 0.014;
      part(
        knurledBarrel(outer, barrelHeight, segments),
        barrel,
        x,
        barrelHeight / 2,
        y,
      );
      const chamfer = [
        new THREE.Vector2(outer, -0.014),
        new THREE.Vector2(outer - 0.01, -0.002),
        new THREE.Vector2(outer - 0.016, 0),
        new THREE.Vector2(inner, 0),
      ];
      part(new THREE.LatheGeometry(chamfer, segments), ring, x, height, y);
      part(
        new THREE.CircleGeometry(inner, segments).rotateX(-Math.PI / 2),
        face,
        x,
        height,
        y,
      );
    }
    if (screen && materials.display && materials.bezel) {
      const { x, y, width, height } = screen;
      part(
        roundedFrame(
          { width, depth: height, bezel: screenInset },
          0.45,
          0.012,
          0.08,
        ),
        materials.bezel,
        x,
        -0.29,
        y,
      );
      // 液晶面低于玻璃框上沿，四角藏在圆角开口内。
      const panel = part(
        new THREE.PlaneGeometry(
          width - 2 * screenInset,
          height - 2 * screenInset,
        ).rotateX(-Math.PI / 2),
        materials.display,
        x,
        0.155,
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
