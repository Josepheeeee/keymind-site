import * as THREE from "three";
import type { Appearance3D, KeyboardBoardSpec, KeySpec } from "./types";
import { getLegendAtlasCanvas } from "./legends";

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
  const light = new THREE.Color("#f1f1ed");
  const dark = new THREE.Color("#141517");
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
      // 浅键深字的小笔画经三线性采样和色调映射会发灰，先提高边缘覆盖率。
      if (uInk.g < 0.5) coverage = 1.0 - pow(max(0.0, 1.0 - coverage), 2.0);
      diffuseColor.rgb = mix(diffuseColor.rgb, uInk, coverage);
      // 只在靠近定位板的键裙底部模拟遮挡，圆肩交给棚光照明。
      float crevice = mix(0.42, 1.0, smoothstep(0.0, 0.17, vPartPosition.y));
      float grain = pbtGrainHash(floor(vPartPosition * 96.0)) - 0.5;
      diffuseColor.rgb *= crevice * (1.0 + grain * 0.016);
    `,
        )
        .replace(
          "#include <roughnessmap_fragment>",
          /* glsl */ `
      #include <roughnessmap_fragment>
      roughnessFactor = clamp(roughnessFactor + grain * 0.08, 0.04, 1.0);
    `,
        )
        .replace(
          "#include <tonemapping_fragment>",
          /* glsl */ `
      #include <tonemapping_fragment>
      // AgX 在高亮处压缩色度。沿用其亮度过渡，按入射光照下的色相还原键帽。
      const vec3 weights = vec3(0.2126, 0.7152, 0.0722);
      float lightness = dot(gl_FragColor.rgb, weights);
      vec3 lit = outgoingLight * lightness / max(dot(outgoingLight, weights), 0.0001);
      float contrast = mix(lightness, smoothstep(0.18, 0.72, lightness), 0.55);
      gl_FragColor.rgb = mix(gl_FragColor.rgb, lit, 0.9) * contrast / max(lightness, 0.0001);
    `,
        );
  };
  material.customProgramCacheKey = () => "keyboard-pbt-legend";
}

function finish(kind: string): THREE.MeshPhysicalMaterialParameters {
  switch (kind) {
    case "aluminum":
      return {
        metalness: 0.38,
        roughness: 0.34,
        clearcoat: 0.08,
        clearcoatRoughness: 0.32,
        envMapIntensity: 0.62,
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
        roughness: 0.66,
        envMapIntensity: 0.28,
        specularIntensity: 0.28,
      };
  }
}

export const screenInset = 0.07;

function paintDisplay(ctx: CanvasRenderingContext2D, aspect: number) {
  // 宽屏配列也使用方形纹理，预先补偿面板横向拉伸。
  const height = ctx.canvas.height;
  const width = height * aspect;
  ctx.scale(1 / aspect, 1);
  ctx.fillStyle = "#0b0e12";
  ctx.fillRect(0, 0, width, height);
  ctx.strokeStyle = "#1b2128";
  ctx.lineWidth = 4;
  ctx.strokeRect(5, 5, width - 10, height - 10);

  ctx.fillStyle = "#9aa4b0";
  ctx.font = '500 27px "Segoe UI", sans-serif';
  ctx.fillText("12/29", 21, 50);
  ctx.fillStyle = ctx.strokeStyle = "#4de097";
  ctx.strokeRect(width - 68, 29, 42, 21);
  ctx.fillRect(width - 23, 35, 4, 9);
  ctx.fillRect(width - 63, 34, 26, 11);

  ctx.textAlign = "center";
  ctx.fillStyle = "#f2f5f8";
  ctx.font = 'bold 50px Consolas, "Courier New", monospace';
  ctx.fillText("01:58:51", width / 2, 144, width - 28);
  ctx.font = '600 24px "Segoe UI", sans-serif';
  for (const [i, label] of ["2.4G", "WIN", "CAP"].entries()) {
    const center = width * (0.2 + 0.3 * i);
    ctx.fillStyle = "#1b2128";
    ctx.fillRect(center - 34, 194, 68, 38);
    ctx.fillStyle = i === 0 ? "#55c4a0" : "#64748b";
    ctx.fillText(label, center, 221, 60);
  }
}

export function buildMaterials(
  resources: Resources,
  board: KeyboardBoardSpec,
  appearance: Appearance3D,
  wood?: THREE.Texture,
  environment: THREE.Texture | null = null,
) {
  // 直接绑定影棚持有的贴图，避免 Three.js 用全局光强覆盖各材质的反射强度。
  const physical = (parameters: THREE.MeshPhysicalMaterialParameters) =>
    resources.track(
      new THREE.MeshPhysicalMaterial({ envMap: environment, ...parameters }),
    );
  const { case_material, case_color } = appearance;
  const frame = physical({ ...finish(case_material), color: case_color });
  if (case_material === "wood" && wood) woodGrain(frame, wood);

  const { matrixWidth, matrixDepth } = board;
  const atlas = resources.track(
    new THREE.CanvasTexture(getLegendAtlasCanvas(board)),
  );
  atlas.colorSpace = THREE.SRGBColorSpace;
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
      roughness: 0.66,
      metalness: 0,
      specularIntensity: 0.26,
      envMapIntensity: 0.48,
    });
    projectLegend(material, atlas, scale, key);
    return material;
  }

  // 定位板和轴座藏在键帽下，只有少量环境反射。
  const recessed = { envMapIntensity: 0.1, specularIntensity: 0.12 };
  const plate = physical({
    color: "#07080a",
    roughness: 0.9,
    metalness: 0.02,
    ...recessed,
  });
  const socket = physical({ color: "#0d0e10", roughness: 0.82, ...recessed });
  const knob = board.knob && {
    well: physical({ color: "#090a0c", roughness: 0.85, ...recessed }),
    barrel: physical({
      color: "#16181b",
      metalness: 0.48,
      roughness: 0.44,
      flatShading: true,
    }),
    ring: physical({ color: "#e4e7ec", metalness: 0.94, roughness: 0.16 }),
    face: physical({
      color: "#17191c",
      metalness: 0.38,
      roughness: 0.38,
      anisotropy: 0.4,
      envMapIntensity: 0.1,
      specularIntensity: 0.2,
    }),
  };
  const screen = board.screen;
  const bezel =
    screen &&
    physical({
      color: "#090b0d",
      roughness: 0.12,
      clearcoat: 0.9,
      clearcoatRoughness: 0.08,
    });
  const display =
    screen &&
    resources.track(
      new THREE.MeshBasicMaterial({
        toneMapped: false,
        map: texture(resources, 256, 256, (ctx) =>
          paintDisplay(
            ctx,
            (screen.width - 2 * screenInset) /
              (screen.height - 2 * screenInset),
          ),
        ),
      }),
    );
  return { frame, cap, plate, socket, knob, bezel, display };
}
