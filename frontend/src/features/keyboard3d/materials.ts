import * as THREE from "three";
import type { Appearance3D, KeyboardBoardSpec, KeySpec } from "./types";
import { paintLegends } from "./legends";

// 图集、共享材质和实例网格均由所属模型释放，不依赖遍历场景推断所有权。
export function createResources() {
  const items = new Set<{ dispose(): void }>();
  return {
    track<T extends { dispose(): void }>(item: T) {
      items.add(item);
      return item;
    },
    dispose() {
      for (const item of items) item.dispose();
      items.clear();
    },
  };
}

type Resources = ReturnType<typeof createResources>;

// 从 F 行到空格行。高度和凹面深度以 u 为单位，顶面比例按 1u 键计算。
const profiles = {
  cherry: {
    heights: [0.49, 0.49, 0.43, 0.39, 0.41, 0.42],
    slopes: [7, 7, 3, 0, -4, -4],
    top: 0.75,
    radius: 0.09,
    dish: 0.024,
  },
  oem: {
    heights: [0.57, 0.57, 0.51, 0.46, 0.48, 0.5],
    slopes: [9, 9, 4, 0, -6, -6],
    top: 0.72,
    radius: 0.1,
    dish: 0.032,
  },
  mda: {
    heights: [0.48, 0.48, 0.43, 0.4, 0.43, 0.45],
    slopes: [5, 5, 3, 0, -3, -3],
    top: 0.82,
    radius: 0.15,
    dish: 0.04,
  },
  moa: {
    heights: [0.46, 0.46, 0.46, 0.46, 0.46, 0.46],
    slopes: [0, 0, 0, 0, 0, 0],
    top: 0.78,
    radius: 0.23,
    dish: 0.055,
  },
  xda: {
    heights: [0.37, 0.37, 0.37, 0.37, 0.37, 0.37],
    slopes: [0, 0, 0, 0, 0, 0],
    top: 0.86,
    radius: 0.13,
    dish: 0.025,
  },
  sa: {
    heights: [0.69, 0.69, 0.6, 0.53, 0.6, 0.56],
    slopes: [11, 11, 6, 0, -9, -5],
    top: 0.68,
    radius: 0.16,
    dish: 0.055,
  },
  low_profile: {
    heights: [0.25, 0.25, 0.24, 0.23, 0.23, 0.23],
    slopes: [3, 3, 1, 0, -1, -1],
    top: 0.88,
    radius: 0.08,
    dish: 0.014,
  },
};

export function keycapProfile(name: string, row: number) {
  const profile = Object.hasOwn(profiles, name)
    ? profiles[name as keyof typeof profiles]
    : profiles.cherry;
  return {
    height: profile.heights[row],
    slope: Math.tan(THREE.MathUtils.degToRad(profile.slopes[row])),
    inset: 0.46 * (1 - profile.top),
    radius: profile.radius,
    dish: profile.dish,
  };
}

function texture(
  resources: Resources,
  width: number,
  height: number,
  paint: (ctx: CanvasRenderingContext2D) => void,
) {
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("无法绘制键盘纹理");
  paint(ctx);
  const map = resources.track(new THREE.CanvasTexture(canvas));
  map.colorSpace = THREE.SRGBColorSpace;
  map.anisotropy = 4;
  return map;
}

// 下列 PBT、顶面投影与木纹着色器改编自 Hanggesimida/keyboard-designer
// keycapDyeSubMaterial.ts 和 casePaintMaterial.ts。Copyright (c) 2026 liweihang
// MIT 许可随模型保存在 public/models/keyboard3d/LICENSE-keyboard-designer.txt。
const varyings = /* glsl */ `
varying vec3 vPartPosition;
varying vec3 vPartNormal;
`;

function projectVertex(source: string) {
  return (
    varyings +
    source.replace(
      "#include <begin_vertex>",
      /* glsl */ `
    #include <begin_vertex>
    vPartPosition = transformed;
    vPartNormal = objectNormal;
  `,
    )
  );
}

