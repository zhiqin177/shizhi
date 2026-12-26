"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { client, explain } from "@/lib/client";
import { BookPair, Logo } from "./brand";
import { Modal } from "./dialog";
import {
  ArrowRight,
  ArrowsClockwise,
  Key,
  ShieldCheck,
  WarningCircle,
} from "./icons";

type Connection = "checking" | "ok" | "offline";

export function Login({ demo = false }: { demo?: boolean }) {
  const input = useRef<HTMLInputElement>(null);
  const busy = useRef(false);
  const [status, setStatus] = useState<Connection>("checking");
  const [retry, setRetry] = useState(0);
  const [error, setError] = useState("");
  const [help, setHelp] = useState(false);
  const [caps, indicate] = useState(false);
  const [filled, setFilled] = useState(false);
  const [waiting, setWaiting] = useState(false);
  useEffect(() => {
    const ctrl = new AbortController();
    client
      .session(ctrl.signal)
      .then(({ authenticated }) => {
        if (ctrl.signal.aborted) return;
        if (authenticated) location.replace("/today");
        else {
          setStatus("ok");
          if (location.search === "?expired" || location.search === "?launch") {
            setError(
              location.search === "?expired"
                ? "登录已失效，请回到启动拾知的终端按回车。"
                : "这次打开请求已失效，请回到启动拾知的终端按回车。",
            );
            history.replaceState(null, "", "/login");
          }
        }
      })
      .catch(() => {
        if (!ctrl.signal.aborted) setStatus("offline");
      });
    return () => ctrl.abort();
  }, [retry]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const field = input.current;
    const code = field?.value.trim();
    if (!code || !field || busy.current || status !== "ok") return;
    field.value = "";
    busy.current = true;
    setFilled(false);
    setWaiting(true);
    setError("");
    try {
      const result = await client.login(code);
      if (result.authenticated) {
        location.replace("/today");
        return;
      }
      setError("未能登录，请重试。");
    } catch (problem) {
      const failure = explain(problem);
      if (!failure.status || failure.status >= 500) {
        try {
          if ((await client.session()).authenticated) {
            location.replace("/today");
            return;
          }
        } catch {
          setStatus("offline");
        }
      }
      setError(failure.message);
    }
    busy.current = false;
    setWaiting(false);
    field.focus();
  }

  return (
    <main className="login-layout">
      <div className="welcome">
        <div className="welcome-top flex items-center justify-between">
          <Logo />
          <span className={"service-state " + status} role="status">
            {status === "ok"
              ? "本机服务已连接"
              : status === "checking"
                ? "正在连接本机"
                : "本机服务未连接"}
          </span>
        </div>
        <section className="login-box">
          <h1>欢迎回到拾知</h1>
          <p>
            {demo
              ? "虚构体验 · 回到本次体验窗口，按回车重新打开。"
              : "回到启动拾知的终端，按回车打开工作台。也可以在此使用本机邀请码。"}
          </p>
          <form onSubmit={submit} autoComplete="off">
            <div className="flex items-center justify-between">
              <label htmlFor="invitation">本机邀请码</label>
              <button
                className="text-link"
                type="button"
                onClick={() => setHelp(true)}
              >
                在哪里看？
              </button>
            </div>
            <div className="code-box">
              <Key size={21} aria-hidden />
              <input
                id="invitation"
                ref={input}
                type="password"
                autoComplete="off"
                placeholder="输入或粘贴邀请码"
                maxLength={160}
                aria-invalid={Boolean(error)}
                aria-describedby={error ? "login-error" : undefined}
                readOnly={waiting}
                onKeyUp={(e) => indicate(e.getModifierState("CapsLock"))}
                onBlur={() => indicate(false)}
                autoCapitalize="none"
                spellCheck={false}
                onChange={(e) => {
                  setError("");
                  setFilled(!!e.target.value.trim());
                }}
              />
            </div>
            {caps && !waiting && (
              <p className="quiet" role="status">
                已开启大写锁定，请留意邀请码的大小写。
              </p>
            )}
            {error && (
              <p id="login-error" role="alert" className="error-line">
                <WarningCircle size={18} />
                {error}
              </p>
            )}
            {status === "offline" ? (
              <button
                type="button"
                className="primary"
                onClick={() => {
                  setStatus("checking");
                  setError("");
                  setRetry((old) => old + 1);
                }}
              >
                <ArrowsClockwise size={20} />
                重新连接本机
              </button>
            ) : (
              <button
                type="submit"
                className="primary"
                disabled={status !== "ok" || waiting || !filled}
              >
                {waiting ? "正在登录…" : "进入拾知"}
              </button>
            )}
          </form>
        </section>
        <div className="welcome-footer">
          <span>
            <ShieldCheck size={17} aria-hidden />
            个人资料仅保存在这台电脑上
          </span>
          <button
            type="button"
            className="text-link"
            onClick={() => setHelp(true)}
          >
            首次使用 <ArrowRight size={16} />
          </button>
        </div>
      </div>
      <BookPair />
      {help && (
        <Modal title="本机邀请码" onClose={() => setHelp(false)} variant="help">
          <h3>在这台 Mac 上打开拾知</h3>
          <p>
            启动工作台后，默认浏览器会自动进入。回到运行中的终端按回车，可重新打开。
          </p>
          <p>
            完成桌面构建后，可从项目目录运行{" "}
            <code>backend/.venv/bin/python scripts/demo_journal.py</code>{" "}
            体验虚构简报与手机配对。邀请码仅限当次使用。
          </p>
          <p>
            若要在其他浏览器手动登录，在启动拾知的终端输入 C 并回车。回到这里按
            ⌘V，再点「进入拾知」。请勿分享邀请码。
          </p>
          <button
            type="button"
            className="primary"
            onClick={() => {
              setHelp(false);
              requestAnimationFrame(() => input.current?.focus());
            }}
          >
            返回登录
          </button>
        </Modal>
      )}
    </main>
  );
}
