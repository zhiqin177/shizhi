import { request as httpRequest } from "node:http";

import { journalAllowed, imagePath } from "./journal-routes";
import { managementAllowed, bodyLimit, deadline } from "./management";

const API = "/api/v1/";
const objectPath = /^(?:library|jobs)\/[a-f0-9]{32}$/;
const queries: Record<string, (value: string) => boolean> = {
  limit: (value) => /^[1-9]$|^1[0-2]$/.test(value),
  readable_only: (value) => value === "true",
  cutoff: (value) => /^[1-9]\d{0,14}$/.test(value),
  offset: (value) => /^\d{1,7}$/.test(value),
  news_offset: (value) => /^\d{1,7}$/.test(value),
};
const readers: Record<string, string[]> = {
  health: [],
  session: [],
  "session/status": [],
  workspace: [],
  projects: [],
  library: ["limit", "readable_only"],
  briefs: ["cutoff", "offset", "news_offset"],
  jobs: ["limit"],
};

export function errorResponse(status: number, code: string, message: string) {
  return Response.json(
    { error: { code, message } },
    {
      status,
      headers: {
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
      },
    },
  );
}
export function localHost(host: string, port?: string) {
  return (
    /^(127\.0\.0\.1|localhost):[1-9]\d{0,4}$/.test(host) &&
    Number(host.split(":")[1]) <= 65535 &&
    (!port || host.endsWith(":" + port))
  );
}

export function allowed(path: string, method: string, search: URLSearchParams) {
  if (!path.startsWith(API)) return false;
  const name = path.slice(API.length);
  if (name.startsWith("journal/"))
    return journalAllowed(name.slice(8), method, search);
  if (name.startsWith("desk/"))
    return managementAllowed(name.slice(5), method, search);
  if (method !== "GET") {
    return (
      name === "session" && ["POST", "DELETE"].includes(method) && !search.size
    );
  }
  if (objectPath.test(name)) return !search.size;
  if (!Object.hasOwn(readers, name)) return false;
  for (const [key, value] of search) {
    if (
      !readers[name].includes(key) ||
      search.getAll(key).length !== 1 ||
      !queries[key](value)
    )
      return false;
  }
  return true;
}

type Destination = {
  base?: string;
  port?: string;
  demo: boolean;
  development?: boolean;
};

