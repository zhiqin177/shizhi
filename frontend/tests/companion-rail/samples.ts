import type {
  CompanionPin,
  Current,
  Turn,
  Topic,
  Cite,
  Topics,
} from "@/components/companion-rail/contracts";

export const key = (n: number) => n.toString(16).padStart(32, "0");
export const pin: CompanionPin = {
  id: key(10),
  version: 1,
  label: "虚构手记",
  scope: "paragraph",
};
export const another: CompanionPin = { ...pin, id: key(11), label: "另一段" };
export const empty: Current = {
  schema_version: "reading.space.v1",
  version: 1,
  title: "",
  dialogue: null,
  sources: [],
};
export const quote = "原句。";
export const span = {
  start: 5,
  end: 8,
  utf16_start: 6,
  utf16_end: 9,
  quote,
  before: "",
  after: "",
};
export const sampleCite: Cite = {
  id: key(1),
  edition_id: key(2),
  version: 1,
  title: "虚构手记",
  project_id: null,
  start: 5,
  end: 8,
  quote,
};
export const sampleTopic: Topic = {
  id: key(4),
  version: 2,
  title: "虚构手记",
  available: true,
  current: false,
  has_draft: false,
  first_question: "原句在哪？",
  latest_question: "原句在哪？",
};
export const topics: Topics = {
  schema_version: "reading.session.topics.v1",
  version: 1,
  items: [sampleTopic],
  more: false,
};
export const turn = (number = 1): Turn => ({
  id: key(number + 50),
  number,
  question: "原句在哪？",
  message: "找到相关原句。",
  status: "excerpt",
  citation: span,
  origin_kind: "original",
  created_at: 100 + number,
  sources: [],
  scope: number === 1 ? "paragraph" : "follow_up",
});

export function current(count = 1, offset = 0): Current {
  return {
    ...empty,
    version: count + 1,
    title: "虚构手记",
    dialogue: {
      id: key(4),
      version: count + 1,
      updated_at: 100 + count,
      created_at: 100,
      schema_version: "companion.v1",
      processing: "local",
      turn_count: count,
      scope: count === 1 ? "paragraph" : "follow_up",
      draft: "",
      has_draft: false,
      pin: {
        id: pin.id,
        version: pin.version,
        created_at: 100,
        schema_version: "reading.v1",
        reference: {
          id: key(1),
          edition_id: key(2),
          version: 1,
          start: 5,
          end: 8,
        },
        kind: "original",
        current_version: 1,
        span,
        figures: [],
      },
      turns: Array.from({ length: Math.min(20, count - offset) }, (_, i) =>
        turn(count - offset - i),
      ).reverse(),
      more: count - offset > 20,
    },
  };
}

export function success(data: unknown) {
  return Response.json(data);
}
export function failure(status: number, code = "failure") {
  return Response.json(
    { error: { code, message: "不得展示内部报错" } },
    { status },
  );
}
