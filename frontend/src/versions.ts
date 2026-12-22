// Dates and version chains, worked out from the documents the server sends.
// Dates stay as "2025-11-28" text, which sorts correctly and has no time zone to get wrong.

import type { Doc } from "./api";

/** The server uses the date in UTC, so this does too. */
export const today = () => new Date().toISOString().slice(0, 10);

const LONG = new Intl.DateTimeFormat("en-GB", { dateStyle: "long", timeZone: "UTC" });
const SHORT = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});
export const longDate = (day: string) => LONG.format(new Date(day));
export const shortDate = (day: string) => SHORT.format(new Date(day));

export function dayBefore(day: string): string {
  const date = new Date(day);
  date.setUTCDate(date.getUTCDate() - 1);
  return date.toISOString().slice(0, 10);
}

/** The day this document stops applying: when its replacement starts. */
export function endDate(doc: Doc, docs: Doc[]): string | null {
  return docs.find((other) => other.id === doc.replaced_by)?.effective_date ?? null;
}

export type Standing = "in force" | "replaced" | "upcoming" | "waiting" | "failed";

export function standing(doc: Doc, docs: Doc[]): Standing {
  if (doc.status === "failed") return "failed";
  if (doc.status !== "ready") return "waiting";
  const end = endDate(doc, docs);
  if (end && end <= today()) return "replaced";
  return doc.effective_date && doc.effective_date > today() ? "upcoming" : "in force";
}

export function period(doc: Doc, docs: Doc[]): string {
  const end = endDate(doc, docs);
  const from = doc.effective_date;
  if (from && end) return `${shortDate(from)} to ${shortDate(dayBefore(end))}`;
  if (end) return `Until ${shortDate(dayBefore(end))}`;
  return from ? `From ${shortDate(from)}` : "No effective date";
}

const newestFirst = (a: Doc, b: Doc) =>
  (b.effective_date ?? "").localeCompare(a.effective_date ?? "") ||
  b.created_at.localeCompare(a.created_at);

/** Documents that replaced one another, grouped, newest first. One document can replace several. */
export function families(docs: Doc[]): Doc[][] {
  const byId = new Map(docs.map((doc) => [doc.id, doc]));
  const groups = new Map<string, Doc[]>();
  for (const doc of docs) {
    let last = doc;
    while (last.replaced_by && byId.has(last.replaced_by)) last = byId.get(last.replaced_by)!;
    groups.set(last.id, [...(groups.get(last.id) ?? []), doc]);
  }
  return [...groups.values()]
    .map((group) => group.sort(newestFirst))
    .sort((a, b) => newestFirst(a[0], b[0]));
}

export const familyOf = (id: string, docs: Doc[]) =>
  families(docs).find((family) => family.some((doc) => doc.id === id)) ?? [];

/** Everything that later replaced this document, nearest first. */
export function successors(doc: Doc, docs: Doc[]): Doc[] {
  const next = docs.find((other) => other.id === doc.replaced_by);
  return next ? [next, ...successors(next, docs)] : [];
}
