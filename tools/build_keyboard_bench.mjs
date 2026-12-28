// 仅供 backend.bench_3d_coldstart 使用。三个独立入口共享真实 scene.ts，
// 只替换 GLTFLoader 适配器，防止 A/B 组也下载 Draco 或预初始化其它解码器。
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { join } from "node:path";

const root = fileURLToPath(new URL("../frontend/", import.meta.url));
const { build } = createRequire(join(root, "package.json"))("vite");
const decoders = {
  original: "",
  meshopt: `
    import { MeshoptDecoder } from "three/addons/libs/meshopt_decoder.module.js";
    modelLoader.setMeshoptDecoder(MeshoptDecoder);`,
  draco: `
    import { DRACOLoader } from "three/addons/loaders/DRACOLoader.js";
    modelLoader.setDRACOLoader(new DRACOLoader().setDecoderPath("/draco/"));`,
};

for (const [group, decoder] of Object.entries(decoders)) {
  await build({
    root,
    configFile: false,
    publicDir: false,
    logLevel: "error",
    plugins: [
      {
        name: "keyboard-benchmark-loader",
        enforce: "pre",
        load(id) {
          if (id.endsWith("/keyboard3d/modelLoader.ts")) {
            return `import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
            export const modelLoader = new GLTFLoader();
            ${decoder}`;
          }
        },
      },
    ],
    build: {
      outDir: join(root, "../.local/ui/glb_bench/bundles", group),
      emptyOutDir: false,
      rollupOptions: {
        input: join(root, "src/features/keyboard3d/scene.ts"),
        preserveEntrySignatures: "strict",
        output: { entryFileNames: "bench.js" },
      },
    },
  });
}
