import { BriefsPage } from "@/components/briefs";
export const metadata = { title: "按期阅读 · 拾知" };
export default async function Page({
  params,
}: {
  params: Promise<{ cutoff: string }>;
}) {
  return <BriefsPage cutoff={(await params).cutoff} />;
}
