import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { Button, ErrorNote, Loading } from "./ui";
import { type Source, useWorkspace } from "./workspace";

/** Shows a page of the original PDF, so a quote can be checked against the source. */
export function PageViewer() {
  const { source, openSource } = useWorkspace();
  // The key makes each opened source start fresh on its own page.
  return source && <Viewer key={`${source.id}-${source.page}`} source={source} onClose={() => openSource(null)} />;
}

function Viewer({ source, onClose }: { source: Source; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [page, setPage] = useState(source.page);
  const [image, setImage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  // showModal keeps the keyboard inside the dialog and makes Escape close it.
  useEffect(() => dialog.current?.showModal(), []);

  // `attempt` is here to load the page again on retry.
  useEffect(() => {
    let current = true;
    let url: string | undefined;
    setImage(null);
    setError(null);
    api.page(source.id, page).then(
      (blob) => {
        if (!current) return;
        url = URL.createObjectURL(blob);
        setImage(url);
      },
      (caught) => current && setError(caught.message),
    );
    return () => {
      current = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [source.id, page, attempt]);

  return (
    <dialog
      ref={dialog}
      onClose={onClose}
      onClick={(event) => event.target === dialog.current && dialog.current.close()}
      aria-label={`Source: ${source.title}`}
      className="m-0 ml-auto h-dvh max-h-none w-full max-w-3xl bg-paper text-ink"
    >
      <div className="flex h-full flex-col">
        <div className="border-b border-ink px-4 py-3 sm:px-6">
          <div className="flex items-start gap-4">
            <h2 className="min-w-0 flex-1 font-semibold">{source.title}</h2>
            <Button onClick={() => dialog.current?.close()}>Close</Button>
          </div>
          <div className="mt-2 flex items-center gap-3 text-sm">
            <Button disabled={page <= 1} onClick={() => setPage(page - 1)}>
              Previous
            </Button>
            <span aria-live="polite">
              Page {page} of {source.pages}
            </span>
            <Button disabled={page >= source.pages} onClick={() => setPage(page + 1)}>
              Next
            </Button>
          </div>
        </div>
        {source.quote && (
          <div className="border-b border-line bg-green-wash px-4 py-3 text-sm sm:px-6">
            {page === source.page ? (
              <p className="max-h-32 overflow-y-auto">
                <span className="font-semibold">Look for: </span>
                <q className="font-source text-base">{source.quote}</q>
              </p>
            ) : (
              <p>
                The quote is on{" "}
                <button type="button" className="font-semibold underline" onClick={() => setPage(source.page)}>
                  page {source.page}
                </button>
                .
              </p>
            )}
          </div>
        )}
        <div className="min-h-0 flex-1 overflow-auto p-4 sm:p-6">
          {error && <ErrorNote message={error} retry={() => setAttempt(attempt + 1)} />}
          {!error && !image && <Loading>Loading page {page}…</Loading>}
          {image && (
            <img
              src={image}
              alt={`Page ${page} of ${source.title}`}
              className="w-full border border-line"
            />
          )}
        </div>
      </div>
    </dialog>
  );
}
