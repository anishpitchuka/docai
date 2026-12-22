import { type FormEvent, type KeyboardEvent, useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { type Answer, api, type Citation, type Doc } from "../api";
import { Button, Empty, ErrorNote, inputLook, Loading, linkLook, useAction, Warning } from "../ui";
import { familyOf, longDate, period, shortDate, today } from "../versions";
import { type Turn, useWorkspace } from "../workspace";

export function Ask() {
  const { docs, docsError, reload, turns } = useWorkspace();
  const ready = docs?.some((doc) => doc.status === "ready");
  const list = useRef<HTMLDivElement>(null);
  // Bring the newest question to the top when it is asked, and again when its answer arrives,
  // so that a long answer is read from its first line.
  const last = turns.at(-1);
  const settled = Boolean(last?.answer || last?.error);
  useEffect(() => {
    if (last?.id) list.current?.lastElementChild?.scrollIntoView({ block: "start" });
  }, [last?.id, settled]);
  return (
    <div className="mx-auto max-w-3xl">
      <h1 className="text-2xl font-semibold">Ask</h1>
      <div className="mt-6">
        {docsError && <ErrorNote message={docsError} retry={reload} />}
        {!docs && !docsError && <Loading>Loading documents…</Loading>}
        {docs && !ready && (
          <Empty title="Nothing to ask about yet">
            {docs.length === 0 ? "Upload a document first." : "Your documents are not ready yet."}{" "}
            <Link to="/documents" className={linkLook}>
              Go to Documents
            </Link>
          </Empty>
        )}
        {ready && turns.length === 0 && <HowTo />}
        <div ref={list}>
          {docs && turns.map((turn) => <TurnView key={turn.id} turn={turn} docs={docs} />)}
        </div>
      </div>
      {ready && <Composer />}
    </div>
  );
}

function HowTo() {
  return (
    <Empty title="What do you want to know?">
      <p>Every answer quotes the page it came from. You can ask in three ways:</p>
      <dl className="mt-4 space-y-3 text-ink">
        <div>
          <dt className="font-semibold">What applies now</dt>
          <dd className="text-muted">Just ask. Only documents in force today are used.</dd>
        </div>
        <div>
          <dt className="font-semibold">What applied on a date</dt>
          <dd className="text-muted">
            Pick a date below, or write it: “… as of 27 November 2025”.
          </dd>
        </div>
        <div>
          <dt className="font-semibold">What changed</dt>
          <dd className="text-muted">
            Start with “What changed in …” to see what each version said.
          </dd>
        </div>
      </dl>
    </Empty>
  );
}

function Composer() {
  const { ask, turns } = useWorkspace();
  const [question, setQuestion] = useState("");
  const [asOf, setAsOf] = useState("");
  const waiting = turns.some((turn) => !turn.answer && !turn.error);
  const submit = (event?: FormEvent) => {
    event?.preventDefault();
    if (!question.trim() || waiting) return;
    ask(question.trim(), asOf || null);
    setQuestion("");
  };
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  };
  return (
    <form
      onSubmit={submit}
      className="sticky bottom-0 mt-8 border-t border-ink bg-paper pt-4 pb-4"
    >
      <textarea
        aria-label="Your question"
        value={question}
        onChange={(event) => setQuestion(event.target.value)}
        onKeyDown={onKeyDown}
        maxLength={1000}
        rows={2}
        placeholder="Type a question about your documents"
        className={`${inputLook} block resize-none`}
      />
      <div className="mt-3 flex flex-wrap items-center gap-x-2 gap-y-2 sm:gap-x-3">
        <label htmlFor="as-of" className="text-sm font-semibold">
          As of
        </label>
        <input
          id="as-of"
          type="date"
          value={asOf}
          onChange={(event) => setAsOf(event.target.value)}
          className={`${inputLook} max-w-40 max-sm:px-2 ${asOf ? "border-green bg-green-wash" : ""}`}
        />
        {asOf ? (
          <button type="button" className={`text-sm ${linkLook}`} onClick={() => setAsOf("")}>
            Use today
          </button>
        ) : (
          <span className="text-sm text-muted">
            Today<span className="max-sm:hidden">, unless you pick a date</span>
          </span>
        )}
        <Button type="submit" look="main" disabled={!question.trim() || waiting} className="ml-auto">
          Ask
        </Button>
      </div>
    </form>
  );
}

function TurnView({ turn, docs }: { turn: Turn; docs: Doc[] }) {
  const { retry } = useWorkspace();
  return (
    <article className="border-t border-ink pt-4 pb-10">
      <h2 className="text-lg font-semibold whitespace-pre-wrap">{turn.question}</h2>
      <div aria-live="polite">
        {!turn.answer && !turn.error && (
          <Loading>
            Reading the documents in force {turn.asOf ? `on ${longDate(turn.asOf)}` : "today"}…
          </Loading>
        )}
        {turn.error && (
          <div className="mt-3">
            <ErrorNote message={turn.error} retry={() => retry(turn)} />
          </div>
        )}
        {turn.answer && <AnswerView turn={turn} answer={turn.answer} docs={docs} />}
      </div>
    </article>
  );
}

