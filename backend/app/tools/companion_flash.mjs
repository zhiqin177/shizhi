// A single account-backed text request. No agent session or tool use.
import {createInterface} from "node:readline";

export const name = "shizhi-companion-flash";
export const inject = ["deepseekAccount", "llm"];
const model = "deepseek-flash", provider = "deepseek-account";
const publish = value => process.stdout.write("SZE:" + JSON.stringify(value) + "\n");

export function apply(ctx) {
  async function start() {
    if ((await ctx.deepseekAccount.getState()).status !== "credential-stored")
      return publish({error: "not_ready"});
    const models = await ctx.llm.listModels(provider);
    if (!models.some(item => item.id === model)) return publish({error: "model_missing"});
    const input = createInterface({input: process.stdin, terminal: false});
    input.once("line", async line => {
      input.close();
      const start = Date.now();
      let first = null, text = "", usage, finish;
      try {
        if (line.length > 17000) throw new Error();
        const {id, system, user} = JSON.parse(line);
        if (id !== 1 || typeof system !== "string" || typeof user !== "string" ||
            !user || !system || user.length > 3800 || system.length > 1500) {
          return publish({id: 1, error: "bounds", ms: Date.now() - start});
        }
        const request = {
          provider, model, system, tools: [], reasoningEffort: "low", maxTokens: 1800,
          messages: [{role: "user", content: [{type: "text", text: user}]}],
          signal: AbortSignal.timeout(45000),
        };
        for await (const chunk of ctx.llm.stream(request)) {
          if (chunk.type === "tool-call" || chunk.type === "tool-call-delta") throw new Error();
          if (chunk.type === "text-delta") {
            first ??= Date.now() - start;
            if (typeof chunk.text !== "string") throw new Error();
            text += chunk.text;
            if (text.length > 4096) throw new Error();
          }
          if (chunk.type === "usage") usage = chunk.usage;
          if (chunk.type === "finish") finish = chunk;
        }
        const status = finish?.reason?.kind;
        publish({id, text, ms: Date.now() - start, first, status,
          input: usage?.inputTokens ?? null, cached: usage?.cacheReadTokens ?? 0,
          write: usage?.cacheWriteTokens ?? 0, output: usage?.outputTokens ?? null,
          error: usage && status === "stop" ? null : "finish"});
      } catch {
        publish({id: 1, ms: Date.now() - start, error: "stream"});
      }
    });
    publish({ready: true, model});
  }
  void start().catch(() => publish({error: "startup"}));
}
