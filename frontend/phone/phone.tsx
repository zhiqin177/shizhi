import { VoiceCompanion, type Companion } from "./companion";
import { PhoneReader } from "./reader-screen";
import type { Reader } from "./session";
export { Unavailable } from "./reader-screen";

export function Phone({
  reader,
  companion,
}: {
  reader: Reader;
  companion?: Companion;
}) {
  // The isolated sample harness injects its own fixtures. The production
  // entry renders PhoneReader directly and never selects a sample adapter.
  return (
    <PhoneReader
      reader={reader}
      companion={
        companion
          ? ({ text, parts, jump }) => (
              <VoiceCompanion
                companion={companion}
                text={text}
                parts={parts}
                jump={jump}
              />
            )
          : undefined
      }
    />
  );
}
