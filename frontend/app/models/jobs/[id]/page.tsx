import { JobPage } from "@/components/job";
export const metadata = { title: "任务详情 · 拾知" };
export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  return <JobPage id={(await params).id} />;
}
