import { redirect } from "next/navigation";

// Obsolete desktop bookmarks always return to the local feed. Do not
// forward a cutoff, query string or caller-supplied destination.
export default function Page() {
  redirect("/today");
}
