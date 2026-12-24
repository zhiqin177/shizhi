import { createRoot } from "react-dom/client";
import { flushSync } from "react-dom";
import { Reader } from "./session";
import { parseOffer } from "./transport";
import { pageFor } from "./route";
import { Phone, Unavailable } from "./phone";
import "./mobile.css";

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
  const reader = new Reader(pageFor(location.hash));
  const channel =
    typeof BroadcastChannel !== "undefined"
      ? new BroadcastChannel("shizhi-reader-session")
      : null;
  channel?.addEventListener("message", (e) => {
    if (typeof e.data === "string") reader.invalidate(e.data);
  });
  root.render(<Phone reader={reader} />);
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
    if (document.hidden) reader.hide();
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
