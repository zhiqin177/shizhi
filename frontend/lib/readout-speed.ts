// A device preference, never sent to the synthesis service.
export const speeds = [0.75, 1, 1.25, 1.5, 2] as const;
export type Speed = (typeof speeds)[number];
const key = "shizhi.desktop.readout-speed.v1";
export function readSpeed(): Speed {
  try {
    const value = localStorage.getItem(key);
    return speeds.find((speed) => String(speed) === value) ?? 1;
  } catch {
    return 1;
  }
}
export function saveSpeed(speed: Speed) {
  if (!speeds.includes(speed)) return false;
  try {
    localStorage.setItem(key, String(speed));
    return readSpeed() === speed;
  } catch {
    return false;
  }
}
