import type { Edition } from "./types";

// Per-browser cosmetic choice, so it lives in localStorage rather than the config table.
const KEY = "rg-lcars";

export function lcarsEnabled(): boolean {
  return localStorage.getItem(KEY) === "1";
}

/** LCARS is a pro easter egg: it only applies while the edition is pro. */
export function applyTheme(edition: Edition): void {
  document.documentElement.dataset.theme = edition === "pro" && lcarsEnabled() ? "lcars" : "";
}

export function setLcars(on: boolean, edition: Edition): void {
  if (on) localStorage.setItem(KEY, "1");
  else localStorage.removeItem(KEY);
  applyTheme(edition);
}
