import {
  useMemo,
  useState,
  useSyncExternalStore,
  useLayoutEffect,
  useRef,
} from "react";
import { BookPair, IssueArt, Logo } from "@/components/brand";
import {
  ActionList,
  EditionBody,
  IssueTabs,
  NoteDetails,
  Shelf,
} from "@/components/edition";
import { Modal } from "@/components/dialog";
import {
  ArrowsClockwise,
  ArrowLeft,
  CaretRight,
  ClockCounterClockwise,
  DeviceMobile,
  Laptop,
  LinkBreak,
  Newspaper,
  PlugsConnected,
  ShieldCheck,
  SunHorizon,
  WifiSlash,
} from "@/components/icons";
import {
  dateLabel,
  hm,
  iso,
  kindNames,
  labels,
  shortDay,
  stamp,
} from "@/lib/calendar";
import { forIssue, type Edition } from "@/lib/editions";
import { readableTitle } from "@/lib/readable";
import { phoneLink, readingPath, readingTrail } from "./route";
import type { Reader, Snapshot } from "./session";
import { legacyAttribution } from "./projection";
import { Room } from "./room";
import type { ArticleCompanion } from "./article-companion";

function Guard() {
  return (
    <div className="phone-tip">
      <ShieldCheck size={19} aria-hidden />
      <div>
        <strong>手机仅可阅读</strong>
        <p>只读取电脑已授权的内容。刷新不会采集资料、修改进度或调用模型。</p>
      </div>
    </div>
  );
}
export function Unavailable({ invalid }: { invalid: boolean }) {
  return (
    <main className="pocket connect-screen">
      <Logo />
      <BookPair />
      <h1>{invalid ? "二维码无效" : "需要安全连接"}</h1>
      <p>请用系统浏览器打开电脑「手机访问」里最新的配对二维码。</p>
      <Guard />
    </main>
  );
}
function Intro({ state, reader }: { state: Snapshot; reader: Reader }) {
  const { screen, prompt, fault, busy } = state;
  const titles = {
    checking: "正在核对设备…",
    changed: "可阅读的内容已变化",
    idle: "扫码连接你的电脑",
    waiting: "在电脑上核对",
    expired: "配对已失效或被撤销",
    ended: "已退出并撤销此设备",
    unverified: "无法确认这次配对",
    storage: "无法保存设备权限",
    unavailable: "请更新系统浏览器",
    missing: state.page.view === "issue" ? "这期简报不可用" : "暂时无法读取",
    reading: "正在打开拾知…",
  };
  return (
    <main className="pocket connect-screen">
      <div className="phone-bar">
        <Logo />
        <span>
          {fault ? "未连接" : screen === "waiting" ? "等待确认" : "只读访问"}
        </span>
      </div>
      {fault ? (
        <div className="lost-line">
          <Laptop aria-hidden />
          <LinkBreak aria-hidden />
          <DeviceMobile aria-hidden />
        </div>
      ) : (
        <BookPair />
      )}
      <h1>
        {fault && screen !== "waiting" ? "暂时连不上电脑" : titles[screen]}
      </h1>
      {screen === "changed" && (
        <>
          <p role="status">
            {busy
              ? "已收起旧内容，正在重新核对…"
              : "旧内容已收起。请稍后重新核对。"}
          </p>
          {!busy && (
            <button type="button" className="primary" onClick={reader.refresh}>
              重新核对
            </button>
          )}
        </>
      )}
      {screen === "waiting" && (
        <>
          {prompt ? (
            <>
              <p>在电脑「手机访问」里输入以下数字，只在自己的电脑上填写。</p>
              <div
                className="phone-digits"
                data-private="true"
                aria-label="一次性核对数字"
              >
                {[...prompt.digits].map((d, n) => (
                  <span key={n}>{d}</span>
                ))}
              </div>
              <p className="digits-hint" role="status">
                {hm(prompt.expires_at)} 前有效，确认后自动打开。
              </p>
            </>
          ) : (
            <p>
              等待电脑确认。找不到核对数字时，请在电脑取消原配对后重新扫码。
            </p>
          )}
        </>
      )}
      {screen === "storage" && (
        <p>请允许浏览器存储设备权限，在电脑取消原配对后再扫码。</p>
      )}
      {["idle", "expired", "unverified", "ended"].includes(screen) && (
        <p>打开电脑拾知的「手机访问」，生成新的二维码，再用系统相机扫码。</p>
      )}
      {screen === "missing" &&
        (state.page.view === "issue" ? (
          <a href="#history" className="primary">
            回到往期简报
          </a>
        ) : (
          <button type="button" className="primary" onClick={reader.refresh}>
            重新读取
          </button>
        ))}
      {(screen === "missing" || fault) && state.page.view === "projects" && (
        <a className="text-link" href="#feed">
          返回阅读
        </a>
      )}
      {fault && (
        <>
          <p>
            {fault === "logout"
              ? "退出结果尚未确认，请重新连接核对。"
              : fault === "rate"
                ? "读取较频繁，请稍等一分钟。"
                : fault === "invalid"
                  ? "无法核对这次返回的内容，请重新连接。"
                  : "请确认拾知正在电脑上运行，且手机网络可用。"}
          </p>
          <button
            type="button"
            className="primary"
            disabled={busy}
            onClick={reader.refresh}
          >
            {busy ? "正在连接…" : "重新连接"}
          </button>
        </>
      )}
      <Guard />
    </main>
  );
}
function Home({ data }: { data: Edition }) {
  const [opened, open] = useState(false);
  const now = data.as_of,
    day = iso(now),
    hour = Number(hm(now).slice(0, 2));
  const due = data.actions.filter((a) => a.due === day).length;
  const latest = data.latest;
  const clip =
    data.items.find((i) => i.state === "available") ??
    data.news.find((i) => i.state === "available");
  const group =
    clip &&
    ("sources" in clip
      ? clip.category && labels[clip.category]
      : clip.kind && kindNames[clip.kind]);
  return (
    <>
      <div className="phone-greeting">
        <h1>
          {hour < 6
            ? "夜深了。"
            : hour < 12
              ? "上午好。"
              : hour < 18
                ? "下午好。"
                : "晚上好。"}
        </h1>
        <span>{dateLabel(day).replace("，星期", "  周")}</span>
      </div>
      <p className="home-line">
        {due
          ? "今天有 " + due + " 项到期。"
          : data.actions.length
            ? "有 " + data.actions.length + " 项已确认的安排。"
            : "今天暂无已确认的安排。"}
        {data.pending > 0
          ? data.pending + " 项变更待电脑核对。"
          : data.generating
            ? "新一期正在准备中。"
            : "下一期在 " + stamp(data.next_at, day) + "。"}
      </p>
      {latest ? (
        <a className="phone-cover" href={phoneLink(forIssue(latest.cutoff))}>
          <IssueArt noon={latest.kind === "noon"} />
          {iso(latest.cutoff) !== day && (
            <small>{shortDay(iso(latest.cutoff))}</small>
          )}
        </a>
      ) : (
        <div className="phone-tip">
          <Newspaper size={20} aria-hidden />
          <div>
            <strong>还没有出刊</strong>
            <p>先看看实时收录。每天 12:00 和 18:00 出刊。</p>
            <a className="text-link" href="#live">
              读实时收录 <CaretRight aria-hidden />
            </a>
          </div>
        </div>
      )}
      <div className="phone-shortcuts">
        <a href="#live">
          <ArrowsClockwise size={18} aria-hidden />
          实时收录
        </a>
        <a href="#history">
          <ClockCounterClockwise size={18} aria-hidden />
          往期简报
        </a>
      </div>
      <div className="phone-next">
        <h2>接下来</h2>
        <a className="text-link" href="#live">
          {data.actions.length > 3 ? "全部安排" : "已确认的安排"}{" "}
          <CaretRight aria-hidden />
        </a>
      </div>
      <ActionList data={data} compact />
      {clip ? (
        <button
          className="phone-lead"
          onClick={(e) => {
            e.currentTarget.focus({ preventScroll: true });
            open(true);
          }}
        >
          <span>
            <small>
              新收录 ·{" "}
              {"sources" in clip && clip.missing ? "暂无可靠回答" : group}
            </small>
            <strong>{readableTitle(clip.title, clip.excerpt)}</strong>
          </span>
          <CaretRight size={17} aria-hidden />
        </button>
      ) : (
        <a href="#live" className="phone-lead">
          <span>
            <small>实时收录</small>
            <strong>看看最近的研究和资讯</strong>
          </span>
          <CaretRight size={17} aria-hidden />
        </a>
      )}
      {opened && clip && <NoteDetails note={clip} close={() => open(false)} />}
    </>
  );
}
function Connection({
  data,
  reader,
  busy,
  offline,
}: {
  data?: Edition;
  reader: Reader;
  busy: boolean;
  offline: boolean;
}) {
  const [confirm, ask] = useState(false);
  return (
    <div className="phone-connection">
      <h1>我的连接</h1>
      <div className="lost-line">
        <Laptop aria-hidden />
        {offline ? <LinkBreak aria-hidden /> : <PlugsConnected aria-hidden />}
        <DeviceMobile aria-hidden />
      </div>
      <h2>{offline ? "暂时连不上电脑" : "已连接到拾知"}</h2>
      <p>
        {data
          ? "上次读取于 " + stamp(data.as_of) + "。"
          : "只显示电脑为这台手机开放的内容。"}
        电脑休眠或网络断开时，无法取得新内容。
      </p>
      <Guard />
      <button
        className="outline-action"
        disabled={busy}
        onClick={(e) => {
          e.currentTarget.focus({ preventScroll: true });
          ask(true);
        }}
      >
        退出并撤销此设备
      </button>
      {confirm && (
        <Modal title="退出这台手机？" onClose={() => ask(false)}>
          <p>退出后无法再查看资讯和项目进度。下次阅读需要回到电脑重新扫码。</p>
          <div className="phone-confirm">
            <button
              type="button"
              className="outline-action"
              onClick={() => ask(false)}
            >
              取消
            </button>
            <button
              type="button"
              className="primary"
              disabled={busy}
              onClick={reader.logout}
            >
              确认退出
            </button>
          </div>
        </Modal>
      )}
    </div>
  );
}
export function PhoneReader({
  reader,
  companion,
}: {
  reader: Reader;
  companion?: ArticleCompanion;
}) {
  const state = useSyncExternalStore(reader.subscribe, reader.snapshot);
  if (state.screen !== "reading")
    return <Intro state={state} reader={reader} />;
  if (state.page.view === "feed" || state.page.view === "projects")
    return (
      <>
        {state.rechecked && (
          <p className="phone-tip" role="status">
            内容有变化，已重新核对可阅读的范围。
          </p>
        )}
        <Room state={state} reader={reader} companion={companion} />
      </>
    );
  if (state.page.view === "connection" && !state.data)
    return (
      <div className="pocket phone-reader">
        <header className="phone-bar">
          <Logo />
          <a
            className="text-link"
            href={state.supportsFeed ? "#feed" : "#home"}
          >
            返回阅读
          </a>
        </header>
        <main>
          <Connection reader={reader} busy={state.busy} offline={false} />
        </main>
      </div>
    );
  if (!state.data) return <Intro state={state} reader={reader} />;
  return <Connected reader={reader} data={state.data} state={state} />;
}

