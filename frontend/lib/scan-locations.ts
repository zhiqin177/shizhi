import { z } from "zod";
import { ReadError } from "./client";
import {
  decision,
  discoveryView,
  read,
  write,
  type DiscoveryView,
  type ScanLocation,
} from "./operations";

const locations = z
  .array(z.enum(["system", "personal", "commands"]))
  .min(1)
  .max(3)
  .refine((items) => items.length === new Set(items).size);

// The older inventory schema allows missing fields. Such an inventory is
// never a sufficient receipt for saving an unscanned location preference.
const inactive = discoveryView.safeExtend({
  scan_enabled: z.literal(false),
  scan_locations: locations,
  scanned_at: z.literal(0),
  partial: z.literal(false),
  apps: z.array(z.never()).max(0),
});

export function sameLocations(a: ScanLocation[], b: ScanLocation[]) {
  return a.length === b.length && a.every((key) => b.includes(key));
}

export async function storeLocations(
  view: DiscoveryView,
  version: number,
  selected: ScanLocation[],
) {
  const proposed = locations.safeParse(selected);
  if (
    !proposed.success ||
    view.scan_enabled ||
    version !== view.version ||
    sameLocations(view.scan_locations, proposed.data)
  )
    throw new ReadError("stale", 409);
  const saved = await write("discovery/locations", inactive, "PUT", {
    ...decision(view),
    locations: proposed.data,
  });
  if (
    saved.version !== version + 1 ||
    saved.dismissed !== view.dismissed ||
    !sameLocations(saved.scan_locations, proposed.data)
  )
    throw new ReadError("stale", 409);
  return saved;
}

// The legacy dashboard receives only a version. After a preference has been
// saved, re-read it instead of silently preselecting all three locations.
export async function promptLocations(version: number, signal: AbortSignal) {
  const saved = await read("discovery", inactive, signal);
  if (saved.version !== version || saved.dismissed || signal.aborted)
    throw new ReadError("stale", 409);
  return saved.scan_locations;
}

export const locationsHash = "#scan-locations";
export function locationDestination(url: URL) {
  if (url.hash !== locationsHash) return null;
  if (
    (url.pathname === "/today" &&
      url.searchParams.get("view") === "settings" &&
      url.searchParams.get("panel") === "sources") ||
    url.pathname === "/sources"
  )
    return url.pathname + url.search;
  return null;
}
