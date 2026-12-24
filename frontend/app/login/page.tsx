import { Login } from "@/components/login";

export const metadata = { title: "登录 · 拾知" };

export default function LoginPage() {
  return <Login demo={process.env.SHIZHI_DEMO === "1"} />;
}
