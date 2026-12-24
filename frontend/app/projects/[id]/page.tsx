import { ProjectPage } from "@/components/project-detail";
export const metadata = { title: "项目详情 · 拾知" };
export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  return <ProjectPage id={(await params).id} />;
}
