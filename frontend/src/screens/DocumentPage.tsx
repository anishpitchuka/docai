import { type FormEvent, type ReactNode, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { api, type Doc } from "../api";
import { Replacements } from "../Replacements";
import {
  Button,
  buttonLook,
  Empty,
  ErrorNote,
  Field,
  inputLook,
  Loading,
  linkLook,
  StandingMark,
  useAction,
  Warning,
} from "../ui";
import { endDate, familyOf, longDate, period } from "../versions";
import { useWorkspace } from "../workspace";

export function DocumentPage() {
  const { id } = useParams();
  const { docs, docsError, reload } = useWorkspace();
  const doc = docs?.find((one) => one.id === id);
  return (
    <>
      <Link to="/documents" className={`text-sm ${linkLook}`}>
        All documents
      </Link>
      <div className="mt-4">
        {docsError && <ErrorNote message={docsError} retry={reload} />}
        {!docs && !docsError && <Loading>Loading the document…</Loading>}
        {docs && !doc && (
          <Empty title="Document not found">
            It may have been deleted. Go back to all documents to see what is there.
          </Empty>
        )}
        {docs && doc && <Details key={doc.id} doc={doc} docs={docs} />}
      </div>
    </>
  );
}

function Details({ doc, docs }: { doc: Doc; docs: Doc[] }) {
  const { me, openSource } = useWorkspace();
  const pages = doc.page_count ?? 0;
  return (
    <>
      <h1 className="max-w-3xl text-2xl font-semibold">{doc.title}</h1>
      <div className="mt-2 flex flex-wrap items-center gap-x-5 gap-y-1 text-sm">
        <StandingMark doc={doc} docs={docs} />
        <span>{period(doc, docs)}</span>
        {pages > 0 && (
          <span className="text-muted">
            {pages} {pages === 1 ? "page" : "pages"}
            {doc.ocr_pages > 0 && `, ${doc.ocr_pages} read with OCR`}
          </span>
        )}
        <span className="text-muted">Uploaded {longDate(doc.created_at.slice(0, 10))}</span>
      </div>
      {doc.status === "failed" && (
        <div className="mt-5">
          <ErrorNote message={`${doc.error}. Delete it and upload a working file.`} />
        </div>
      )}
      {(doc.status === "queued" || doc.status === "processing") && (
        <Loading>
          {doc.status === "queued" ? "Waiting its turn." : `Read ${doc.pages_done} of ${pages || "?"} pages.`}{" "}
          It cannot be searched yet.
        </Loading>
      )}
      {doc.uncertain_from && (
        <div className="mt-5 max-w-3xl">
          <Warning title="A version is missing">
            This text was amended on {longDate(doc.uncertain_from)} and that version is not
            uploaded. Answers from then until the next version are marked uncertain.
          </Warning>
        </div>
      )}
      {doc.status === "ready" && (
        <Button
          className="mt-5"
          onClick={() => openSource({ id: doc.id, title: doc.title, page: 1, pages })}
        >
          View pages
        </Button>
      )}
      <div className="mt-8 grid gap-10 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <div className="space-y-8">
          <Replacements docs={docs} about={doc.id} />
          <Versions doc={doc} docs={docs} />
          {doc.status === "ready" && <LinkOlder doc={doc} docs={docs} />}
        </div>
        <div className="space-y-8">
          <Edit doc={doc} />
          {me.role === "admin" && <Delete doc={doc} docs={docs} />}
        </div>
      </div>
    </>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="border-t border-ink pt-4">
      <h2 className="mb-3 text-lg font-semibold">{title}</h2>
      {children}
    </section>
  );
}

function Versions({ doc, docs }: { doc: Doc; docs: Doc[] }) {
  const { reload } = useWorkspace();
  const { busy, error, run } = useAction();
  const family = familyOf(doc.id, docs);
  return (
    <Section title="Versions">
      {family.length === 1 && (
        <p className="text-sm text-muted">
          This is the only version. It is not linked to any other document.
        </p>
      )}
      {family.length > 1 && (
        <ol>
          {family.map((version, index) => {
            const next = docs.find((other) => other.id === version.replaced_by);
            return (
              <li key={version.id} className="relative pb-6 pl-7 last:pb-0">
                {index < family.length - 1 && (
                  <span className="absolute top-3 -bottom-2 left-[5px] w-0.5 bg-line" />
                )}
                <span
                  className={`absolute top-1.5 left-0 h-3 w-3 border-2 border-green ${
                    version.id === doc.id ? "bg-green" : "bg-paper"
                  }`}
                />
                {version.id === doc.id ? (
                  <p className="font-semibold">{version.title}</p>
                ) : (
                  <Link to={`/documents/${version.id}`} className={linkLook}>
                    {version.title}
                  </Link>
                )}
                <p className="mt-0.5 flex flex-wrap gap-x-4 text-sm">
                  <StandingMark doc={version} docs={docs} />
                  <span className="text-muted">{period(version, docs)}</span>
                </p>
                {next && (
                  <p className="mt-1 flex flex-wrap gap-x-4 text-sm">
                    <span className="text-muted">Replaced by {next.title}</span>
                    <Link to={`/compare?old=${version.id}&new=${next.id}`} className={linkLook}>
                      See what changed
                    </Link>
                    <button
                      type="button"
                      disabled={busy}
                      className={linkLook}
                      onClick={() =>
                        run(async () => {
                          await api.rejectReplaces(next.id, version.id);
                          await reload();
                        })
                      }
                    >
                      Undo this link
                    </button>
                  </p>
                )}
              </li>
            );
          })}
        </ol>
      )}
      {error && <ErrorNote message={error} />}
    </Section>
  );
}

/** For a replacement the worker did not notice. */
function LinkOlder({ doc, docs }: { doc: Doc; docs: Doc[] }) {
  const { reload } = useWorkspace();
  const { busy, error, run } = useAction();
  const [older, setOlder] = useState("");
  const starts = doc.effective_date;
  const choices = docs.filter(
    (other) =>
      starts &&
      other.id !== doc.id &&
      other.status === "ready" &&
      !other.replaced_by &&
      (!other.effective_date || other.effective_date < starts),
  );
  return (
    <Section title="Replaces another document?">
      {!starts && (
        <p className="text-sm text-muted">
          Set the date this document takes effect first. The older one stops applying on that day.
        </p>
      )}
      {starts && choices.length === 0 && (
        <p className="text-sm text-muted">No older document is waiting for a replacement.</p>
      )}
      {starts && choices.length > 0 && (
        <form
          className="flex flex-wrap gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            run(async () => {
              await api.confirmReplaces(doc.id, older);
              await reload();
              setOlder("");
            });
          }}
        >
          <select
            aria-label="Older document"
            required
            value={older}
            onChange={(event) => setOlder(event.target.value)}
            className={`${inputLook} min-w-0 flex-1 basis-60`}
          >
            <option value="">Choose the older document</option>
            {choices.map((choice) => (
              <option key={choice.id} value={choice.id}>
                {choice.title}
              </option>
            ))}
          </select>
          <Button type="submit" disabled={busy || !older}>
            Link as replaced
          </Button>
          {older && (
            <p className="basis-full text-sm">
              It stops applying on {longDate(starts)}. Questions about earlier dates still use it.
            </p>
          )}
        </form>
      )}
      {error && (
        <div className="mt-3">
          <ErrorNote message={error} />
        </div>
      )}
    </Section>
  );
}

