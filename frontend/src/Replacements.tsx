import { useState } from "react";
import { api, type Doc, type LikelyReplacement } from "./api";
import { Button, ErrorNote, Field, useAction } from "./ui";
import { longDate } from "./versions";
import { useWorkspace } from "./workspace";

type Guess = { newer: Doc; older: LikelyReplacement };

/** One question per older document. When several look like its replacement, the earliest comes
 * first, because a later one probably replaced that one instead. A "no" brings up the next. */
function openQuestions(docs: Doc[]): Guess[] {
  const nearest = new Map<string, Guess>();
  const date = (doc: Doc) => doc.effective_date ?? "9999";
  for (const newer of docs) {
    for (const older of newer.may_replace) {
      const best = nearest.get(older.document_id);
      if (!best || date(newer) < date(best.newer)) nearest.set(older.document_id, { newer, older });
    }
  }
  return [...nearest.values()];
}

/** The worker's guesses that one document replaces another. Nothing changes until someone answers.
 * With `about`, only the questions that involve that document. */
export function Replacements({ docs, about }: { docs: Doc[]; about?: string }) {
  const questions = openQuestions(docs).filter(
    ({ newer, older }) => !about || newer.id === about || older.document_id === about,
  );
  if (questions.length === 0) return null;
  return (
    <section aria-labelledby="to-confirm" className="border-t border-ink bg-green-wash">
      <h2 id="to-confirm" className="px-4 pt-4 font-semibold sm:px-5">
        {questions.length === 1
          ? "One possible new version to confirm"
          : `${questions.length} possible new versions to confirm`}
      </h2>
      <p className="px-4 text-sm text-muted sm:px-5">
        Until you answer, both documents count as in force.
      </p>
      <ul className="mt-3 divide-y divide-green/25">
        {questions.map(({ newer, older }) => (
          <Question key={newer.id + older.document_id} newer={newer} older={older} />
        ))}
      </ul>
    </section>
  );
}

function Question({ newer, older }: { newer: Doc; older: LikelyReplacement }) {
  const { reload } = useWorkspace();
  const { busy, error, run } = useAction();
  const [date, setDate] = useState("");
  const starts = newer.effective_date ?? date;
  // Checked before anything is saved. The server would refuse the link, but only after the
  // date had been stored on the document.
  const tooEarly = Boolean(starts && older.effective_date && starts <= older.effective_date);
  return (
    <li className="px-4 py-4 sm:px-5">
      <div className="flex flex-wrap items-center justify-between gap-x-8 gap-y-3">
        <div className="min-w-0 flex-1 basis-80">
          <p>
            Does <b className="font-semibold">{newer.title}</b> replace{" "}
            <b className="font-semibold">{older.title}</b>?
          </p>
          <p className="mt-1 text-sm">
            {Math.round(older.shared * 100)}% of the older text reappears in it.{" "}
            {tooEarly
              ? `It must take effect after ${longDate(older.effective_date!)}, when the older one did.`
              : starts
              ? `If yes, the older one stops applying on ${longDate(starts)}. Questions about earlier dates still use it.`
              : "To link them, first say when the new one takes effect."}
          </p>
          {!newer.effective_date && (
            <div className="mt-3 max-w-60">
              <Field
                label="New one in force from"
                type="date"
                value={date}
                onChange={(event) => setDate(event.target.value)}
              />
            </div>
          )}
        </div>
        <div className="flex flex-wrap gap-3">
          <Button
            look="main"
            disabled={busy || !starts || tooEarly}
            onClick={() =>
              run(async () => {
                if (!newer.effective_date) await api.edit(newer.id, { effective_date: date });
                await api.confirmReplaces(newer.id, older.document_id);
                await reload();
              })
            }
          >
            Yes, it replaces it
          </Button>
          <Button
            disabled={busy}
            onClick={() =>
              run(async () => {
                await api.rejectReplaces(newer.id, older.document_id);
                await reload();
              })
            }
          >
            No, keep both
          </Button>
        </div>
      </div>
      {error && (
        <div className="mt-3">
          <ErrorNote message={error} />
        </div>
      )}
    </li>
  );
}
