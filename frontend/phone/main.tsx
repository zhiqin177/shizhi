import { createRoot } from "react-dom/client";
import { flushSync } from "react-dom";
import { Reader } from "./session";
import { parseOffer } from "./transport";
import { pageFor } from "./route";
import { PhoneReader, Unavailable } from "./reader-screen";
import { LocalCompanion } from "./local-reading";
import "./mobile.css";
import "./stream.css";

const root = createRoot(document.getElementById("root")!);

function run() {
  const pairing = location.hash.startsWith("#pair=");
  const offer = parseOffer(location.hash);
  if (pairing) history.replaceState(null, "", location.pathname);
  if (
    !window.isSecureContext ||
    !window.crypto?.subtle ||
    (pairing && !offer)
  ) {
    root.render(<Unavailable invalid={pairing && !offer} />);
    return;
  }
  // An article selection lives only in memory. A fresh page has no safe
  // identity to resume, so open the authorized list instead.
  if (location.hash === "#article") history.replaceState(null, "", "#feed");
  history.scrollRestoration = "manual";
  const reader = Reader.forDevice(pageFor(location.hash));
  const channel =
    typeof BroadcastChannel !== "undefined"
      ? new BroadcastChannel("shizhi-reader-session")
      : null;
  channel?.addEventListener("message", (e) => {
    if (typeof e.data === "string") reader.invalidate(e.data);
  });
  root.render(<PhoneReader reader={reader} companion={LocalCompanion} />);
  window.addEventListener("hashchange", () => {
    if (location.hash.startsWith("#pair=")) {
      location.reload();
      return;
    }
    void reader.navigate(pageFor(location.hash));
  });
  window.addEventListener("offline", () => reader.offline());
  window.addEventListener("online", () => {
    if (!document.hidden) void reader.resume();
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) flushSync(() => reader.hide());
    else void reader.resume();
  });
  window.addEventListener("pagehide", () => flushSync(() => reader.suspend()));
  window.addEventListener("pageshow", (e) => {
    if (e.persisted) void reader.resume();
  });
  if (document.hidden) reader.hide();
  void reader.start(offer, (id) => channel?.postMessage(id));
}
run();
