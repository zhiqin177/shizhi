import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

const here = (path: string) => fileURLToPath(new URL(path, import.meta.url));
export default defineConfig({
  root: here("./phone/"),
  publicDir: false,
  envDir: false,
  resolve: { alias: { "@": here("./") } },
  css: { postcss: { plugins: [] } },
  build: {
    target: "es2022",
    outDir: here("./.next/reader/"),
    emptyOutDir: true,
    sourcemap: false,
    modulePreload: false,
    cssCodeSplit: false,
    assetsInlineLimit: 0,
    rolldownOptions: {
      output: {
        entryFileNames: "assets/reader.js",
        assetFileNames: "assets/reader[extname]",
      },
    },
  },
});
