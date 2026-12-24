// Assemble the desktop without copying the independent phone bundle or developer settings.
import {
  copyFileSync,
  cpSync,
  existsSync,
  mkdirSync,
  readFileSync,
  readdirSync,
  writeFileSync,
} from "node:fs";
import { resolve } from "node:path";

const root = import.meta.dirname;
const build = resolve(root, ".next");
const desktop = resolve(build, "standalone");
if (
  readdirSync(desktop).some(
    (name) => name === ".env" || name.startsWith(".env."),
  )
) {
  throw new Error(
    "独立构建包含本地配置。请移除前端目录中的环境文件并重新构建。",
  );
}
const assets = ["icon.svg", "phosphor-license.txt"];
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
const id = readFileSync(resolve(build, "BUILD_ID"), "utf8").trim();
if (
  !id ||
  readFileSync(resolve(desktop, ".next/BUILD_ID"), "utf8").trim() !== id
) {
  throw new Error("构建批次不一致，请重新构建。");
}
writeFileSync(resolve(build, "shizhi-ready"), id);
