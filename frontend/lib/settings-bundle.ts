import { ReadError } from "./client";
import {
  readCatalog,
  reviewedChanges,
  saveCatalog,
  verifySaved,
  type ModelPatch,
  type Catalog,
} from "./settings-models";
import {
  readInput,
  setInput,
  type VoiceEngine,
  type VoiceInput,
} from "./voice-input";

export type VoicePatch = { engine: VoiceEngine; model: string };
export type Bundle = { catalog: Catalog; input?: VoiceInput };

export async function loadBundle(signal: AbortSignal): Promise<Bundle> {
  const [catalog, input] = await Promise.all([
    readCatalog(signal),
    readInput(signal).catch((error) => {
      if (error instanceof ReadError && error.code === "restricted_mode")
        return undefined;
      throw error;
    }),
  ]);
  if (input && catalog.revision !== input.config_revision)
    throw new ReadError("stale", 409);
  return { catalog, input };
}

// A successful API edit changes the configuration revision, not the task versions.
// Refuse to rebase an open form if another window also chose a model.
export function afterSetup(before: Bundle, after: Bundle, revision: string) {
  if (
    after.catalog.revision !== revision ||
    after.input?.revision !== before.input?.revision ||
    before.catalog.items.some(
      (row) =>
        after.catalog.items.find((x) => x.task === row.task)?.version !==
        row.version,
    )
  )
    throw new ReadError("stale", 409);
  return after;
}

export function taskDirty(catalog: Catalog, patch: ModelPatch) {
  return catalog.items.some(
    (i) =>
      patch[i.task] !== undefined &&
      (i.needs_confirmation || i.selected !== patch[i.task]),
  );
}
export function voiceDirty(
  input: VoiceInput | undefined,
  selection: VoicePatch | undefined,
) {
  if (!input || !selection) return false;
  return (
    selection.engine !== input.preferred ||
    (selection.engine !== "local" &&
      (!input.verified ||
        (selection.engine === "api" && selection.model.trim() !== input.model)))
  );
}

export async function saveBundle(
  { catalog, input }: Bundle,
  patch: ModelPatch,
  voice: VoicePatch | undefined,
  signal: AbortSignal,
) {
  if (!input || !voice || !voiceDirty(input, voice)) {
    await saveCatalog(catalog, patch);
    return "模型偏好已保存。";
  }
  const changes = taskDirty(catalog, patch)
    ? reviewedChanges(catalog, patch)
    : undefined;
  await setInput(input, voice.engine, voice.model, signal, changes);
  if (changes) verifySaved(changes, await readCatalog(signal));
  return voice.engine === "local"
    ? "偏好已保存，语音输入使用本机。"
    : "测试短句转写正确，已保存模型偏好。";
}
