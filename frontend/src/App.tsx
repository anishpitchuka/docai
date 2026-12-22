import { useCallback, useEffect, useState } from "react";
import { Navigate, NavLink, Route, Routes } from "react-router";
import { ApiError, api, type Me, token, whenSignedOut } from "./api";
import { PageViewer } from "./PageViewer";
import { Ask } from "./screens/Ask";
import { Compare } from "./screens/Compare";
import { DocumentPage } from "./screens/DocumentPage";
import { Documents } from "./screens/Documents";
import { ChangePassword, SignIn } from "./screens/SignIn";
import { WorkspaceProvider } from "./workspace";
import { ErrorNote, Loading, linkLook } from "./ui";

export function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [signedIn, setSignedIn] = useState(token.get() !== null);
  const [ended, setEnded] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const signOut = useCallback((expired: boolean) => {
    token.clear();
    setMe(null);
    setSignedIn(false);
    setEnded(expired);
  }, []);
  useEffect(() => whenSignedOut(() => signOut(true)), [signOut]);

  const loadMe = useCallback(() => {
    setError(null);
    api.me().then(setMe, (caught) => {
      if (!(caught instanceof ApiError && caught.status === 401)) setError(caught.message);
    });
  }, []);
  useEffect(() => {
    if (signedIn) loadMe();
  }, [signedIn, loadMe]);

  if (!signedIn) {
    return (
      <SignIn
        ended={ended}
        onToken={(value) => {
          token.set(value);
          setSignedIn(true);
        }}
      />
    );
  }
  if (!me) {
    return (
      <main className="mx-auto max-w-6xl p-4 sm:p-8">
        {error ? <ErrorNote message={error} retry={loadMe} /> : <Loading>Signing in…</Loading>}
      </main>
    );
  }
  if (me.must_change_password) {
    return <ChangePassword onDone={loadMe} onSignOut={() => signOut(false)} />;
  }
  return (
    // The key starts everything afresh for another user, so nothing carries over.
    <WorkspaceProvider key={me.id} me={me}>
      <header className="border-b border-ink bg-paper">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-8 px-4 sm:px-8">
          <p className="py-3 text-lg font-bold">DocAI</p>
          <nav aria-label="Screens" className="order-last -mx-1 flex w-full sm:order-none sm:w-auto">
            {["Documents", "Ask", "Compare"].map((name) => (
              <NavLink
                key={name}
                to={`/${name.toLowerCase()}`}
                className={({ isActive }) =>
                  `border-b-3 px-3 pt-2.5 pb-2 font-medium sm:pt-3.5 sm:pb-3 ${
                    isActive ? "border-green" : "border-transparent text-muted hover:text-ink"
                  }`
                }
              >
                {name}
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto flex min-w-0 items-center gap-4 text-sm">
            <span className="truncate" title={me.email}>
              {me.organisation}
            </span>
            <button type="button" className={linkLook} onClick={() => signOut(false)}>
              Sign out
            </button>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-4 pt-6 pb-16 sm:px-8 sm:pt-8">
        <Routes>
          <Route path="/documents" element={<Documents />} />
          <Route path="/documents/:id" element={<DocumentPage />} />
          <Route path="/ask" element={<Ask />} />
          <Route path="/compare" element={<Compare />} />
          <Route path="*" element={<Navigate to="/documents" replace />} />
        </Routes>
      </main>
      <PageViewer />
    </WorkspaceProvider>
  );
}
