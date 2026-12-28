// Extra integration check. Import the existing pure allowlist, never start a
// server or send a request. An unconnected checkout should exit non-zero.
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import process from "node:process";
import { pathToFileURL, URLSearchParams } from "node:url";
import { build } from "vite";

const root = resolve(import.meta.dirname, "../..");
const options = new Set(process.argv.slice(2));
if ([...options].some((x) => !["--library", "--pins"].includes(x))) {
  throw new Error("仅支持 --library 和 --pins 两个可选参数");
}

async function readPolicy() {
  const bundle = await build({
    root,
    configFile: false,
    publicDir: false,
    logLevel: "error",
    build: {
      ssr: resolve(root, "lib/gateway.ts"),
      write: false,
      target: "node22",
    },
  });
  const output = bundle.output;
  if (output.length !== 1 || output[0].type !== "chunk" || !output[0].isEntry) {
    throw new Error("请先核对网关入口，未执行非预期的构建结果");
  }
  const scratch = await mkdtemp(join(tmpdir(), "rail-policy-"));
  try {
    const file = join(scratch, "policy.mjs");
    await writeFile(file, output[0].code, { flag: "wx", mode: 0o600 });
    return (await import(pathToFileURL(file).href)).allowed;
  } finally {
    await rm(scratch, { recursive: true, force: true });
  }
}

const allowed = await readPolicy();
const base = "/api/v1/desk/";
const session = "reading/space/sessions/";
function check(method, route) {
  const [path, query] = route.split("?");
  return {
    method,
    route: base + route,
    accepted: allowed(base + path, method, new URLSearchParams(query)),
  };
}

const calls = [
  check("GET", session + "current"),
  check("GET", session + "current?offset=20&limit=20"),
  check("GET", session + "topics?offset=0&limit=12"),
  check("GET", session + "topics?offset=12&limit=12"),
  check("POST", session + "open"),
  check("POST", session + "input"),
];
const library = [
  check("POST", "library/ask"),
  check("POST", "library/ask/reference"),
];
const pins = [check("POST", "reading/pins")];
const guards = [
  check("GET", session + "input"),
  check("GET", session + "open"),
  check("POST", session + "current"),
  check("POST", session + "input?offset=0"),
  check("GET", session + "topics?offset=1&offset=2&limit=12"),
  check("GET", session + "topics?offset=-1&limit=12"),
  check("GET", session + "current?offset=1&limit=0"),
  check("GET", session + "current?unexpected=1"),
  check("POST", "library/ask/reference?offset=0"),
];
const required = [
  ...calls,
  ...(options.has("--library") ? library : []),
  ...(options.has("--pins") ? pins : []),
];
const missing = required.filter((c) => !c.accepted).length;
const unexpected = guards.filter((c) => c.accepted).length;
process.stdout.write(
  JSON.stringify(
    {
      scope: "只核对当前组件使用的同源路径。未验证登录、后端、真实页面或整包。",
      requiredOptions: [...options],
      calls,
      library,
      pins,
      guards,
      missing,
      unexpected,
    },
    null,
    2,
  ) + "\n",
);
if (missing || unexpected) {
  process.stderr.write(
    "网关尚未满足伴读接入条件，请核对缺失项及应拒绝的请求。\n",
  );
  process.exitCode = 1;
}
