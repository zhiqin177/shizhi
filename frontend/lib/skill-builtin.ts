import { z } from "zod";
import { ReadError } from "./client";
import { id, post, revision } from "./reader-data";
import type { catalog } from "./read-preferences";
import {
  citeSchema,
  exactRange,
  lookupSchema,
  referenceSchema,
  validQuestion,
  type Cite,
} from "@/components/companion-rail/contracts";

export type Builtin = z.infer<typeof catalog>["builtin"][number];
export type ProjectChoice = { id: string; version: number; name: string };
const root = "settings/skills/builtin/";
const required = z.string().trim().min(1);
const publicSkills = new Set([
  "ai-products",
  "model-evaluation",
  "open-technology",
  "pm-practice",
]);
const lookup = z.strictObject({
  schema_version: z.literal("skill.builtin.recall.v1"),
  skill: z.literal("research-recall"),
  version: revision,
  sent: z.literal(false),
  answer: lookupSchema,
});
const preview = z.strictObject({
  schema_version: z.literal("skill.builtin.preview.v1"),
  skill: required,
  version: revision,
  subject: required.nullable(),
  project_id: id.nullable(),
  project_version: revision.nullable(),
  recipient: required,
  scope: required,
  limits: required,
  instruction: required,
  sent: z.literal(false),
});
function check(ok: unknown): asserts ok {
  if (!ok) throw new ReadError("stale", 409);
}

export function supportedBuiltin(key: string) {
  return (
    key === "research-recall" ||
    key === "project-progress" ||
    publicSkills.has(key)
  );
}

export async function findEvidence(item: Builtin, question: string) {
  check(
    item.enabled && item.skill === "research-recall" && validQuestion(question),
  );
  const answer = await post(root + "recall", lookup, {
    skill: item.skill,
    version: item.version,
    confirm: true,
    question: question.trim(),
  });
  check(
    answer.version === item.version &&
      answer.answer.queries[0] === question.trim(),
  );
  return answer.answer;
}

export async function makeInstruction(
  item: Builtin,
  intent: { subject: string; publicOnly: boolean } | { project: ProjectChoice },
) {
  check(item.enabled);
  const project = "project" in intent ? intent.project : null;
  const subject = "subject" in intent ? intent.subject.trim() : null;
  if (project) {
    check(
      item.skill === "project-progress" &&
        id.safeParse(project.id).success &&
        revision.safeParse(project.version).success &&
        !!project.name.trim(),
    );
  } else {
    check(
      publicSkills.has(item.skill) &&
        "publicOnly" in intent &&
        intent.publicOnly === true &&
        subject &&
        validQuestion(subject),
    );
  }
  const response = await post(root + "preview", preview, {
    skill: item.skill,
    version: item.version,
    confirm: true,
    ...(project
      ? { project_id: project.id, project_version: project.version }
      : { subject, public_only: true }),
  });
  check(
    response.skill === item.skill &&
      response.version === item.version &&
      response.subject === subject &&
      response.recipient === item.recipient &&
      response.limits === item.limits &&
      response.scope ===
        (project ? item.scope + "（" + project.name + "）" : item.scope) &&
      response.project_id === (project?.id ?? null) &&
      response.project_version === (project?.version ?? null) &&
      response.instruction.includes(project?.name ?? subject ?? ""),
  );
  return response.instruction;
}

// Revalidate the exact edition and offsets on demand. Only retain a short
// window around the citation, even if the reference spans a long report.
export async function contextFor(item: Cite, signal: AbortSignal) {
  const citation = citeSchema.safeParse(item);
  check(citation.success);
  const fresh = await post(
    "library/ask/reference",
    referenceSchema,
    citation.data,
    signal,
  );
  check(
    !signal.aborted &&
      fresh.id === item.id &&
      fresh.version === item.version &&
      fresh.edition_id === item.edition_id &&
      fresh.title === item.title &&
      fresh.quote === item.quote &&
      fresh.start === item.start &&
      fresh.end === item.end,
  );
  const range = exactRange(fresh.body, {
    entryId: item.id,
    editionId: item.edition_id,
    version: item.version,
    title: item.title,
    origin: "original",
    start: item.start,
    end: item.end,
    quote: item.quote,
  });
  check(range);
  return {
    before: [...fresh.body.slice(Math.max(0, range.start - 256), range.start)]
      .slice(-128)
      .join(""),
    after: [...fresh.body.slice(range.end, range.end + 256)]
      .slice(0, 128)
      .join(""),
  };
}
