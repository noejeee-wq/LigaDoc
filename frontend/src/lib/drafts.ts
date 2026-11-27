import { store } from "./format";
import type { Answers } from "./types";

export type Draft = { title: string; values: Answers; ts: number };
const KEY = "docdrafts";

export function allDrafts(): Record<string, Draft> {
  try { return (JSON.parse(store.get(KEY) || "{}") as Record<string, Draft>) || {}; } catch { return {}; }
}

function save(all: Record<string, Draft>) {
  store.set(KEY, Object.keys(all).length ? JSON.stringify(all) : null);
}

export function saveDraft(slug: string, title: string, values: Answers) {
  const all = allDrafts();
  if (Object.keys(values).length) all[slug] = { title, values, ts: Date.now() };
  else delete all[slug];
  save(all);
}

export function removeDraft(slug: string) {
  const all = allDrafts();
  delete all[slug];
  save(all);
}

export function latestDrafts() {
  return Object.entries(allDrafts()).map(([slug, draft]) => ({ slug, ...draft })).sort((a, b) => b.ts - a.ts);
}
