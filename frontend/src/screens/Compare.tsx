import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api, type Change, type Comparison, type Doc, type Side } from "../api";
import { Button, Empty, ErrorNote, inputLook, Loading, linkLook, Warning } from "../ui";
import { families, longDate, period, successors } from "../versions";
import { useWorkspace } from "../workspace";

export function Compare() {
  const { docs, docsError, reload } = useWorkspace();
  const linked = docs ? families(docs).filter((family) => family.length > 1) : [];
  return (
    <>
      <h1 className="text-2xl font-semibold">Compare versions</h1>
      <div className="mt-6">
        {docsError && <ErrorNote message={docsError} retry={reload} />}
        {!docs && !docsError && <Loading>Loading documents…</Loading>}
        {docs && linked.length === 0 && (
          <Empty title="No versions to compare yet">
            Upload a newer version of a document and confirm that it replaces the old one.{" "}
            <Link to="/documents" className={linkLook}>
              Go to Documents
            </Link>
          </Empty>
        )}
        {docs && linked.length > 0 && <Chooser docs={docs} linked={linked} />}
      </div>
    </>
  );
}

function Chooser({ docs, linked }: { docs: Doc[]; linked: Doc[][] }) {
  const [params, setParams] = useSearchParams();
  // Without a choice in the address, start with the latest replacement.
  const older =
    docs.find((doc) => doc.id === params.get("old") && doc.replaced_by) ??
    linked[0].find((doc) => doc.replaced_by)!;
  const later = successors(older, docs);
  const newer = later.find((doc) => doc.id === params.get("new")) ?? later[0];
  const between = later.indexOf(newer);
  return (
    <>
      <div className="grid gap-4 sm:grid-cols-2 sm:gap-6">
        <label className="block text-sm font-semibold">
          Older version
          <select
            value={older.id}
            onChange={(event) => setParams({ old: event.target.value })}
            className={`${inputLook} mt-1 font-normal`}
          >
            {linked.map((family) => (
              <optgroup key={family[0].id} label={family[0].title}>
                {family
                  .filter((doc) => doc.replaced_by)
                  .map((doc) => (
                    <option key={doc.id} value={doc.id}>
                      {doc.title}
                    </option>
                  ))}
              </optgroup>
            ))}
          </select>
          <span className="mt-1 block font-normal text-muted">{period(older, docs)}</span>
        </label>
        <label className="block text-sm font-semibold">
          Newer version
          <select
            value={newer.id}
            onChange={(event) => setParams({ old: older.id, new: event.target.value })}
            className={`${inputLook} mt-1 font-normal`}
          >
            {later.map((doc) => (
              <option key={doc.id} value={doc.id}>
                {doc.title}
              </option>
            ))}
          </select>
          <span className="mt-1 block font-normal text-muted">{period(newer, docs)}</span>
        </label>
      </div>
      <div className="mt-5 space-y-3 empty:hidden">
        {between > 0 && (
          <p className="text-sm text-muted">
            {between === 1 ? "One version lies" : `${between} versions lie`} between these two, so a
            change may have come in earlier than {longDate(newer.effective_date!)}.
          </p>
        )}
        {older.uncertain_from && (
          <Warning title="A version is missing between these">
            {older.title} was amended on {longDate(older.uncertain_from)} and that version is not
            uploaded, so some changes below may have applied before{" "}
            {longDate(newer.effective_date!)}.
          </Warning>
        )}
      </div>
      <Result key={older.id + newer.id} older={older} newer={newer} />
    </>
  );
}

function Result({ older, newer }: { older: Doc; newer: Doc }) {
  const [comparison, setComparison] = useState<Comparison | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    let current = true;
    setError(null);
    api.changes(newer.id, older.id).then(
      (loaded) => current && setComparison(loaded),
      (caught) => current && setError(caught.message),
    );
    return () => {
      current = false;
    };
  }, [older.id, newer.id]);
  useEffect(load, [load]);

  if (error) {
    return (
      <div className="mt-6">
        <ErrorNote message={error} retry={load} />
      </div>
    );
  }
  if (!comparison) return <Loading>Comparing the two texts…</Loading>;
  if (comparison.changes.length === 0) {
    return (
      <div className="mt-6">
        <Empty title="No differences found">
          All {comparison.same} sentences are the same in both versions.
        </Empty>
      </div>
    );
  }
  return <Changes comparison={comparison} older={older} newer={newer} />;
}