// This component is unmounted on revocation or sign out. No search term,
// text, identity or scroll state is written to the phone's storage.
function Connected({
  reader,
  state,
  data: edition,
}: {
  reader: Reader;
  state: Snapshot;
  data: Edition;
}) {
  const {
    page: { view, query },
    fault,
    busy,
  } = state;
  const data = useMemo(
    () => ({
      ...edition,
      news: edition.news.map((item) => ({
        ...item,
        source: legacyAttribution(item.source),
      })),
    }),
    [edition],
  );
  const [large, size] = useState(false);
  const path = readingPath(state.page);
  const [previous, visit] = useState([path]);
  const trail = readingTrail(previous, path);
  if (trail !== previous) visit(trail);
  const positions = useRef(new Map<string, number>());
  useLayoutEffect(() => {
    const memory = positions.current;
    const saved = memory.get(path) ?? 0;
    window.scrollTo(0, saved);
    let current = window.scrollY;
    const record = () => {
      current = window.scrollY;
    };
    window.addEventListener("scroll", record, { passive: true });
    return () => {
      window.removeEventListener("scroll", record);
      memory.delete(path);
      memory.set(path, current);
      if (memory.size > 10) memory.delete(memory.keys().next().value!);
    };
  }, [path]);
  const tab =
    view === "home" ? "home" : view === "connection" ? "connection" : "brief";
  const latest = data.latest
    ? phoneLink(forIssue(data.latest.cutoff))
    : "#live";
  const history = view === "history";
  return (
    <div className="pocket phone-reader">
      <header className="phone-bar">
        {tab === "brief" ? (
          <>
            <a
              className="icon-button"
              aria-label="返回"
              href={trail.at(-2) ?? (history ? latest : "#home")}
            >
              <ArrowLeft size={20} />
            </a>
            <strong>
              {history
                ? "往期简报"
                : dateLabel(iso(data.issue?.cutoff ?? data.as_of)).replace(
                    "，星期",
                    " · 周",
                  )}
            </strong>
            <a
              className="icon-button"
              aria-label={history ? "打开最近一期" : "往期简报"}
              href={history ? latest : "#history"}
            >
              {history ? (
                <Newspaper size={21} />
              ) : (
                <ClockCounterClockwise size={21} />
              )}
            </a>
          </>
        ) : (
          <>
            <Logo />
            <a
              className={"connection-link" + (fault ? " disconnected" : "")}
              href="#connection"
            >
              {fault ? <WifiSlash size={16} aria-hidden /> : <i />}
              {fault ? "未连接" : "已连接 · 只读"}
              <CaretRight aria-hidden />
            </a>
          </>
        )}
      </header>
      {fault && (
        <section className="phone-error" aria-label="连接状态">
          <div role="status" className="phone-fault">
            <div>
              <strong>
                {fault === "invalid"
                  ? "这次内容未能核对"
                  : fault === "rate"
                    ? "请稍后再试"
                    : "暂时连不上电脑"}
              </strong>
              <p>
                仍显示 {stamp(data.as_of)} 读取的内容。
                {state.stopped ? "自动重试已停止。" : ""}
              </p>
            </div>
            <button
              type="button"
              className="text-link"
              disabled={busy}
              onClick={reader.refresh}
            >
              重新连接
            </button>
          </div>
        </section>
      )}
      {busy && (
        <div className="reader-loading" role="status">
          <ArrowsClockwise size={16} aria-hidden /> 正在读取…
        </div>
      )}
      <main key={JSON.stringify(state.page)} aria-busy={busy}>
        {state.legacyFallback && (
          <p className="phone-tip" role="status">
            当前电脑未提供新版阅读接口，仍可浏览原有简报。
          </p>
        )}
        {view === "home" ? (
          <Home data={data} />
        ) : view === "connection" ? (
          <Connection
            data={data}
            reader={reader}
            busy={busy}
            offline={!!fault}
          />
        ) : history ? (
          <>
            <h1 className="phone-sr">往期简报</h1>
            <Shelf data={data} link={phoneLink} older={!!query.before} />
          </>
        ) : (
          <>
            <h1 className="phone-sr">每日简报</h1>
            <IssueTabs data={data} link={phoneLink} />
            <EditionBody
              data={data}
              link={phoneLink}
              size={{ large, toggle: () => size(!large) }}
            />
          </>
        )}
      </main>
      <footer className="phone-status">
        <span>
          {data.last_success
            ? "电脑上次同步于 " + stamp(data.last_success, iso(data.as_of))
            : "上次读取于 " + hm(data.as_of)}
        </span>
        <button
          type="button"
          className="text-link"
          onClick={reader.refresh}
          disabled={busy}
        >
          <ArrowsClockwise aria-hidden size={16} />
          {busy ? "正在读取" : "刷新"}
        </button>
      </footer>
      <nav className="phone-nav" aria-label="阅读导航">
        {state.supportsFeed && (
          <a href="#feed">
            <SunHorizon aria-hidden size={22} />
            今日阅读
          </a>
        )}
        {state.supportsProjects && (
          <a href="#projects">
            <i aria-hidden className="pp-icon pp-folder" />
            项目进度
          </a>
        )}
        {(
          [
            [
              "home",
              state.supportsFeed ? "简报首页" : "今日",
              SunHorizon,
              "#home",
            ],
            ["brief", "简报", Newspaper, latest],
            ["connection", "连接", PlugsConnected, "#connection"],
          ] as const
        ).map(([name, title, Icon, href]) => (
          <a
            key={name}
            aria-current={name === tab ? "page" : undefined}
            href={href}
            onClick={() => {
              if (href === path) window.scrollTo(0, 0);
            }}
          >
            <Icon
              aria-hidden
              size={22}
              weight={name === tab ? "fill" : "regular"}
            />
            {title}
          </a>
        ))}
      </nav>
    </div>
  );
}
