/**
 * 从首次压缩前的 Git 提交读取源文件，绝不从已量化的工作树反复压缩。
 * Windows PowerShell，仓库根目录，Node 24，先按项目锁文件安装前端依赖。
 * npm.cmd install --prefix "$env:TEMP\km-glb-tools" --ignore-scripts --no-audit --no-fund @gltf-transform/core@4.2.1 @gltf-transform/extensions@4.2.1 @gltf-transform/functions@4.2.1 meshoptimizer@0.24.0 draco3dgltf@1.5.7
 * .venv\Scripts\python.exe -m backend.bench_3d_coldstart
 * 基准会先运行编码。只生成三组资产可执行 node tools/optimize_keyboard_glb.mjs
 * 如要更换原始模型提交，在基准、单独编码和安装命令后均传 --source-ref <提交>。
 * 对照确认后单独执行 node tools/optimize_keyboard_glb.mjs --install meshopt
 * 若更新已发布的模具，请同时递增 assets.ts 中 ASSET_VERSION。
 */
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";
import { GLTFLoader } from "../frontend/node_modules/three/examples/jsm/loaders/GLTFLoader.js";
import { Matrix3 } from "../frontend/node_modules/three/build/three.module.js";
import {
  boardGeometry,
  MODEL_SCALE,
  softenLip,
} from "../frontend/src/features/keyboard3d/geometry.ts";

const repo = fileURLToPath(new URL("../", import.meta.url));
const models = "frontend/public/models/keyboard3d";
const output = resolve(repo, ".local/ui/glb_bench");
const { values } = parseArgs({
  options: {
    "source-ref": {
      type: "string",
      default: "646f9ef5fcb18d4350821cce1577c70ea5e3d835",
    },
    install: { type: "string" },
  },
});
const git = (...args) =>
  execFileSync("git", args, { cwd: repo, maxBuffer: 4 << 20 });
const ref = git(
  "rev-parse",
  "--verify",
  "--end-of-options",
  values["source-ref"] + "^{commit}",
)
  .toString()
  .trim();
const paths = git("ls-tree", "-r", "--name-only", ref, "--", models)
  .toString()
  .trim()
  .split("\n")
  .filter((path) => path.endsWith(".glb"))
  .map((path) => path.slice(models.length + 1));
for (const [dir, count] of Object.entries({
  "cases/": 7,
  "keycaps/standard/": 20,
  "keycaps/moa/": 11,
})) {
  assert.equal(paths.filter((path) => path.startsWith(dir)).length, count, dir);
}
assert.equal(paths.length, 38);

function install(codec) {
  assert.ok(["meshopt", "draco"].includes(codec));
  const manifest = JSON.parse(
    readFileSync(join(output, "models.json"), "utf8"),
  );
  assert.equal(manifest.source, ref);
  // 全量预检，避免覆盖人工改动或写入半套模具。
  const files = paths.map((path) => {
    const target = join(repo, models, path);
    const current = readFileSync(target);
    const selected = readFileSync(join(output, codec, path));
    assert.ok(
      current.equals(selected) ||
        current.equals(git("show", "HEAD:" + models + "/" + path)),
      "工作树模型有改动：" + path,
    );
    return { target, selected };
  });
  for (const { target, selected } of files) writeFileSync(target, selected);
  console.log(codec, files.length);
}

