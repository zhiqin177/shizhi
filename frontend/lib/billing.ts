import { ReadError } from "./client";
import { type Settings, settings, write } from "./operations";

// Only this instance-wide preference changes. The user's provider, key and
// paid permission on a separate job can never be inferred from the response.
export async function changeMetered(current: Settings) {
  const enabled = !current.metered_allowed;
  const next = await write("settings/metered", settings, "PUT", {
    revision: current.revision,
    enabled,
    confirm: true,
  });
  if (
    next.revision === current.revision ||
    next.metered_allowed !== enabled ||
    next.enabled !== current.enabled ||
    next.has_key !== current.has_key ||
    next.base_url !== current.base_url ||
    next.model !== current.model
  )
    throw new ReadError("stale");
  return next;
}

export function canToggleApi(current: Settings) {
  return !!(current.has_key && current.base_url && current.model);
}

export async function toggleStoredApi(current: Settings) {
  if (!canToggleApi(current)) throw new ReadError("key_required", 422);
  const enabled = !current.enabled;
  // No secret is fetched or resubmitted. The server binds reuse to both the
  // original address and this exact revision of the configuration file.
  const next = await write("settings/api", settings, "PUT", {
    revision: current.revision,
    base_url: current.base_url,
    model: current.model,
    enabled,
  });
  if (
    next.revision === current.revision ||
    next.enabled !== enabled ||
    !next.has_key ||
    next.metered_allowed !== current.metered_allowed ||
    next.base_url !== current.base_url ||
    next.model !== current.model
  )
    throw new ReadError("stale");
  return next;
}
