import {
  recipeSchema,
  type Evidence,
  type Method,
  type Recipe,
} from "./journal";
export type MethodForm = Omit<Recipe, "steps"> & { steps: string };
export function draftMethod(
  initial: Method | undefined,
  article: Evidence,
): MethodForm {
  return initial
    ? {
        title: initial.title,
        applies: initial.applies,
        limit: initial.limit,
        steps: initial.steps.join("\n"),
        example: initial.example,
        template: initial.template,
      }
    : {
        title: article.title,
        applies: "",
        limit: "",
        steps: "",
        example: "",
        template: "",
      };
}
export function collectMethod(d: MethodForm) {
  const shape = {
    title: d.title.trim(),
    applies: d.applies.trim(),
    limit: d.limit.trim(),
    example: d.example.trim(),
    template: d.template.trim(),
    steps: d.steps
      .split(/\r?\n/)
      .map((s) => s.trim())
      .filter(Boolean),
  };
  if (shape.steps.length < 2 || shape.steps.length > 8)
    return { error: "请把步骤分成 2 到 8 行，每行一步。" } as const;
  if (shape.template.length < 8 || shape.template.length > 1200)
    return { error: "可复用模板需要 8 到 1200 个字。" } as const;
  const parsed = recipeSchema.safeParse(shape);
  return parsed.success
    ? ({ value: parsed.data } as const)
    : ({ error: "请填完方法内容，每个字段和每步限 300 个字。" } as const);
}
