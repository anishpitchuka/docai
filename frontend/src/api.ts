// Every call to the server goes through here. The types mirror backend/app/schemas.py.

export type Me = {
  id: string;
  email: string;
  role: "admin" | "member";
  must_change_password: boolean;
  organisation: string;
};

export type LikelyReplacement = {
  document_id: string;
  title: string;
  effective_date: string | null;
  shared: number;
};

export type Doc = {
  id: string;
  title: string;
  created_at: string;
  status: "queued" | "processing" | "ready" | "failed";
  error: string | null;
  page_count: number | null;
  pages_done: number;
  ocr_pages: number;
  effective_date: string | null;
  uncertain_from: string | null;
  replaced_by: string | null;
  may_replace: LikelyReplacement[];
};

export type Citation = {
  number: number;
  document_id: string;
  title: string;
  page: number;
  quote: string;
  effective_date: string | null;
};

export type Answer = {
  status: "answered" | "not_found" | "out_of_scope";
  intent: "current" | "as_of" | "what_changed" | "out_of_scope";
  answer: string;
  citations: Citation[];
  note: string | null;
  as_of: string | null;
  uncertain: boolean;
};

export type Side = { page: number; spans: { text: string; changed: boolean }[] };
export type Change = {
  kind: "changed" | "added" | "removed";
  old: Side | null;
  new: Side | null;
};
export type Comparison = { same: number; changes: Change[] };

export type DocEdit = Partial<Pick<Doc, "title" | "effective_date" | "uncertain_from">>;

// sessionStorage: signing in lasts for this tab, and closing it signs out.
const TOKEN = "docai-token";
export const token = {
  get: () => sessionStorage.getItem(TOKEN),
  set: (value: string) => sessionStorage.setItem(TOKEN, value),
  clear: () => sessionStorage.removeItem(TOKEN),
};

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

let onSignedOut = () => {};
/** Called when the server stops accepting the token, for example after an hour. */
export function whenSignedOut(callback: () => void) {
  onSignedOut = callback;
}

async function request(method: string, path: string, body?: unknown): Promise<Response> {
  const sent = token.get();
  const headers: Record<string, string> = sent ? { Authorization: `Bearer ${sent}` } : {};
  const isForm = body instanceof FormData;
  if (body !== undefined && !isForm) headers["Content-Type"] = "application/json";
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers,
      body: isForm ? body : body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("Cannot reach the server. Check your connection and try again.", 0);
  }
  if (response.ok) return response;
  if (response.status === 401 && sent) onSignedOut();
  throw new ApiError(await explain(response), response.status);
}

/** The server's own message if it sent one. It writes them for users. */
async function explain(response: Response): Promise<string> {
  const detail = await response.json().then(
    (body) => body?.detail,
    () => undefined,
  );
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail[0]?.msg) {
    return `${String(detail[0].loc?.at(-1) ?? "").replaceAll("_", " ")}: ${detail[0].msg}`;
  }
  if (response.status === 413) return "This file is too large.";
  return "The server had a problem. Try again in a moment.";
}

async function json<T>(method: string, path: string, body?: unknown): Promise<T> {
  return (await request(method, path, body)).json();
}

type Token = { access_token: string };

export const api = {
  signIn: (email: string, password: string) =>
    json<Token>("POST", "/auth/login", { email, password }),
  signUp: (organisation: string, email: string, password: string) =>
    json<Token>("POST", "/auth/signup", { organisation, email, password }),
  signUpOpen: async () => (await json<{ open: boolean }>("GET", "/auth/signup")).open,
  me: () => json<Me>("GET", "/auth/me"),
  changePassword: (current_password: string, new_password: string) =>
    request("POST", "/auth/change-password", { current_password, new_password }),

  documents: () => json<Doc[]>("GET", "/documents"),
  upload: (form: FormData) => json<Doc>("POST", "/documents", form),
  edit: (id: string, fields: DocEdit) => json<Doc>("PATCH", `/documents/${id}`, fields),
  remove: (id: string) => request("DELETE", `/documents/${id}`),
  confirmReplaces: (newer: string, older: string) =>
    json<Doc>("PUT", `/documents/${newer}/replaces/${older}`),
  rejectReplaces: (newer: string, older: string) =>
    json<Doc>("DELETE", `/documents/${newer}/replaces/${older}`),
  page: async (id: string, page: number) =>
    (await request("GET", `/documents/${id}/pages/${page}`)).blob(),
  changes: (newer: string, older: string) =>
    json<Comparison>("GET", `/documents/${newer}/changes-since/${older}`),

  ask: (question: string, as_of: string | null) =>
    json<Answer>("POST", "/ask", { question, as_of }),
  feedback: (question: string, answer: string, helpful: boolean) =>
    request("POST", "/ask/feedback", { question, answer, helpful }),
};
