// What the three screens share: the documents, the conversation, and the open source page.
// It lives above the screens, so switching between them loses nothing.

import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { type Answer, api, type Doc, type Me } from "./api";

export type Turn = {
  id: number;
  question: string;
  asOf: string | null;
  answer?: Answer;
  error?: string;
};

export type Source = { id: string; title: string; page: number; pages: number; quote?: string };

type Workspace = {
  me: Me;
  docs: Doc[] | null; // null until the first load
  docsError: string | null;
  reload: () => Promise<void>;
  turns: Turn[];
  ask: (question: string, asOf: string | null) => void;
  retry: (turn: Turn) => void;
  source: Source | null;
  openSource: (source: Source | null) => void;
};

const Context = createContext<Workspace | null>(null);

export function useWorkspace(): Workspace {
  const workspace = useContext(Context);
  if (!workspace) throw new Error("useWorkspace needs a WorkspaceProvider");
  return workspace;
}

const POLL_MS = 2000;

export function WorkspaceProvider({ me, children }: { me: Me; children: ReactNode }) {
  const [docs, setDocs] = useState<Doc[] | null>(null);
  const [docsError, setDocsError] = useState<string | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [source, openSource] = useState<Source | null>(null);
  const latest = useRef(0);

  const reload = useCallback(async () => {
    const mine = ++latest.current;
    try {
      const loaded = await api.documents();
      // An older, slower reply must not overwrite a newer one.
      if (mine !== latest.current) return;
      setDocs(loaded);
      setDocsError(null);
    } catch (caught) {
      if (mine === latest.current) setDocsError((caught as Error).message);
    }
  }, []);
  useEffect(() => {
    reload();
  }, [reload]);

  // While anything is being processed, keep asking how far it is.
  const busy = docs?.some((doc) => doc.status === "queued" || doc.status === "processing");
  useEffect(() => {
    if (!busy) return;
    const timer = setInterval(reload, POLL_MS);
    return () => clearInterval(timer);
  }, [busy, reload]);

  const send = useCallback(async (turn: Turn) => {
    const update = (change: Partial<Turn>) =>
      setTurns((all) => all.map((t) => (t.id === turn.id ? { ...t, ...change } : t)));
    update({ error: undefined });
    try {
      update({ answer: await api.ask(turn.question, turn.asOf) });
    } catch (caught) {
      update({ error: (caught as Error).message });
    }
  }, []);
  const ask = useCallback(
    (question: string, asOf: string | null) => {
      const turn = { id: Date.now(), question, asOf };
      setTurns((all) => [...all, turn]);
      send(turn);
    },
    [send],
  );

  const value = useMemo(
    () => ({ me, docs, docsError, reload, turns, ask, retry: send, source, openSource }),
    [me, docs, docsError, reload, turns, ask, send, source],
  );
  return <Context value={value}>{children}</Context>;
}
