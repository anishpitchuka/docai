import { type FormEvent, useState } from "react";
import { Link } from "react-router";
import { api, type Doc } from "../api";
import { Replacements } from "../Replacements";
import { Axis, PeriodBar, timeSpan } from "../Timeline";
import { Button, Empty, ErrorNote, Field, Loading, StandingMark, useAction } from "../ui";
import { families, period } from "../versions";
import { useWorkspace } from "../workspace";

export function Documents() {
  const { docs, docsError, reload } = useWorkspace();
  const [uploading, setUploading] = useState(false);
  const open = uploading || docs?.length === 0;
  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-4">
        <h1 className="text-2xl font-semibold">Documents</h1>
        {docs && docs.length > 0 && (
          <Button look={open ? "plain" : "main"} onClick={() => setUploading(!uploading)}>
            {open ? "Cancel" : "Upload a PDF"}
          </Button>
        )}
      </div>
      <div className="mt-6 space-y-8">
        {docsError && <ErrorNote message={docsError} retry={reload} />}
        {!docs && !docsError && <Loading>Loading documents…</Loading>}
        {docs?.length === 0 && (
          <Empty title="No documents yet">
            Upload a PDF to start asking questions. When a newer version arrives, upload it too.
            DocAI will ask whether it replaces the old one.
          </Empty>
        )}
        {open && docs && <Upload onDone={() => setUploading(false)} />}
        {docs && docs.length > 0 && (
          <>
            <Replacements docs={docs} />
            <Register docs={docs} />
          </>
        )}
      </div>
    </>
  );
}

function Upload({ onDone }: { onDone: () => void }) {
  const { reload } = useWorkspace();
  const { busy, error, run } = useAction();
  const [file, setFile] = useState<File | null>(null);
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    // An empty box means "not given", which the server expects as a missing field.
    for (const name of ["title", "effective_date"]) if (!form.get(name)) form.delete(name);
    run(async () => {
      await api.upload(form);
      await reload();
      onDone();
    });
  };
  return (
    <form onSubmit={submit} className="max-w-3xl space-y-5 border-t border-ink pt-5">
      <Field
        label="PDF file"
        name="file"
        type="file"
        accept="application/pdf,.pdf"
        required
        onChange={(event) => setFile(event.target.files?.[0] ?? null)}
        hint="Up to 50 MB and 1000 pages. Scanned pages are read with OCR."
      />
      <div className="grid gap-5 sm:grid-cols-2">
        <Field
          label="Title (optional)"
          name="title"
          maxLength={200}
          placeholder={file?.name.replace(/\.pdf$/i, "")}
          hint="The file name is used if you leave this empty."
        />
        <Field
          label="In force from (optional)"
          name="effective_date"
          type="date"
          hint="The date the document takes effect. Needed if it replaces another."
        />
      </div>
      {error && <ErrorNote message={error} />}
      <Button type="submit" look="main" disabled={busy}>
        {busy ? "Uploading…" : "Upload"}
      </Button>
    </form>
  );
}

const COLUMNS = "sm:grid sm:grid-cols-[minmax(0,5fr)_9.5rem_minmax(0,6fr)] sm:gap-x-6";

/** Every document against one time axis, with versions of the same thing kept together. */
function Register({ docs }: { docs: Doc[] }) {
  const span = timeSpan(docs);
  return (
    <section aria-label="All documents">
      <div className={`hidden pb-2 text-sm text-muted ${COLUMNS}`}>
        <span>Document</span>
        <span>Status</span>
        <Axis span={span} />
      </div>
      {families(docs).map((family) => (
        <ul key={family[0].id} className="border-t border-ink">
          {family.map((doc, index) => (
            <li
              key={doc.id}
              className={`py-3 ${COLUMNS} ${index > 0 ? "border-t border-line" : ""}`}
            >
              <div className={index > 0 ? "pl-5" : ""}>
                <Link
                  to={`/documents/${doc.id}`}
                  className="font-medium underline decoration-ink/25 underline-offset-3 hover:decoration-green"
                >
                  {doc.title}
                </Link>
                <p className="text-sm text-muted">{period(doc, docs)}</p>
              </div>
              <div className={index > 0 ? "pl-5 sm:pl-0" : ""}>
                <StandingMark doc={doc} docs={docs} />
                <Progress doc={doc} />
              </div>
              <div className="hidden sm:block">
                <PeriodBar doc={doc} docs={docs} span={span} />
              </div>
            </li>
          ))}
        </ul>
      ))}
      <p className="flex flex-wrap gap-x-6 gap-y-1 border-t border-ink pt-3 text-sm text-muted max-sm:hidden">
        <span className="inline-flex items-center gap-2">
          <span className="h-4 border-l-2 border-ink" />
          Today
        </span>
        <Key look="bg-green">In force</Key>
        <Key look="bg-past">Replaced</Key>
        <Key look="border border-green">Not yet in force</Key>
        <Key look="gap-hatch">Amended, but that text is not uploaded</Key>
      </p>
    </section>
  );
}

function Key({ look, children }: { look: string; children: string }) {
  return (
    <span className="inline-flex items-center gap-2">
      <span className={`h-2.5 w-5 ${look}`} />
      {children}
    </span>
  );
}

function Progress({ doc }: { doc: Doc }) {
  if (doc.status === "failed") return <p className="text-sm">{doc.error}</p>;
  if (doc.status === "queued") return <p className="text-sm text-muted">Waiting its turn</p>;
  if (doc.status !== "processing" || !doc.page_count) return null;
  return (
    <p className="text-sm text-muted">
      {doc.pages_done < doc.page_count
        ? `Page ${doc.pages_done} of ${doc.page_count}`
        : "Preparing for search"}
    </p>
  );
}