function AnswerView({ turn, answer, docs }: { turn: Turn; answer: Answer; docs: Doc[] }) {
  if (answer.status === "out_of_scope") return <p className="mt-3">{answer.answer}</p>;
  const day = answer.as_of ? longDate(answer.as_of) : `today, ${longDate(today())}`;
  return (
    <>
      <p className="mt-1 text-sm font-medium text-green">
        {answer.intent === "what_changed" ? `Versions up to ${day}` : `As of ${day}`}
      </p>
      {answer.status === "not_found" ? (
        <NotFound turn={turn} answer={answer} />
      ) : (
        <AnswerText answer={answer} docs={docs} />
      )}
      {answer.uncertain ? (
        <div className="mt-4">
          <Warning title="This answer is uncertain">{answer.note}</Warning>
        </div>
      ) : (
        answer.note && <p className="mt-3 text-sm text-muted">{answer.note}</p>
      )}
      {answer.citations.length > 0 && (
        <section className="mt-6" aria-label="Sources">
          <h3 className="text-sm font-semibold">
            {answer.citations.length === 1 ? "Source" : "Sources"}
          </h3>
          <ol className="mt-2 divide-y divide-line border-y border-line">
            {answer.citations.map((citation) => (
              <SourceView key={citation.number} citation={citation} docs={docs} />
            ))}
          </ol>
        </section>
      )}
      <Feedback question={turn.question} answer={answer.answer} />
    </>
  );
}

function NotFound({ turn, answer }: { turn: Turn; answer: Answer }) {
  const { ask } = useWorkspace();
  return (
    <div className="mt-3 border border-dashed border-ink/50 px-4 py-4">
      <p className="font-semibold">Not found</p>
      <p className="mt-1">{answer.answer}</p>
      <p className="mt-1 text-sm text-muted">
        DocAI does not guess. Try the words the document itself uses, or another date.
      </p>
      {turn.asOf && (
        <Button className="mt-3" onClick={() => ask(turn.question, null)}>
          Ask again as of today
        </Button>
      )}
    </div>
  );
}

/** The answer has one sentence per citation, each ending in its number: "... [1] ... [2]". */
function sentences(answer: Answer): { text: string; citation: Citation }[] {
  let from = 0;
  return answer.citations.map((citation) => {
    const mark = `[${citation.number}]`;
    const at = answer.answer.indexOf(mark, from);
    const text = answer.answer.slice(from, at === -1 ? undefined : at).trim();
    from = at === -1 ? answer.answer.length : at + mark.length;
    return { text, citation };
  });
}

function AnswerText({ answer, docs }: { answer: Answer; docs: Doc[] }) {
  if (answer.intent !== "what_changed") {
    return (
      <p className="mt-3 text-lg leading-relaxed">
        {sentences(answer).map(({ text, citation }) => (
          <span key={citation.number}>
            {text} <Mark citation={citation} docs={docs} />{" "}
          </span>
        ))}
      </p>
    );
  }
  return (
    <ol className="mt-3">
      {sentences(answer).map(({ text, citation }) => (
        <li
          key={citation.number}
          className="grid gap-x-6 border-t border-line py-3 first:border-t-0 sm:grid-cols-[10.5rem_1fr]"
        >
          <span className="font-semibold">
            {citation.effective_date ? `From ${shortDate(citation.effective_date)}` : "No date"}
          </span>
          <span className="leading-relaxed">
            {text.replace(/^From [^:]*: /, "")} <Mark citation={citation} docs={docs} />
          </span>
        </li>
      ))}
    </ol>
  );
}

function useOpen(citation: Citation, docs: Doc[]) {
  const { openSource } = useWorkspace();
  const doc = docs.find((one) => one.id === citation.document_id);
  return () =>
    openSource({
      id: citation.document_id,
      title: citation.title,
      page: citation.page,
      pages: doc?.page_count ?? citation.page,
      quote: citation.quote,
    });
}

function Mark({ citation, docs }: { citation: Citation; docs: Doc[] }) {
  return (
    <button
      type="button"
      onClick={useOpen(citation, docs)}
      aria-label={`Source ${citation.number}: ${citation.title}, page ${citation.page}`}
      className="bg-green-wash px-1.5 align-[0.1em] text-sm font-semibold text-green hover:bg-green hover:text-sheet"
    >
      {citation.number}
    </button>
  );
}

function SourceView({ citation, docs }: { citation: Citation; docs: Doc[] }) {
  const doc = docs.find((one) => one.id === citation.document_id);
  const versions = familyOf(citation.document_id, docs);
  const older = versions.length - versions.findIndex((one) => one.id === citation.document_id);
  return (
    <li className="grid grid-cols-[1.5rem_1fr] gap-x-2 py-4">
      <span className="font-semibold text-green">{citation.number}</span>
      <div>
        <p>
          <span className="font-medium">{citation.title}</span>,{" "}
          <button type="button" onClick={useOpen(citation, docs)} className={linkLook}>
            page {citation.page}
          </button>
        </p>
        <p className="text-sm text-muted">
          {doc ? period(doc, docs) : "This document has since been deleted"}
          {versions.length > 1 && `. Version ${older} of ${versions.length}`}
        </p>
        <blockquote className="mt-2 font-source text-[1.0625rem] leading-relaxed">
          “{citation.quote}”
        </blockquote>
      </div>
    </li>
  );
}

function Feedback({ question, answer }: { question: string; answer: string }) {
  const { busy, error, run } = useAction();
  const [sent, setSent] = useState(false);
  const send = (helpful: boolean) =>
    run(async () => {
      await api.feedback(question, answer, helpful);
      setSent(true);
    });
  return (
    <div className="mt-4 flex flex-wrap items-center gap-3 text-sm" role="group" aria-label="Feedback">
      {sent ? (
        <p role="status">Thanks, your feedback is saved.</p>
      ) : (
        <>
          <span>Did this help?</span>
          <button type="button" className={linkLook} disabled={busy} onClick={() => send(true)}>
            Yes
          </button>
          <button type="button" className={linkLook} disabled={busy} onClick={() => send(false)}>
            No
          </button>
        </>
      )}
      {error && <span className="text-red">{error}</span>}
    </div>
  );
}