// Preserve the verified browser authority, rather than constructing a trusted origin
// from an untrusted forwarding header. The upstream socket is always IPv4 loopback.
export async function gateway(
  req: Request,
  destination: Destination,
): Promise<Response> {
  const { pathname, search, searchParams } = new URL(req.url);
  const host = req.headers.get("host") || "";
  const origin = req.headers.get("origin");
  const site = req.headers.get("sec-fetch-site");
  const write = req.method !== "GET";
  if (
    !localHost(host, destination.port) ||
    ((origin !== null || write) && origin !== "http://" + host) ||
    (site && site !== "same-origin")
  ) {
    return errorResponse(403, "invalid_origin", "请从本机拾知页面操作。");
  }
  if (!allowed(pathname, req.method, searchParams)) {
    return errorResponse(404, "not_found", "本页没有这个操作。");
  }
  const name = pathname.slice(API.length).replace(/^(desk|journal)\//, "");
  if (
    (destination.demo || destination.development) &&
    (name === "settings/source-schedules" ||
      name === "settings/voice/output" ||
      name.startsWith("settings/model-hub/") ||
      name.startsWith("reading/pins/vision/") ||
      /^reading\/project-(index|purpose)(?:\/|$)/.test(name) ||
      /^(?:settings\/api\/check$|reading\/companion\/input(?:\/|$)|(?:settings|reading)\/voice\/input$)/.test(
        name,
      ) ||
      /^(?:discovery\/locations|settings\/(?:voice(?:\/qwen)?|metered)|reading\/voice\/(?:check|transcribe|qwen\/[^/]+)|home\/organizer\/.*|reading\/companion\/model\/.*|settings\/skills\/(?:receivers(?:\/draft)?|[0-9a-f]{32}\/delivery-draft)|skill-tasks(?:\/.*)?|settings\/skills\/builtin\/(?:recall|preview))$/.test(
        name,
      ))
  ) {
    return errorResponse(403, "restricted_mode", "请在本机正式版中操作。");
  }
  const target = /^http:\/\/127\.0\.0\.1:([1-9]\d{0,4})$/.exec(
    destination.base || "",
  );
  if (!target || Number(target[1]) > 65535 || host.endsWith(":" + target[1])) {
    return errorResponse(503, "configuration", "请从拾知启动入口重新打开。");
  }
  const headers: Record<string, string> = {
    host,
    accept: imagePath.test(name) ? "image/png" : "application/json",
    "accept-encoding": "identity",
  };
  if (origin) headers.origin = origin;
  if (site) headers["sec-fetch-site"] = site;
  const key = destination.demo ? "shizhi_demo" : "shizhi_session";
  const cookie = req.headers
    .get("cookie")
    ?.split(";")
    .map((item) => item.trim())
    .find(
      (item) =>
        item.startsWith(key + "=") && /^[a-z_]+=[\w-]{1,128}$/.test(item),
    );
  if (cookie) headers.cookie = cookie;
  let body: Buffer | undefined;
  if (write) {
    if (req.headers.get("x-shizhi-action") !== "1") {
      return errorResponse(
        403,
        "missing_action_header",
        "请在拾知中重新操作。",
      );
    }
    if (
      req.headers.get("content-type")?.split(";")[0].trim().toLowerCase() !==
      "application/json"
    ) {
      return errorResponse(415, "json_only", "数据格式不符合要求。");
    }
    const size = req.headers.get("content-length");
    if (
      !size ||
      !/^\d{1,7}$/.test(size) ||
      Number(size) > bodyLimit(name, req.method) ||
      req.headers.has("transfer-encoding")
    ) {
      return errorResponse(
        413,
        "request_too_large",
        "输入内容过长或长度未知。",
      );
    }
    try {
      body = Buffer.from(await req.arrayBuffer());
    } catch {
      return errorResponse(400, "invalid_input", "请重新填写。");
    }
    if (body.length !== Number(size))
      return errorResponse(400, "invalid_length", "请求内容不完整。");
    // Connecting ordinary sources predates the desktop-only project capability.
    // Never let a nested opt-in bypass the project boundary on this shared route.
    if (
      (destination.demo || destination.development) &&
      name === "discovery/connect"
    ) {
      try {
        const data: unknown = JSON.parse(
          new TextDecoder("utf-8", { fatal: true }).decode(body),
        );
        if (!data || typeof data !== "object" || Array.isArray(data))
          return errorResponse(400, "invalid_input", "请重新选择来源。");
        if ("recognize_projects" in data && data.recognize_projects !== false)
          return errorResponse(
            403,
            "restricted_mode",
            "请在本机正式版中识别项目。",
          );
      } catch {
        return errorResponse(400, "invalid_input", "请重新选择来源。");
      }
    }
    headers["content-type"] = "application/json";
    headers["content-length"] = String(body.length);
    headers["x-shizhi-action"] = "1";
  }
  const offline = () =>
    errorResponse(503, "offline", "暂时连不上本机服务，请检查拾知启动窗口。");
  return new Promise<Response>((resolve) => {
    const upstream = httpRequest(
      {
        host: "127.0.0.1",
        port: Number(target[1]),
        path: API + name + search,
        method: req.method,
        headers,
        signal: AbortSignal.timeout(deadline(name, req.method)),
        agent: false,
      },
      (res) => {
        const type = res.headers["content-type"]
          ?.split(";")[0]
          .trim()
          .toLowerCase();
        const png = imagePath.test(name) && res.statusCode === 200;
        if (
          type !== (png ? "image/png" : "application/json") ||
          !res.statusCode ||
          (res.statusCode >= 300 && res.statusCode < 400)
        ) {
          res.resume();
          resolve(offline());
          return;
        }
        const out = new Headers({
          "Content-Type": png ? "image/png" : "application/json",
          "Cache-Control": "no-store",
          "Referrer-Policy": "no-referrer",
          "X-Content-Type-Options": "nosniff",
        });
        for (const set of res.headers["set-cookie"] || []) {
          if (set.startsWith(key + "=")) out.append("set-cookie", set);
        }
        const chunks: Buffer[] = [];
        let bytes = 0;
        res.on("data", (chunk: Buffer) => {
          bytes += chunk.length;
          if (bytes > (png ? 128 * 1024 : 12 * 1024 * 1024)) {
            res.destroy();
            resolve(offline());
          } else chunks.push(chunk);
        });
        res.on("error", () => resolve(offline()));
        res.on("end", () =>
          resolve(
            res.complete
              ? new Response(Buffer.concat(chunks), {
                  status: res.statusCode,
                  headers: out,
                })
              : offline(),
          ),
        );
      },
    );
    upstream.on("error", () => resolve(offline()));
    upstream.end(body);
  });
}
