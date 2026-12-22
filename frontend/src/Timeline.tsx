// The bars that show when each document was in force.

import type { Doc } from "./api";
import { endDate, period, standing, today } from "./versions";

export type Span = { start: number; end: number };
const time = (day: string) => new Date(day).getTime();
const YEAR = 365.25 * 24 * 3600 * 1000;

/** From the January before the first date to a little after today, or the last date if later. */
export function timeSpan(docs: Doc[]): Span {
  const dates = [...docs.flatMap((doc) => doc.effective_date ?? []), today()].sort();
  const start = Date.UTC(Number(dates[0].slice(0, 4)), 0, 1);
  const last = time(dates[dates.length - 1]);
  return { start, end: last + Math.max((last - start) * 0.06, YEAR / 6) };
}

const place = (at: number, { start, end }: Span) =>
  `${Math.min(100, Math.max(0, ((at - start) / (end - start)) * 100))}%`;

function years({ start, end }: Span): number[] {
  const first = new Date(start).getUTCFullYear();
  const last = new Date(end).getUTCFullYear();
  // At most about eight labels, however long the span is.
  const step = Math.ceil((last - first + 1) / 8);
  return Array.from({ length: Math.ceil((last - first + 1) / step) }, (_, n) => first + n * step);
}

export function Axis({ span }: { span: Span }) {
  return (
    <div className="relative h-5" aria-hidden="true">
      {years(span).map((year) => {
        const at = place(Date.UTC(year, 0, 1), span);
        return (
          <span key={year} className="absolute border-l border-line pl-1" style={{ left: at }}>
            {/* No room for a label at the very end. */}
            {Number.parseFloat(at) < 93 && year}
          </span>
        );
      })}
    </div>
  );
}

export function PeriodBar({ doc, docs, span }: { doc: Doc; docs: Doc[]; span: Span }) {
  const now = standing(doc, docs);
  const from = doc.effective_date ? time(doc.effective_date) : span.start;
  const end = endDate(doc, docs);
  const to = end ? time(end) : span.end;
  const look = { "in force": "bg-green", replaced: "bg-past", upcoming: "border border-green" };
  return (
    <div className="relative h-full min-h-8" role="img" aria-label={period(doc, docs)}>
      {years(span).map((year) => (
        <span
          key={year}
          className="absolute -inset-y-3 border-l border-line"
          style={{ left: place(Date.UTC(year, 0, 1), span) }}
        />
      ))}
      {now in look && (
        <>
          <Bar from={from} to={to} span={span} look={look[now as keyof typeof look]} />
          {doc.uncertain_from && time(doc.uncertain_from) < to && (
            <Bar from={time(doc.uncertain_from)} to={to} span={span} look="gap-hatch" />
          )}
        </>
      )}
      <span
        className="absolute -inset-y-3 border-l-2 border-ink"
        style={{ left: place(time(today()), span) }}
      />
    </div>
  );
}

function Bar({ from, to, span, look }: { from: number; to: number; span: Span; look: string }) {
  const left = place(from, span);
  return (
    <span
      className={`absolute top-1/2 h-3 -translate-y-1/2 ${look}`}
      style={{ left, width: `calc(${place(to, span)} - ${left})`, minWidth: 3 }}
    />
  );
}
