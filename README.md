# DocAI

Document Q&A that knows when one document replaces another. See [PROJECT.md](PROJECT.md)
for the spec.

**Status:** steps 1 to 4 of 8 are done: login, tenant isolation, PDF upload, OCR, chunking,
search, and the answering flow with page citations. The language model is still a mock that
copies the best-matching sentence, so answers are not yet written by AI. There is no UI.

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
   image and read by Tesseract. If pypdf ran words together ("Ifyouneedthat"), which shows as
   24 or more letters in a row, that page is read again with pdfplumber, which finds spaces by
   measuring the gaps between letters.
2. **Chunks.** Each page is split at paragraphs, then lines, sentences and words, into chunks
   of up to 500 tokens that overlap by up to 100. Tokens are counted by the embedding
   model itself, which ignores anything past 512, so no chunk is cut off. A chunk never crosses a page, so a
   citation can point at exactly one page.
3. **Save.** All chunks and the `ready` status are saved in one transaction.

**The queue** is the `documents` table. The worker finds its next document with
`claim_document`, a database function that sees every tenant but returns only ids. The worker
then sets that tenant and works under row-level security like the API does. If a worker dies,
its document is picked up again after 5 minutes, up to 3 attempts.

## How search works

`POST /search` takes a question and returns the best passages with their document and page.

1. **By meaning.** At upload, a small local model (`bge-small-en-v1.5`) turns each chunk into
   384 numbers, stored with pgvector. The question gets the same treatment, and the 30
   chunks with the closest numbers are kept.
2. **By words.** Postgres full-text search ranks chunks that share words with the question,
   and the top 30 are kept. This catches exact names and codes that step 1 can miss.
3. **Combine.** The two scores are on different scales, so only positions count: a chunk earns
   1 / (60 + position) from each list (reciprocal rank fusion).
4. **Rerank.** A second local model (`ms-marco-MiniLM-L6-v2`) reads
   the question together with each of the top 20 chunks and puts them in their final order.
   It takes most of the search time. Set `RERANK=false` in `.env` to turn it off.

Steps 1 to 3 are one SQL query. Each search filters by tenant before it picks its top 30, so
another tenant's chunks cannot even take up places. Row-level security is still underneath.

There is no vector or keyword index on purpose. Postgres uses the tenant index to reach one
tenant's chunks and compares them all, which is exact. An approximate vector index (HNSW)
is worth adding when a single tenant has very many chunks.

## How a question is answered

`POST /ask` runs three steps, built as a LangGraph graph in `app/answering.py`:

1. **Classify.** The model sorts the question into: current answer, as of a date, what changed,
   or out of scope. Out of scope ("write me a poem") stops here.
2. **Retrieve.** The search above finds the best 5 passages. If there are none, or the best one
   scores very low, it stops here with "not found" and no second model call.
3. **Generate.** The model returns each sentence of the answer with a passage number and an
   exact quote from it, or nothing if the answer is not there.

**The model does not get the last word.** Code checks that each quote really is in the passage
it names. A sentence that fails is removed, and if none are left the answer is "not found".
The document and page come from our database, never from the model, so it cannot invent a
citation. This proves that the quote is real, not that the sentence describes it correctly.

**The daily cap.** `DAILY_MODEL_CALLS` (500 by default) limits model calls across all tenants.
The count is in Postgres, so it survives restarts and is shared by every process. Checking and
adding one is a single SQL statement, so simultaneous requests cannot pass the limit. It is
counted before the call, so failed calls count too. After that, `/ask` returns 429 until
midnight UTC. All code gets its model from `get_model()`, which does the counting.

**The hourly limit.** Each user can ask `HOURLY_QUESTIONS` (30 by default) an hour, counting
`/ask` and `/search` together, so one person cannot use up the daily cap for everyone. The count
is kept on the user's row, and checking and adding one is again a single statement. After that,
they get 429 until the hour is over.

**The low-score check** compares the best passage's reranker score with a minimum of -8. On the
40 questions below plus 20 that the documents do not answer
(`docker compose run --rm eval python -m eval.not_found`):

