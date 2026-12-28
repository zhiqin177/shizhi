import { DesktopEntry } from "@/components/desktop-entry";
import { LibraryPage } from "@/components/library";
export const metadata = { title: "知识库 · 拾知" };
export default function Page() {
  return (
    <DesktopEntry page="library">
      <LibraryPage />
    </DesktopEntry>
  );
}
