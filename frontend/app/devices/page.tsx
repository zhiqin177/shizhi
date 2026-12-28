import { DesktopEntry } from "@/components/desktop-entry";
import { DeviceManagement } from "@/components/devices";
export const metadata = { title: "手机访问 · 拾知" };
export default function Page() {
  return (
    <DesktopEntry page="devices">
      <DeviceManagement />
    </DesktopEntry>
  );
}
