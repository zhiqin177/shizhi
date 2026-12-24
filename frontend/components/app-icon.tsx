"use client";

import Image from "next/image";
import { useState, type ReactNode } from "react";

export function AppIcon({
  icon,
  children,
}: {
  icon?: string | null;
  children: ReactNode;
}) {
  const [unavailable, failed] = useState<string | null>(null);
  if (!icon || icon === unavailable) return <>{children}</>;
  return (
    <Image
      alt=""
      aria-hidden
      unoptimized
      loading="eager"
      draggable={false}
      width={44}
      height={44}
      className="installed-icon"
      src={"data:image/png;base64," + icon}
      onError={() => failed(icon)}
    />
  );
}