// 使用与页面相同的 GLTFLoader、父节点矩阵、Float32 舍入与 u 坐标。
// 标准键帽为单图元。若将来变成多实例，拒绝把一套法线写给不同的矩阵。
async function bake(bytes, doc) {
  const { scene } = await new GLTFLoader().parseAsync(
    bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength),
    "",
  );
  scene.scale.setScalar(MODEL_SCALE);
  scene.updateMatrixWorld();
  const meshes = [];
  scene.traverse((node) => {
    if (node.isMesh) meshes.push(node);
  });
  const primitives = doc
    .getRoot()
    .listMeshes()
    .flatMap((mesh) => mesh.listPrimitives());
  assert.equal(meshes.length, 1);
  assert.equal(primitives.length, 1);
  const node = meshes[0];
  const geometry = boardGeometry(node);
  const normal = geometry.getAttribute("normal");
  const before = normal.array.slice();
  softenLip(geometry);
  const expected = normal.array.slice();
  const matrix = new Matrix3().getNormalMatrix(node.matrixWorld);
  // 法线从局部到 u 空间使用 M^(-T)，写回米制模型必须乘逆法线矩阵。
  normal.applyNormalMatrix(matrix.clone().invert());
  primitives[0].getAttribute("NORMAL").setArray(normal.array.slice());
  const asset = doc.getRoot().getAsset();
  asset.extras = { ...asset.extras, keymindSoftenLipBaked: true };

  normal.applyNormalMatrix(matrix);
  let error = 0,
    changed = 0;
  for (let i = 0; i < expected.length; ++i) {
    error = Math.max(error, Math.abs(normal.array[i] - expected[i]));
    if (
      i % 3 === 0 &&
      (before[i] !== expected[i] ||
        before[i + 1] !== expected[i + 1] ||
        before[i + 2] !== expected[i + 2])
    )
      ++changed;
  }
  assert.ok(error < 1e-6, "法线往返误差超限");
  return { vertices: normal.count, changed, error };
}

async function encode() {
  const tools = createRequire(join(tmpdir(), "km-glb-tools", "package.json"));
  const { NodeIO, Logger } = tools("@gltf-transform/core");
  const { ALL_EXTENSIONS } = tools("@gltf-transform/extensions");
  const { draco, meshopt, cloneDocument } = tools("@gltf-transform/functions");
  const { MeshoptEncoder } = tools("meshoptimizer");
  await MeshoptEncoder.ready;
  const io = new NodeIO()
    .registerExtensions(ALL_EXTENSIONS)
    .setLogger(new Logger(Logger.Verbosity.WARN))
    .registerDependencies({
      "meshopt.encoder": MeshoptEncoder,
      "draco3d.encoder": await tools("draco3dgltf").createEncoderModule(),
    });
  // medium 允许真正的 16 位法线，high 会强制使用 8 位八面体滤波。
  const precision = { quantizePosition: 16, quantizeNormal: 16 };
  const transforms = {
    meshopt: meshopt({
      ...precision,
      encoder: MeshoptEncoder,
      level: "medium",
    }),
    draco: draco({
      ...precision,
      method: "edgebreaker",
      encodeSpeed: 0,
      decodeSpeed: 5,
    }),
  };
  const baked = {};
  function save(group, path, data) {
    const file = join(output, group, path);
    mkdirSync(dirname(file), { recursive: true });
    writeFileSync(file, data);
  }
  for (const path of paths) {
    const bytes = git("show", ref + ":" + models + "/" + path);
    const doc = await io.readBinary(bytes);
    assert.equal(
      doc.getRoot().listExtensionsUsed().length,
      0,
      "请使用未压缩源文件",
    );
    save("original", path, bytes);
    if (path.startsWith("keycaps/standard/"))
      baked[path] = await bake(bytes, doc);
    // 字符和木纹均按局部坐标投影，无材质读取 Blender 的原始 UV。
    for (const mesh of doc.getRoot().listMeshes()) {
      for (const prim of mesh.listPrimitives())
        prim.getAttribute("TEXCOORD_0")?.dispose();
    }
    for (const [codec, transform] of Object.entries(transforms)) {
      const copy = cloneDocument(doc);
      await copy.transform(transform);
      const data = Buffer.from(await io.writeBinary(copy));
      const json = JSON.parse(
        data.toString("utf8", 20, 20 + data.readUInt32LE(12)),
      );
      assert.ok(
        json.extensionsRequired.includes(
          codec === "meshopt"
            ? "EXT_meshopt_compression"
            : "KHR_draco_mesh_compression",
        ),
      );
      assert.equal(
        json.asset.extras?.keymindSoftenLipBaked === true,
        path in baked,
      );
      save(codec, path, data);
    }
  }
  const checks = Object.values(baked);
  assert.ok(checks.some((check) => check.changed > 0));
  const manifest = { source: ref, paths, precision, baked };
  writeFileSync(join(output, "models.json"), JSON.stringify(manifest, null, 2));
  console.log(
    paths.length,
    "GLB,",
    checks.length,
    "baked. Max normal error:",
    Math.max(...checks.map((check) => check.error)),
  );
}

if (values.install) install(values.install);
else await encode();
