# DocAI

## What it does
A company uploads documents and asks questions. Answers cite their source, come from the
current version, and say "not found" when the evidence is weak.
The difference from a basic RAG: it knows when one document replaces another.

## Features
1. Tenants (organisations) with JWT login; no tenant can ever see another's data.
   - Sign-up creates the organisation and its first admin.
   - The admin adds members with a temporary password. No email is sent.
   - One email belongs to one organisation (a known limitation, noted in the README).
   - Roles: a member uploads and asks. An admin can do all of that, plus manage users and
     delete documents.
2. Upload PDFs. Extract native text first; OCR only pages with none. Process in the
   background and show status.
3. Recursive chunking, sized by the embedding model's tokens so nothing is cut off (start at
   500 tokens, 20% overlap; tune with the eval).
4. Versions: each document has an effective date and may replace another. Detect likely
   replacements and ask the user to confirm.
5. Hybrid search (vector + full-text), reranking, filtered by tenant and as-of date.
6. LangGraph with 3 nodes: classify intent, retrieve, generate with citations.
   Intents: current answer, as-of-date, what changed, out of scope.
7. Feedback button on answers.

## Why pgvector, not FAISS
Tenant and date filters run in the same query as the search, and there is one store to
back up.

## UI
- Documents: upload, status, version timeline
- Ask: chat with citations that open the source page, and an as-of date picker
- Compare: what changed between two versions
Every screen has loading, empty and error states, and works on a phone.
Plain ops-tool look: off-white, near-black text, one dark green accent.

## Demo data
Public RBI circulars and one open-source library's docs, as two tenants.

## Security
Each of these needs a test.
- `ALLOW_SIGNUP` setting, off in production.
- Rate limits: login by IP, questions and uploads by user.
- Upload size limits.
- A global daily cap on model calls.

## Build order
1. Compose, database, auth, tenant isolation tests
2. Ingestion and OCR
3. Retrieval
4. LangGraph answers with citations
5. Versioning and as-of queries
6. UI
7. Eval
8. AWS deploy, HTTPS, CI with GitHub Actions

## Eval
About 100 hand-checked questions: retrieval recall@5, citation accuracy, outdated-answer
rate against a plain RAG baseline, latency p50/p95, cost per query.

## Not now
Kubernetes, fine-tuning, SSO, billing.

## Done when
It runs on a public HTTPS URL, tests pass, and the README has real eval numbers.
