import { EntryPage } from "@/components/entry";
export const metadata = { title: "资料与出处 · 拾知" };
export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  return <EntryPage id={(await params).id} />;
}
