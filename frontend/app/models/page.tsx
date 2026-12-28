import { DesktopEntry } from "@/components/desktop-entry";
import { ModelTasks } from "@/components/models";
export const metadata = { title: "模型与授权 · 拾知" };
export default function Page() {
  return (
    <DesktopEntry page="models">
      <ModelTasks />
    </DesktopEntry>
  );
}