function woodGrain(material: THREE.MeshPhysicalMaterial, wood: THREE.Texture) {
  wood.colorSpace = THREE.SRGBColorSpace;
  wood.wrapS = wood.wrapT = THREE.RepeatWrapping;
  material.onBeforeCompile = (shader) => {
    shader.uniforms.uWood = { value: wood };
    shader.vertexShader = projectVertex(shader.vertexShader);
    shader.fragmentShader =
      varyings +
      "uniform sampler2D uWood;\n" +
      shader.fragmentShader.replace(
        "#include <color_fragment>",
        /* glsl */ `
      #include <color_fragment>
      vec3 weights = pow(abs(normalize(vPartNormal)), vec3(4.0));
      weights /= max(dot(weights,vec3(1.0)),0.0001);
      vec3 p = vPartPosition * 0.14;
      diffuseColor.rgb *= texture2D(uWood,p.zy).rgb * weights.x +
                          texture2D(uWood,p.xz).rgb * weights.y +
                          texture2D(uWood,p.xy).rgb * weights.z;
    `,
      );
  };
  material.customProgramCacheKey = () => "keyboard-wood";
}

// 三维颜色已是线性空间，直接用相对亮度计算这颗键帽上两种油墨的对比度。
function legendInk(background: THREE.Color) {
  function luminance({ r, g, b }: THREE.Color) {
    return 0.2126 * r + 0.7152 * g + 0.0722 * b + 0.05;
  }
  const light = new THREE.Color("#f4f3ef");
  const dark = new THREE.Color("#1a1c1f");
  const bg = luminance(background);
  return luminance(light) / bg > bg / luminance(dark) ? light : dark;
}

function projectLegend(
  material: THREE.MeshPhysicalMaterial,
  atlas: THREE.Texture,
  scale: THREE.Vector2,
  key: KeySpec,
) {
  // GLB 模具已烘焙为 u 坐标，叠加键位中心即可还原整盘未倾斜时的投影。
  // 纵向按压不改变 XZ 采样位置，字符与键帽始终同步。
  material.onBeforeCompile = (shader) => {
    shader.uniforms.uLegendMap = { value: atlas };
    shader.uniforms.uLegendScale = { value: scale };
    shader.uniforms.uLegendOrigin = { value: new THREE.Vector2(key.x, key.y) };
    shader.uniforms.uInk = { value: legendInk(material.color) };
    shader.vertexShader = projectVertex(shader.vertexShader);
    shader.fragmentShader =
      varyings +
      /* glsl */ `
      uniform sampler2D uLegendMap;
      uniform vec2 uLegendScale;
      uniform vec2 uLegendOrigin;
      uniform vec3 uInk;
      float pbtGrainHash(vec3 p) {
        p = fract(p * 0.1031);
        p += dot(p, p.yzx + 33.33);
        return fract((p.x + p.y) * p.z);
      }
    ` +
      shader.fragmentShader
        .replace(
          "#include <map_fragment>",
          /* glsl */ `
      #include <map_fragment>
      vec3 N = normalize(vPartNormal);
      float topW = smoothstep(0.35, 0.78, N.y);
      vec2 legendUv = 0.5 + (vPartPosition.xz + uLegendOrigin) * uLegendScale;
      float coverage = texture2D(uLegendMap, legendUv).a * topW;
      // 在固定环境光和 ACES 下按色阶校准反照率，让中灰、米色和白色保持实拍层次。
      vec3 d = diffuseColor.rgb;
      diffuseColor.rgb *= 0.55 - 0.85 * d + 1.1 * d * d;
      // 浅键深字的小笔画经三线性采样和色调映射会发灰，先提高边缘覆盖率。
      if (uInk.g < 0.5) coverage = 1.0 - pow(max(0.0, 1.0 - coverage), 3.0);
      diffuseColor.rgb = mix(diffuseColor.rgb, uInk, coverage);
      // 相邻键帽遮挡了从侧面进入的棚光，越接近定位板，键裙越暗。
      float skirt = 0.14 + 0.53 * smoothstep(0.04, 0.40, vPartPosition.y);
      diffuseColor.rgb *= mix(skirt, 1.0, topW);
    `,
        )
        .replace(
          "#include <roughnessmap_fragment>",
          /* glsl */ `
      #include <roughnessmap_fragment>
      float grain = pbtGrainHash(floor(vPartPosition * 96.0));
      roughnessFactor = clamp(roughnessFactor + (grain - 0.5) * 0.10, 0.04, 1.0);
    `,
        );
  };
  material.customProgramCacheKey = () => "keyboard-pbt-legend";
}

