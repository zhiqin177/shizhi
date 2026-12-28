import { type ComponentProps } from "react";
import { LocalReadout as Local } from "./local-readout";
import { QwenButton } from "./qwen-button";
export function LocalReadout({
  desktop = true,
  ...props
}: ComponentProps<typeof Local> & { desktop?: boolean }) {
  return (
    <>
      <Local {...props} />
      {desktop && props.text.trim() && (
        <QwenButton
          key={props.scope}
          className={props.className}
          text={props.text}
          signal={props.signal}
        />
      )}
    </>
  );
}
