// Process-local extension for the official DSH SDK profile. No credential or history API.
import {createInterface} from "node:readline";

export const name = "shizhi-local-account";
export const inject = ["deepseekAccount", "llm"];

export function apply(ctx) {
  const publish = value => process.stdout.write("SHIZHI:" + JSON.stringify(value) + "\n");
  async function check() {
    const status = (await ctx.deepseekAccount.getState()).status;
    if (status !== "credential-stored") {
      publish({status: status === "signed-out" ? "signed_out" : "unknown"});
      return;
    }
    const result = await ctx.deepseekAccount.getBalance({
      version: process.env.SHIZHI_DSH_VERSION || "0.0.0",
      locale: "zh-CN",
      timezoneOffsetSeconds: -new Date().getTimezoneOffset() * 60,
    });
    if (result?.status !== "ready") {
      publish({status: "unverified"});
      return;
    }
    const project = rows => (rows || []).map(({currency, balance}) => ({currency, balance}));
    publish({status: "verified", recharge: project(result.value), bonus: project(result.bonusWallets)});
  }
  if (process.env.SHIZHI_DSH_ACTION !== "generate") {
    check().catch(() => publish({status: "unknown"}));
    return;
  }
  // A separate, explicitly authorized process gets one single bounded data frame.
  // No agent loop, no tools, no transcript, and no automatic switch to API key billing.
  const input = createInterface({input: process.stdin, terminal: false});
  input.once("line", async line => {
    try {
      if (line.length > 24000) throw new Error();
      const {model, prompt, max_tokens, timeout} = JSON.parse(line);
      if (!/^[\w.:-]{1,128}$/.test(model) || typeof prompt !== "string" ||
          !Number.isInteger(max_tokens) || max_tokens < 1 || max_tokens > 4096 ||
          !Number.isInteger(timeout) || timeout < 1 || timeout > 180) throw new Error();
      const start = Date.now();
      let first = null, text = "", usage = {}, finish = null;
      const options = {
        provider: "deepseek-account", model,
        messages: [{role: "user", content: [{type: "text", text: prompt}]}],
        tools: [], maxTokens: max_tokens, signal: AbortSignal.timeout(timeout * 1000),
      };
      for await (const chunk of ctx.llm.stream(options)) {
        if (chunk.type === "tool-call" || chunk.type === "tool-call-delta") throw new Error();
        if (chunk.type === "text-delta") {
          first ??= Date.now() - start;
          text += chunk.text;
          if (text.length > 65536) throw new Error();
        }
        if (chunk.type === "usage") usage = chunk.usage;
        if (chunk.type === "finish") finish = chunk;
      }
      if (!text || finish?.reason?.kind !== "stop") throw new Error();
      publish({status: "complete", text, first_ms: first, request_id: finish.requestId,
        input: usage.inputTokens == null ? null : usage.inputTokens + (usage.cacheReadTokens || 0) +
          (usage.cacheWriteTokens || 0), output: usage.outputTokens});
    } catch {
      publish({status: "failed"});
    }
  });
}
