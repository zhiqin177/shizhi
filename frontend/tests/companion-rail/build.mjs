// Ephemeral test build. Does not add a Next route or change its configuration.
import { build } from "vite";
import process from "node:process";
import { resolve } from "node:path";

const root = import.meta.dirname;
if (!process.argv[2]) throw new Error("请指定隔离验证目录");
await build({
  root,
  configFile: false,
  publicDir: false,
  logLevel: "error",
  resolve: { alias: { "@": resolve(root, "../..") } },
  css: { postcss: { plugins: [] } },
  build: {
    outDir: resolve(process.argv[2]),
    emptyOutDir: false,
    assetsInlineLimit: 0,
  },
});