const KINDS = { changed: "Changed", added: "Added", removed: "Removed" };
const STEP = 40;

function Changes({ comparison, older, newer }: { comparison: Comparison; older: Doc; newer: Doc }) {
  const { changes, same } = comparison;
  const [kind, setKind] = useState<Change["kind"] | "all">("all");
  const [words, setWords] = useState("");
  const [shown, setShown] = useState(STEP);
  const count = (one: Change["kind"]) => changes.filter((change) => change.kind === one).length;
  const wanted = words.trim().toLowerCase();
  const matching = changes.filter(
    (change) =>
      (kind === "all" || change.kind === kind) &&
      [change.old, change.new].some((side) => side && textOf(side).toLowerCase().includes(wanted)),
  );
  return (
    <section className="mt-8" aria-label="Differences">
      <div className="flex flex-wrap items-end justify-between gap-4 border-t border-ink pt-4">
        <div role="group" aria-label="Show" className="flex flex-wrap gap-x-5 gap-y-1">
          {(["all", "changed", "added", "removed"] as const).map((one) => (
            <button
              key={one}
              type="button"
              aria-pressed={kind === one}
              onClick={() => {
                setKind(one);
                setShown(STEP);
              }}
              className={`border-b-3 py-1.5 text-sm font-medium ${
                kind === one ? "border-green" : "border-transparent text-muted hover:text-ink"
              }`}
            >
              {one === "all" ? `All ${changes.length}` : `${KINDS[one]} ${count(one)}`}
            </button>
          ))}
        </div>
        <input
          // Not type="search": Chrome adds a blue clear button to those.
          type="text"
          aria-label="Find in changes"
          placeholder="Find in changes"
          value={words}
          onChange={(event) => {
            setWords(event.target.value);
            setShown(STEP);
          }}
          className={`${inputLook} sm:max-w-60`}
        />
      </div>
      <p className="mt-3 text-sm text-muted">
        {same} sentences are the same in both. New numbering, spacing and punctuation are not counted
        as changes.
      </p>
      {matching.length === 0 && (
        <p className="mt-6">
          {wanted
            ? `Not found. No ${kind === "all" ? "change" : `${kind} passage`} contains “${words.trim()}”.`
            : `Nothing was ${kind}.`}
        </p>
      )}
      <ol className="mt-4">
        {matching.slice(0, shown).map((change, index) => (
          <li
            // Changes have no id, and a filtered row keeps no state of its own.
            key={index}
            className="border-t border-line py-4"
          >
            <p className="mb-2 text-sm font-semibold">{KINDS[change.kind]}</p>
            <div className="grid gap-4 sm:grid-cols-2 sm:gap-6">
              <SideView side={change.old} doc={older} look="bg-red-wash text-red line-through decoration-red/60" />
              <SideView side={change.new} doc={newer} look="bg-green-wash font-medium text-green" />
            </div>
          </li>
        ))}
      </ol>
      {matching.length > shown && (
        <Button onClick={() => setShown(shown + STEP)}>
          Show {Math.min(STEP, matching.length - shown)} more of {matching.length - shown}
        </Button>
      )}
    </section>
  );
}

const textOf = (side: Side) => side.spans.map((span) => span.text).join(" ");

function SideView({ side, doc, look }: { side: Side | null; doc: Doc; look: string }) {
  const { openSource } = useWorkspace();
  if (!side) {
    return (
      <p className="text-sm text-muted max-sm:hidden">
        Not in {doc.title}
      </p>
    );
  }
  // A passage that is all new needs no marking inside it: the heading already says so.
  const whole = side.spans.every((span) => span.changed);
  return (
    <div className="min-w-0">
      <p className="font-source leading-relaxed break-words">
        {side.spans.map((span, index) => (
          // The pieces of a sentence never change order.
          <span key={index}>
            {span.changed && !whole ? <mark className={`px-0.5 ${look}`}>{span.text}</mark> : span.text}{" "}
          </span>
        ))}
      </p>
      <button
        type="button"
        className={`mt-1 text-sm ${linkLook}`}
        onClick={() =>
          openSource({
            id: doc.id,
            title: doc.title,
            page: side.page,
            pages: doc.page_count ?? side.page,
            quote: textOf(side),
          })
        }
      >
        {doc.title}, page {side.page}
      </button>
    </div>
  );
}
