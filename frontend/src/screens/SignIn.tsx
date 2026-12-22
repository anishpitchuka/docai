import { type FormEvent, type ReactNode, useEffect, useState } from "react";
import { api } from "../api";
import { Button, ErrorNote, Field, linkLook, useAction } from "../ui";

function Frame({ title, intro, children }: { title: string; intro: string; children: ReactNode }) {
  return (
    <main className="mx-auto max-w-md px-4 pt-10 pb-16 sm:pt-24">
      <p className="border-b border-ink pb-3 text-lg font-bold">DocAI</p>
      <h1 className="mt-8 text-2xl font-semibold">{title}</h1>
      <p className="mt-2 text-muted">{intro}</p>
      {children}
    </main>
  );
}

const values = (event: FormEvent<HTMLFormElement>) => {
  event.preventDefault();
  const form = new FormData(event.currentTarget);
  return (name: string) => String(form.get(name) ?? "");
};

export function SignIn({ ended, onToken }: { ended: boolean; onToken: (token: string) => void }) {
  const [joining, setJoining] = useState(false);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    // If this fails, the sign-up link simply stays hidden.
    api.signUpOpen().then(setOpen, () => {});
  }, []);
  const { busy, error, run } = useAction();
  const submit = (event: FormEvent<HTMLFormElement>) => {
    const get = values(event);
    run(async () => {
      const { access_token } = joining
        ? await api.signUp(get("organisation"), get("email"), get("password"))
        : await api.signIn(get("email"), get("password"));
      onToken(access_token);
    });
  };
  return (
    <Frame
      title={joining ? "Create an organisation" : "Sign in"}
      intro="Ask your documents a question, and get the answer that applies on the date you mean."
    >
      <form key={String(joining)} onSubmit={submit} className="mt-6 space-y-5">
        {ended && !error && (
          <p role="status" className="bg-amber-wash px-4 py-3 text-sm">
            Your session has ended. Sign in again to continue.
          </p>
        )}
        {joining && (
          <Field label="Organisation" name="organisation" required maxLength={200} autoFocus />
        )}
        <Field label="Email" name="email" type="email" required autoComplete="username" />
        <Field
          label="Password"
          name="password"
          type="password"
          required
          minLength={joining ? 10 : undefined}
          maxLength={128}
          hint={joining ? "At least 10 characters." : undefined}
          autoComplete={joining ? "new-password" : "current-password"}
        />
        {error && <ErrorNote message={error} />}
        <Button type="submit" look="main" disabled={busy} className="w-full">
          {busy ? "Please wait…" : joining ? "Create organisation" : "Sign in"}
        </Button>
      </form>
      {open && (
        <p className="mt-6 text-sm text-muted">
          {joining ? "Already have an account? " : "New here? "}
          <button type="button" className={linkLook} onClick={() => setJoining(!joining)}>
            {joining ? "Sign in" : "Create an organisation"}
          </button>
        </p>
      )}
    </Frame>
  );
}

/** Members start with a temporary password, and the server refuses all else until it is changed. */
export function ChangePassword({ onDone, onSignOut }: { onDone: () => void; onSignOut: () => void }) {
  const { busy, error, run } = useAction();
  return (
    <Frame
      title="Choose your own password"
      intro="You signed in with a temporary password. Replace it to continue."
    >
      <form
        className="mt-6 space-y-5"
        onSubmit={(event) => {
          const get = values(event);
          run(async () => {
            await api.changePassword(get("current"), get("new"));
            onDone();
          });
        }}
      >
        <Field
          label="Temporary password"
          name="current"
          type="password"
          required
          autoComplete="current-password"
        />
        <Field
          label="New password"
          name="new"
          type="password"
          required
          minLength={10}
          maxLength={128}
          hint="At least 10 characters."
          autoComplete="new-password"
        />
        {error && <ErrorNote message={error} />}
        <Button type="submit" look="main" disabled={busy} className="w-full">
          {busy ? "Please wait…" : "Save and continue"}
        </Button>
      </form>
      <button type="button" className={`mt-6 text-sm ${linkLook}`} onClick={onSignOut}>
        Sign out
      </button>
    </Frame>
  );
}
