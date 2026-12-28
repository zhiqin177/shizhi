import { DesktopEntry } from "@/components/desktop-entry";
import { BookmarksPage } from "@/components/bookmarks";
export const metadata = { title: "我的收藏 · 拾知" };
export default function Page() {
  return (
    <DesktopEntry page="bookmarks">
      <BookmarksPage />
    </DesktopEntry>
  );
}
