import { ReadError } from "./client";
import { places, scanApps } from "./first-use";
import {
  decision,
  discoveryView,
  read,
  write,
  type DiscoveryView,
  type ScanLocation,
} from "./operations";
import { sameLocations, storeLocations } from "./scan-locations";

export function discoverySettings(signal: AbortSignal) {
  return read("discovery", discoveryView, signal);
}
export type ScopeDecision = "save" | "scan" | "stop";
function stale(): never {
  throw new ReadError("stale", 409);
}
export async function updateDiscovery(
  view: DiscoveryView,
  selected: ScanLocation[],
  action: ScopeDecision,
) {
  const unchanged = sameLocations(view.scan_locations, selected);
  if (
    !selected.length ||
    new Set(selected).size !== selected.length ||
    selected.some((x) => !places.some((p) => p.key === x))
  )
    stale();
  if (action === "save") return storeLocations(view, view.version, selected);
  if (action === "scan") return scanApps(view, selected);
  // Stopping discovery must never accept a new selection in the same action.
  if (action !== "stop" || !unchanged || !view.scan_enabled) stale();
  const next = await write("discovery/scan", discoveryView, "PUT", {
    ...decision(view),
    enabled: false,
    locations: view.scan_locations,
  });
  if (
    next.version !== view.version + 1 ||
    next.scan_enabled ||
    !sameLocations(next.scan_locations, selected)
  )
    stale();
  return next;
}
