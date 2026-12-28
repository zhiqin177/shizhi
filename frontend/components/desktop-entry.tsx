"use client";

import type { ReactNode } from "react";
import { desktopDestination, type Destination } from "@/lib/reading-navigation";
import { useDeskQuery } from "./desk-navigation";
import { DailyHome } from "./daily-reading";
import { Settings } from "./daily-reading/settings";
import { Workspace } from "./work";

export function DesktopEntry({
  page,
  children,
}: {
  page: Destination;
  children?: ReactNode;
}) {
  const target = desktopDestination(page, useDeskQuery());
  if (target.kind === "reader") return <DailyHome start={target.view} />;
  if (target.kind === "management") return children;
  return (
    <Workspace section={target.panel} reading>
      <Settings fixedPanel={target.panel}>
        {target.kind === "advanced" ? children : null}
      </Settings>
    </Workspace>
  );
}
