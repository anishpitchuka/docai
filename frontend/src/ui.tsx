// The small pieces every screen is built from.

import {
  type ButtonHTMLAttributes,
  type InputHTMLAttributes,
  type ReactNode,
  useCallback,
  useId,
  useState,
} from "react";
import type { Doc } from "./api";
import { type Standing, standing } from "./versions";

const LOOKS = {
  main: "bg-green text-sheet hover:bg-ink border-green hover:border-ink",
  plain: "bg-sheet border-ink/60 hover:border-ink hover:bg-green-wash",
  danger: "bg-sheet border-red text-red hover:bg-red-wash",
};

export function buttonLook(look: keyof typeof LOOKS = "plain") {
  return `inline-flex min-h-10 items-center justify-center border px-4 py-1.5 text-sm font-semibold disabled:opacity-50 ${LOOKS[look]}`;
}

export function Button({
  look = "plain",
  className = "",
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { look?: keyof typeof LOOKS }) {
  return <button type="button" className={`${buttonLook(look)} ${className}`} {...rest} />;
}

export const linkLook =
  "font-medium text-green underline decoration-green/40 underline-offset-3 hover:decoration-green";

export const inputLook =
  "min-h-10 w-full border border-ink/50 bg-sheet px-3 py-1.5 text-base sm:text-sm disabled:opacity-50 file:mr-3 file:border-r file:border-ink/50 file:pr-3 file:font-semibold file:text-green";

export function Field({
  label,
  hint,
  ...input
}: InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: string }) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-sm font-semibold">
        {label}
      </label>
      <input id={id} aria-describedby={hint && `${id}-hint`} className={inputLook} {...input} />
      {hint && (
        <p id={`${id}-hint`} className="mt-1 text-sm text-muted">
          {hint}
        </p>
      )}
    </div>
  );
}

export function Loading({ children }: { children: ReactNode }) {
  return (
    <p role="status" className="flex items-center gap-3 py-6 text-muted">
      <span className="h-4 w-1.5 animate-pulse bg-green motion-reduce:animate-none" />
      {children}
    </p>
  );
}

export function ErrorNote({ message, retry }: { message: string; retry?: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center gap-x-4 gap-y-2 bg-red-wash px-4 py-3">
      <p className="text-sm text-red">{message}</p>
      {retry && <Button onClick={retry}>Try again</Button>}
    </div>
  );
}

export function Warning({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div role="note" className="bg-amber-wash px-4 py-3 text-sm">
      <p className="font-semibold text-amber">{title}</p>
      <p className="mt-0.5">{children}</p>
    </div>
  );
}

export function Empty({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="max-w-xl border-t border-ink py-6">
      <h2 className="text-lg font-semibold">{title}</h2>
      <div className="mt-2 text-muted">{children}</div>
    </div>
  );
}

const STANDING: Record<Standing, { label: string; mark: string; text: string }> = {
  "in force": { label: "In force", mark: "bg-green", text: "text-green" },
  replaced: { label: "Replaced", mark: "bg-past", text: "text-muted" },
  upcoming: { label: "Not yet in force", mark: "border border-green", text: "text-green" },
  waiting: { label: "Processing", mark: "bg-ink/30 animate-pulse", text: "text-muted" },
  failed: { label: "Failed", mark: "bg-red", text: "text-red" },
};

export function StandingMark({ doc, docs }: { doc: Doc; docs: Doc[] }) {
  const { label, mark, text } = STANDING[standing(doc, docs)];
  return (
    <span className={`inline-flex items-center gap-2 text-sm font-medium ${text}`}>
      <span className={`h-2.5 w-2.5 ${mark}`} />
      {label}
    </span>
  );
}

/** Runs an action once at a time and keeps its error, for forms and buttons. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = useCallback(async (action: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }, []);
  return { busy, error, run };
}