function Edit({ doc }: { doc: Doc }) {
  const { reload } = useWorkspace();
  const { busy, error, run } = useAction();
  const [saved, setSaved] = useState(false);
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const date = (name: string) => String(form.get(name)) || null;
    setSaved(false);
    run(async () => {
      await api.edit(doc.id, {
        title: String(form.get("title")),
        effective_date: date("effective_date"),
        uncertain_from: date("uncertain_from"),
      });
      await reload();
      setSaved(true);
    });
  };
  return (
    <Section title="Title and dates">
      <form onSubmit={submit} onChange={() => setSaved(false)} className="space-y-4">
        <Field label="Title" name="title" required maxLength={200} defaultValue={doc.title} />
        <Field
          // A new key shows the new value when it was changed elsewhere on this page.
          key={doc.effective_date}
          label="In force from"
          name="effective_date"
          type="date"
          defaultValue={doc.effective_date ?? ""}
        />
        <Field
          label="Amended on, if that version is missing"
          name="uncertain_from"
          type="date"
          defaultValue={doc.uncertain_from ?? ""}
          hint="Leave empty unless you know the text changed and you do not have the new one."
        />
        {error && <ErrorNote message={error} />}
        <div className="flex items-center gap-4">
          <Button type="submit" disabled={busy}>
            {busy ? "Saving…" : "Save"}
          </Button>
          {saved && (
            <span role="status" className="text-sm text-green">
              Saved
            </span>
          )}
        </div>
      </form>
    </Section>
  );
}

function Delete({ doc, docs }: { doc: Doc; docs: Doc[] }) {
  const { reload } = useWorkspace();
  const navigate = useNavigate();
  const { busy, error, run } = useAction();
  const [asking, setAsking] = useState(false);
  const revived = docs.filter((other) => other.replaced_by === doc.id && endDate(other, docs));
  return (
    <Section title="Delete">
      {!asking && <Button onClick={() => setAsking(true)}>Delete this document</Button>}
      {asking && (
        <>
          <p className="text-sm">
            The file and its text are removed for everyone. This cannot be undone.
            {revived.length > 0 &&
              ` ${revived.map((other) => other.title).join(" and ")} will count as in force again.`}
          </p>
          <div className="mt-3 flex flex-wrap gap-3">
            <Button
              look="danger"
              disabled={busy}
              onClick={() =>
                run(async () => {
                  await api.remove(doc.id);
                  await reload();
                  navigate("/documents");
                })
              }
            >
              Delete permanently
            </Button>
            <Button onClick={() => setAsking(false)} className={buttonLook()}>
              Keep it
            </Button>
          </div>
        </>
      )}
      {error && (
        <div className="mt-3">
          <ErrorNote message={error} />
        </div>
      )}
    </Section>
  );
}
