# DocAI

Document Q&A that knows when one document replaces another. See [PROJECT.md](PROJECT.md)
for the spec.

**Status:** steps 1 and 2 of 8 are done: login, tenant isolation, PDF upload, OCR and
chunking. There is no search, AI or UI yet.

## Run it

Needs Docker.

1. Copy `.env.example` to `.env` and fill in the three values.
2. `docker compose up -d --build`
3. Open http://localhost:8000/docs

The database passwords are set when the volume is first created, so changing them in `.env`
later has no effect on an existing database.

## Test it

```
docker compose run --rm --build test
```

The tests run in a container because they use real Tesseract and poppler. They also use real
Postgres, in a separate `docai_test` database that is recreated each run.

## How tenants are kept apart

1. **The API** takes the tenant from the signed login token, never from the request, and
   filters every query by it.
2. **Postgres** row-level security hides other tenants' rows even if a query forgets the
   filter. The API logs in as `docai_app`, which owns no tables and cannot bypass this.

The tenant is set per transaction, so it cannot carry over to the next request on the same
connection. If none is set, no rows are visible. The one exception is `find_login`, a
database function that looks up a single email at login, before the tenant is known.

## How a PDF is processed

`POST /documents` saves the file, adds a row with status `queued`, and returns at once. A
separate worker container then does the slow part. Poll `GET /documents/{id}` to follow it:
`queued`, `processing` (with pages done), then `ready`, or `failed` with a reason.

1. **Text.** Each page's own text is read with pypdf. Only a page with none is drawn as an
   image and read by Tesseract.
2. **Chunks.** Each page is split at paragraphs, then lines, sentences and words, into chunks
   of up to 2000 characters that overlap by up to 400. A chunk never crosses a page, so a
   citation can point at exactly one page.
3. **Save.** All chunks and the `ready` status are saved in one transaction.

**The queue** is the `documents` table. The worker finds its next document with
`claim_document`, a database function that sees every tenant but returns only ids. The worker
then sets that tenant and works under row-level security like the API does. If a worker dies,
its document is picked up again after 5 minutes, up to 3 attempts.

## Known limitations

- OCR reads English only.
- A page with any text of its own is not OCRed, so a scan with a typed header or page number
  keeps only that typed text.
- A sentence that runs over a page break is split between two chunks.
- One worker takes documents in order of upload, so a long scan delays everyone behind it.
- Files are at most 50 MB and 1000 pages. The API checks the size after receiving the file,
  so the public deployment also needs a limit in its reverse proxy.
- Files are stored in a Docker volume until the AWS step moves them to S3.
- One email belongs to one organisation.
- No email is sent. An admin passes on temporary passwords, and there is no self-service
  reset: a sole admin who forgets their password is locked out.
- Sign-up reveals whether an email is already registered.
- No rate limit on login attempts yet.
- Changing a password does not cancel tokens already issued. They last up to 60 minutes.
  Removing a user does take effect at once.
