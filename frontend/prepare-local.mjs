// Assemble the desktop without copying the independent phone bundle or developer settings.
import { createHash, randomUUID } from "node:crypto";
import {
  copyFileSync,
  cpSync,
  existsSync,
  lstatSync,
  mkdirSync,
  readFileSync,
  readdirSync,
  renameSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { resolve } from "node:path";

const root = import.meta.dirname;
const build = resolve(root, ".next");
const desktop = resolve(build, "standalone");
const ready = resolve(build, "shizhi-ready");
const assets = ["icon.svg", "phosphor-license.txt"];
const linkError = "本机构建目录包含链接，请使用干净的构建目录。";
// Validate before writing into the generated tree, including the portable
// manifests and copied assets. A leftover link must not redirect those writes.
if (lstatSync(build).isSymbolicLink()) throw new Error(linkError);
rmSync(ready, { force: true });
if (
  [
    desktop,
    resolve(build, "BUILD_ID"),
    resolve(build, "static"),
    resolve(root, "public"),
    ...assets.map((name) => resolve(root, "public", name)),
  ].some((path) => lstatSync(path).isSymbolicLink()) ||
  readdirSync(desktop, { recursive: true, withFileTypes: true }).some((entry) =>
    entry.isSymbolicLink(),
  )
)
  throw new Error(linkError);
const id = readFileSync(resolve(build, "BUILD_ID"), "utf8").trim();
if (
  readdirSync(desktop).some(
    (name) => name === ".env" || name.startsWith(".env."),
  )
) {
  throw new Error(
    "独立构建包含本地配置。请移除前端目录中的环境文件并重新构建。",
  );
}
mkdirSync(resolve(desktop, "public"), { recursive: true });
for (const file of assets) {
  copyFileSync(resolve(root, "public", file), resolve(desktop, "public", file));
}
cpSync(resolve(build, "static"), resolve(desktop, ".next/static"), {
  recursive: true,
});

// Next uses process.chdir(__dirname) before evaluating the generated configuration.
// Do not ship this machine's absolute source path in the generated manifests.
for (const file of ["server.js", ".next/required-server-files.json"]) {
  const path = resolve(desktop, file);
  const portable = readFileSync(path, "utf8").replaceAll(
    JSON.stringify(root),
    '"."',
  );
  if (portable.includes(root)) throw new Error("独立构建中仍有本机路径。");
  writeFileSync(path, portable);
}
const reader = ["index.html", "assets/reader.js", "assets/reader.css"];
if (!reader.every((file) => existsSync(resolve(build, "reader", file)))) {
  throw new Error("手机阅读页构建不完整。");
}
// The source launcher snapshots only the files produced by this build. An
// unrelated file placed under standalone later must never join a running app.
const files = Object.create(null);
function index(directory, prefix = "") {
  for (const entry of readdirSync(directory, { withFileTypes: true })) {
    const item = prefix + entry.name;
    const path = resolve(directory, entry.name);
    if (entry.isSymbolicLink()) throw new Error(linkError);
    if (entry.name.startsWith(".") && item !== ".next") continue;
    if (entry.isDirectory()) {
      index(path, item + "/");
      continue;
    }
    if (!entry.isFile() || entry.name.endsWith(".map")) continue;
    if (
      item !== "server.js" &&
      item !== "package.json" &&
      !assets.some((name) => item === "public/" + name)
    ) {
      // Next traces its server files from .next/ and node_modules/. Restrict
      // the manifest to traced output with a corresponding build input.
      if (
        !/^(?:\.next|node_modules)\//.test(item) ||
        !(
          item === ".next/BUILD_ID" ||
          // Keep generated SVGs in the same source-launch snapshot as their CSS.
          // Do not allow arbitrary .svg files in node_modules or server output.
          /^\.next\/static\/media\/[A-Za-z0-9_~-][A-Za-z0-9_.~-]*\.svg$/.test(
            item,
          ) ||
          /\.(?:[cm]?js|jsonc?|css|html|rsc|meta|node|dylib|wasm)$/.test(item)
        ) ||
        !lstatSync(resolve(root, item), { throwIfNoEntry: false })?.isFile()
      )
        continue;
    }
    files[item] = createHash("sha256").update(readFileSync(path)).digest("hex");
  }
}
index(desktop);
if (
  !id ||
  readFileSync(resolve(build, "BUILD_ID"), "utf8").trim() !== id ||
  readFileSync(resolve(desktop, ".next/BUILD_ID"), "utf8").trim() !== id
) {
  throw new Error("构建批次不一致，请重新构建。");
}
const manifest = resolve(build, "shizhi-runtime.json");
const pending = manifest + "." + randomUUID();
writeFileSync(pending, JSON.stringify({ format: 1, build: id, files }), {
  flag: "wx",
  mode: 0o600,
});
renameSync(pending, manifest);
writeFileSync(ready, id, { flag: "wx" });