| Questions | Stopped as "not found" |
|---|---|
| Answerable | 0 of 40 |
| Unanswerable | 9 of 20 |

The minimum was chosen on these same questions, so expect a little worse on new ones. It is
low on purpose: the two groups overlap, and at -5 it wrongly stopped 7 answerable questions.
It catches only clearly unrelated questions. The rest depend on the model saying that the
answer is not there, which cannot be measured until a real model replaces the mock.

## Search results so far

40 questions on the demo documents, each with one expected page: 15 original and 25 harder
ones that avoid the documents' wording. All were written from the source pages before any
search was run on them, and none has been changed since.

"Top 5" and "first" count questions where a chunk from the expected page is in the top 5, or
is the first result. "Answer" is stricter: the chunk must contain the answer's own words. It
was recorded for the 25 harder questions only.

| Run | Search | Top 5 (of 40) | First (of 40) | Answer (of 25) | Time |
|---|---|---|---|---|---|
| 1. Baseline, 2000-character chunks | Vector | 33 | 16 | 19 | 0.07 s |
| | Hybrid | 35 | 26 | 18 | 0.07 s |
| | Hybrid + reranking | 35 | 20 | 20 | 2.3 s |
| 2. 500-token chunks | Vector | 34 | 20 | 19 | 0.05 s |
| | Hybrid | 32 | 26 | 18 | 0.04 s |
| | Hybrid + reranking | 36 | 23 | 21 | 2.6 s |
| 3. Run 2 + pdfplumber on every page | Vector | 35 | 20 | 19 | 0.04 s |
| | Hybrid | 35 | 25 | 19 | 0.04 s |
| | Hybrid + reranking | 36 | 20 | 20 | 2.4 s |
| **4. Run 2 + pdfplumber on damaged pages only (current)** | Vector | 36 | 20 | 21 | 0.03 s |
| | Hybrid | 33 | 25 | 18 | 0.03 s |
| | **Hybrid + reranking (default)** | **36** | **22** | **21** | **2.6 s** |

One question is 2.5 points, so differences of one to three questions may be chance. Times are
the median of 10 questions on a 12-thread laptop with no GPU.

- **Token-sized chunks** stopped 56 of 306 chunks being cut off, but did not clearly improve
  search. Hybrid found three fewer pages in the top 5, with the same number in first place.
- **Reranking** finds three more pages in the top 5 than hybrid alone, but puts three fewer in
  first place and takes about 80 times as long. It is on because an answer is written from all
  five passages, so being among them matters more than being first.
- **pdfplumber** repairs the Requests manual, where pypdf loses spaces. The scores barely
  move, but passages and quotes become readable. It is used only on damaged pages because it
  reads straight across table columns, which mixes the old and new wording in RBI's amendment
  circular.

The 100-question eval in step 7 will revisit all three.

To repeat the current run (about 5 minutes, mostly embedding and reranking):

```
python demo/fetch.py
docker compose up -d --build
docker compose run --rm eval
```

The documents are six RBI circulars, downloaded from rbi.org.in, and the Requests 2.34.2
manual (Apache 2.0), which is in `demo/`.

## Known limitations

- Missing spaces are only noticed in runs of 24 letters or more. Shorter ones are left as they
  are: on 2 of the manual's 125 pages, single joined words such as "Sessionmethod" remain.
- Changing the chunk size or how text is read does not update documents already processed. Upload them again.
- The mock model matches words, not meaning. It needs a sentence with at least two thirds of
  the question's main words, so it often says "not found" when an answer is worded differently,
  and can still quote a sentence that does not answer the question.
- "As of" and "what changed" questions are recognised, but answered from all documents with a
  warning, because versions come in step 5.
- With `RERANK=false` the low-score check is off, since only the reranker's score shows how
  good a match is.
- Search does not know about versions yet. Old and new circulars are searched alike, and some
  of the demo circulars are themselves marked "Withdrawn" by RBI.
- Search is for English only.
- The hourly limit restarts on the hour, so someone can ask up to twice the limit in a short time
  around it.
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
- No rate limit on login attempts or uploads yet.
- Changing a password does not cancel tokens already issued. They last up to 60 minutes.
  Removing a user does take effect at once.
