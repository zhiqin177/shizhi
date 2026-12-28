import { DesktopEntry } from "@/components/desktop-entry";
import { ReadingProjectsPage } from "@/components/projects";
export const metadata = { title: "项目跟进 · 拾知" };
export default function Page() {
  return (
    <DesktopEntry page="projects">
      <ReadingProjectsPage />
    </DesktopEntry>
  );
}
