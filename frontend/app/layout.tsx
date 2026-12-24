import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import { connection } from "next/server";
import { LibraryJourney } from "@/components/library-journey";
import "./globals.css";

const icon =
  "data:image/svg+xml," +
  encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" fill="#fcfbf8" rx="8"/><path d="M11 5h14v19l-2-1V7H11Z" fill="#5b9c8c"/><path d="M7 9h14v18l-7-4.5L7 27Z" fill="#15554f"/></svg>`,
  );

export const metadata: Metadata = {
  title: "拾知",
  description: "在本机查看项目的下一步、研究出处和每日简报。",
  robots: { index: false, follow: false },
  icons: { icon },
};
export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: "#fcfbf8",
};

export default async function RootLayout({
  children,
}: {
  children: ReactNode;
}) {
  await connection();
  return (
    <html lang="zh-CN">
      <body>
        <LibraryJourney>{children}</LibraryJourney>
      </body>
    </html>
  );
}