function finish(kind: string): THREE.MeshPhysicalMaterialParameters {
  switch (kind) {
    case "aluminum":
      return {
        metalness: 0.42,
        roughness: 0.36,
        clearcoat: 0.12,
        clearcoatRoughness: 0.32,
        envMapIntensity: 0.95,
      };
    case "pc":
      return {
        transparent: true,
        opacity: 0.85,
        roughness: 0.26,
        clearcoat: 0.25,
      };
    case "acrylic":
      return {
        transparent: true,
        opacity: 0.88,
        roughness: 0.14,
        clearcoat: 0.55,
      };
    case "wood":
      return { roughness: 0.68, envMapIntensity: 0.58 };
    default:
      return {
        metalness: 0.02,
        roughness: 0.64,
        envMapIntensity: 0.55,
        specularIntensity: 0.4,
      };
  }
}

function paintDisplay(ctx: CanvasRenderingContext2D, label: string) {
  const { width, height } = ctx.canvas;
  ctx.fillStyle = "#0e1e21";
  ctx.fillRect(0, 0, width, height);
  const compact = width / height < 1.65;
  ctx.fillStyle = "#e1fff2";
  ctx.font = '600 65px "Segoe UI", Arial, sans-serif';
  ctx.textAlign = "center";
  if (compact) {
    ctx.fillText("KM", width / 2, 68);
    ctx.fillText(label.split(" ")[0], width / 2, 146);
  } else ctx.fillText(label, width / 2, 109, width * 0.9);
  ctx.fillStyle = "#304643";
  ctx.fillRect(width * 0.1, height - 34, width * 0.8, 16);
  ctx.fillStyle = "#86e8ba";
  ctx.fillRect(width * 0.1, height - 34, width * 0.6, 16);
}

export function buildMaterials(
  resources: Resources,
  board: KeyboardBoardSpec,
  appearance: Appearance3D,
  wood?: THREE.Texture,
) {
  const physical = (parameters: THREE.MeshPhysicalMaterialParameters) =>
    resources.track(new THREE.MeshPhysicalMaterial(parameters));
  const { case_material, case_color } = appearance;
  const surface = finish(case_material);
  const bodyColor = new THREE.Color(case_color);
  if (case_material === "plastic") {
    // 摄影棚色调映射会抬亮深色 ABS，浅色壳保留较多漫反射。
    const peak = Math.max(bodyColor.r, bodyColor.g, bodyColor.b);
    bodyColor.multiplyScalar(
      0.5 + 0.3 * THREE.MathUtils.smoothstep(peak, 0.4, 1),
    );
  }
  const frame = physical({ ...surface, color: bodyColor });
  const base = physical({
    ...surface,
    color: bodyColor,
    ...(case_material === "aluminum"
      ? { metalness: 0.62, roughness: 0.25 }
      : {}),
  });
  if (case_material === "wood" && wood) {
    woodGrain(frame, wood);
    woodGrain(base, wood);
  }

  const { matrixWidth, matrixDepth } = board;
  const atlas = texture(
    resources,
    4096,
    Math.round((4096 * matrixDepth) / matrixWidth),
    (ctx) => paintLegends(ctx, board),
  );
  atlas.anisotropy = 8;
  const scale = new THREE.Vector2(1 / matrixWidth, -1 / matrixDepth);
  const colors = {
    alpha: appearance.alpha_color,
    mod: appearance.mod_color,
    accent: appearance.accent_color,
  };
  function cap(key: KeySpec) {
    const color = appearance.key_colors?.[key.id] ?? colors[key.zone];
    const material = physical({
      color,
      roughness: 0.59,
      metalness: 0,
      specularIntensity: 0.25,
      envMapIntensity: 0.62,
    });
    projectLegend(material, atlas, scale, key);
    return material;
  }

  const socket = physical({ color: "#191b1c", roughness: 0.74 });
  const metal =
    board.knob &&
    physical({
      color: frame.color.clone().lerp(new THREE.Color("#aaaaa5"), 0.12),
      metalness: 0.73,
      roughness: 0.3,
      flatShading: true,
    });
  const accent =
    board.knob && physical({ color: appearance.accent_color, roughness: 0.42 });
  const screen = board.screen;
  const display =
    screen &&
    resources.track(
      new THREE.MeshBasicMaterial({
        toneMapped: false,
        map: texture(
          resources,
          Math.round((192 * screen.width) / screen.height),
          192,
          (ctx) => paintDisplay(ctx, screen.label),
        ),
      }),
    );
  return { frame, base, cap, socket, metal, accent, display };
}
