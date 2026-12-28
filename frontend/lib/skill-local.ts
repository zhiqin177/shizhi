import { z } from "zod";
import { ReadError } from "./client";
import { id, post, revision } from "./reader-data";
import type { saved } from "./read-preferences";
import {
  lookupSchema,
  validQuestion,
} from "@/components/companion-rail/contracts";

const result = z.strictObject({
  schema_version: z.literal("skill.recall.v1"),
  id,
  version: revision,
  skill_version: revision,
  sent: z.literal(false),
  answer: lookupSchema,
});
export async function localLookup(item: z.infer<typeof saved>) {
  if (
    item.skill !== "research-recall" ||
    !item.enabled ||
    !item.skill_enabled ||
    !validQuestion(item.question)
  )
    throw new ReadError("stale");
  const value = await post(
    "settings/skills/" + id.parse(item.id) + "/recall",
    result,
    {
      confirm: true,
      version: item.version,
      skill_version: item.skill_version,
      question: item.question,
    },
  );
  if (
    value.id !== item.id ||
    value.version !== item.version ||
    value.skill_version !== item.skill_version ||
    value.answer.queries[0] !== item.question
  )
    throw new ReadError("stale");
  return value.answer;
}
