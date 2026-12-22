# DocAI

Document Q&A that knows when one document replaces another. See [PROJECT.md](PROJECT.md)
for the spec.

**[Watch the 2-minute demo](docs/demo.mp4)**, recorded on the live site. It has captions and no sound, and the waits
for answers are cut.

**Live site:** https://docai-anish.duckdns.org. It is switched on only for demos, to save money, and
sign-up is closed.

**Status:** all 8 steps are built and deployed. Two parts of the evaluation are still missing: the
comparison with a plain RAG baseline, and response times (p50 and p95). See the limitations at the end.
Answers are written by Amazon Nova 2 Lite on the live site, and by a free mock when you run it yourself.

![Documents: when each version was in force](docs/screenshots/documents.png)

## Run it

Needs Docker.

1. Copy `.env.example` to `.env` and fill in the three secrets.
2. `docker compose up -d --build`
3. Open http://localhost:3000 and create an organisation. The API's own pages are at
   http://localhost:8000/docs

To work on the interface with live reload: `cd frontend`, `npm install`, `npm run dev`, then open
http://localhost:5173. It uses the API from step 2.

The database passwords are set when the volume is first created, so changing them in `.env`
later has no effect on an existing database.

## Test it

```
docker compose run --rm --build test
```

The tests run in a container because they use real Tesseract and poppler. They also use real
Postgres, in a separate `docai_test` database that is recreated each run.

GitHub Actions runs the same tests, and the frontend build, on every push. It has no access to AWS and
does not deploy.

## Deploy it on AWS

One EC2 server runs everything with Docker Compose: Caddy, the API, the worker and Postgres, with the
search models inside the API and the worker. Uploaded files go to a private S3 bucket and answers come
from Amazon Nova on Bedrock.

| Sydney, in US dollars a month | Running all the time | Stopped |
|---|---|---|
| Server, m7i-flex.large (2 CPUs, 8 GB) | 87.38 | 0 |
| Disk, 30 GB | 2.88 | 2.88 |
| Fixed address | 3.65 | 3.65 |
| S3, for 1 GB | 0.03 | 0.03 |
| **Total, before Nova at about $0.002 a question** | **about 94** | **about 6.50** |

About 20 hours of demos a month comes to about $9. Set up a budget alert before you start.

**Create it.** You need the AWS CLI, signed in with `aws login`, and Bash (Git Bash on Windows). The
server downloads the code from GitHub, so the repository must be public.

1. Run `deploy/create.sh <domain> <repository address>`. It prints the server's ID and address.
2. Point the domain at that address. A free name from duckdns.org works.
3. Open a shell on the server with `aws ssm start-session --region ap-southeast-2 --target <server ID>`, then
   `sudo -i` and `cd /opt/docai`. This needs AWS's Session Manager plugin. Setup is over when
   `/var/log/cloud-init-output.log` says "server-setup finished". If it stopped with an error, run
   `deploy/server-setup.sh <domain> <bucket> ap-southeast-2` again.
4. Create an organisation while the site is still closed:
   `docker compose exec api python -m app.new_organisation "Name" admin@example.com`
5. Open the site: `docker compose up -d web`. Caddy gets the HTTPS certificate by itself.

**Stop and start it.** The address, the data and the certificate stay, and the app starts by itself. The
server also stops itself at 1:00 every night in India, in case it is forgotten.

```
aws ec2 stop-instances --region ap-southeast-2 --instance-ids <server ID>
aws ec2 start-instances --region ap-southeast-2 --instance-ids <server ID>
```

**Delete it.** `deploy/delete.sh` lists what it found, asks you to type "delete", then removes the server
with its disk, the address, the firewall, the bucket with every file, and the role. Then it lists
anything left over. Remove the domain name yourself.

**Checked on the live site, 23 December 2026.** From a laptop, over the internet:

- HTTP goes to HTTPS, with a certificate from Let's Encrypt. Creating an account is refused (403).
- Of the ten ports tried, only 80 and 443 answered. The other eight included SSH, Postgres and the API.
- A second organisation got "not found" when it tried to open, view, edit, compare, link or delete a
  document of the first.
- A file in the bucket could not be read without signing in. The server's role could not list the bucket,
  write outside `uploads/` or call another model.
- After 20 sign-in attempts in 15 minutes, the next was refused.
- A scanned PDF was read with OCR and answered from. A question the documents do not answer got "not found".
- Eight questions took between 2.4 and 6.9 seconds each. That is too few for a p50 or p95.
- After a stop and a start, the site was back in 49 seconds with all its data.

**Choices.**
- *No AWS keys anywhere.* The server has an IAM role, and AWS gives it temporary keys that change by
  themselves. The role can call one model, use the uploads folder of one bucket, and be managed by
  Session Manager.
- *Only ports 80 and 443 are open.* There is no SSH. Session Manager works because the server calls AWS,
  so nothing has to listen. Postgres and the API can only be reached from inside Docker.
- *The bucket's file names are our own IDs*, starting with the tenant's. The browser never talks to S3: the
  API checks the tenant first, then fetches the file.
- *Secrets are generated on the server* and are never copied off it.
- *The server is in Sydney and Nova is in us-east-1.* This AWS account blocks servers in us-east-1. Only the
  question and the passages found for it go to Nova, never whole files.
- *One server* is cheap and easy to explain. The price is that the site is down while it is stopped.

## How tenants are kept apart

1. **The API** takes the tenant from the signed login token, never from the request, and
   filters every query by it.
2. **Postgres** row-level security hides other tenants' rows even if a query forgets the
   filter. The API logs in as `docai_app`, which owns no tables and cannot bypass this.

The tenant is set per transaction, so it cannot carry over to the next request on the same
connection. If none is set, no rows are visible. The one exception is `find_login`, a
database function that looks up a single email at login, before the tenant is known.

## Sign-up and rate limits

- **Sign-up** is closed unless `ALLOW_SIGNUP=true`. In production, switch it on, create your
  organisation, and switch it off again. The sign-in page hides the link while it is closed.
- **Sign-in:** 20 attempts per IP address in 15 minutes (`LOGIN_ATTEMPTS`), counted before the password
  is checked. Successful ones count too, so an office behind one address shares the 20.
- **Uploads:** 20 files per user per hour (`HOURLY_UPLOADS`). Rejected files count.

All counts are in Postgres and are checked and raised in one statement, so simultaneous requests cannot
pass a limit. The visitor's address comes from a header that Caddy writes itself. This is safe only while
port 8000 is not open to the internet.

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

Steps 1 to 3 are one SQL query. Each search filters by tenant and by date before it picks its top
30, so another tenant's chunks, or an outdated version's, cannot even take up places. Row-level security is still underneath.

There is no vector or keyword index on purpose. Postgres uses the tenant index to reach one
tenant's chunks and compares them all, which is exact. An approximate vector index (HNSW)
is worth adding when a single tenant has very many chunks.

## How a question is answered

`POST /ask` runs three steps, built as a LangGraph graph in `app/answering.py`:

1. **Classify.** The model sorts the question into: current answer, as of a date, what changed,
   or out of scope. Out of scope ("write me a poem") stops here.
2. **Retrieve.** The search above finds the best 5 passages in the documents in force on the date
   asked about, or today. If there are none, or the best one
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
answer is not there, which is measured under "Answer results".

## How versions work

A document has an `effective_date`, and may be `replaced_by` another. It is **in force** from its own
date until its replacement's date. Nothing else is stored, so there is no end date that could
disagree with the replacement. The link sits on the old document because one new document often
replaces several.

**Only a user makes a link.** When the worker finishes a document, it measures how much of each older
one reappears in it: the share of the old chunks that have a chunk at least 0.85 similar. At 40% or
more, the new document shows the old one under `may_replace`. That is only a question. Search ignores
it, and both documents stay in force until someone answers:

- `PUT /documents/{new}/replaces/{old}` for yes
- `DELETE /documents/{new}/replaces/{old}` for no, or to undo a yes

On the demo documents, real replacements shared 58% or more of their chunks, and unrelated documents
13% or less. The 40% was chosen on these same documents, so it may fit others less well.

A link is refused if the new document has no effective date, or one that is not after the old one's.
Dates therefore always increase along a chain, which also makes a circle impossible.

**As-of questions.** The date comes from the question ("as of 27 November 2025") or from `as_of` in
the request, and the question wins. A month or year alone means its last day. Every such answer says
which date it used, so a misread date is visible.

**What changed.** The best match's document is followed back through everything it replaced, up to 5
versions. Each version is searched separately, and the model gets the passages in date order. The
"From 8 May 2025:" in the answer comes from the database, not from the model.

**Known gaps.** `uncertain_from` marks the day a document's text was amended by a version that was
never uploaded. From that day until the next version, answers carry `"uncertain": true` and a note
saying why. As-of answers from a document with no effective date are marked the same way.

## The web interface

React, built by Vite and served by Caddy in the `web` container. Caddy also passes `/api` on to the
API, so the browser only ever talks to one address and no CORS rules are needed.

- **Documents** shows when each version was in force, on one time axis. Likely replacements appear as a
  question. If one old document has several likely replacements, the earliest is asked about first,
  because a later one probably replaced that one instead.
- **Ask** shows the date used, then each quote with its document, page and version. A page number opens
  that page of the original PDF. Uncertain and "not found" answers look different from normal ones.
- **Compare** shows every difference between two linked versions, side by side.

| Uncertain answer | Comparing two versions |
|---|---|
| ![Ask](docs/screenshots/ask-uncertain.png) | ![Compare](docs/screenshots/compare.png) |

**Choices.** The source page is a picture drawn by the server, because phones cannot open a PDF at a
given page inside a web page. Words copied from a document are always in a serif font, so a quote never
looks like the app talking. The theme removes Tailwind's own colours, so only the ones listed in
`frontend/src/index.css` can be used. The login token is kept in the browser tab's session storage:
closing the tab signs out, and a content security policy blocks scripts from anywhere else, since a
script on the page could read it.

**How Compare works** (`app/comparing.py`). It uses no language model, so it costs nothing and cannot
invent a change.

1. Both texts are rebuilt from their chunks and cut into sentences.
2. Sentences that appear in both are set aside, even if they moved or were renumbered.
3. Those left that share at least half of their words are paired as "changed", with the differing words
   marked. The rest are "added" or "removed".

Between the November 2025 and October 2026 card directions it finds 382 identical sentences, 21 changed
and 8 added passages.

**Feedback.** "Did this help?" saves the question, the answer and the yes or no in the `feedback` table.
Nothing in the interface shows it yet.

## The RBI versions

All files are from rbi.org.in, and `demo/fetch.py` downloads them.

| Old | New | In force from | What the new document says |
|---|---|---|---|
| Digital lending guidelines, 2022 | Digital Lending Directions, 2025 | 8 May 2025 | "With the issuance of these Directions, the instructions/guidelines contained in the circulars mentioned in the Annex - III issued by RBI stand repealed" (p. 20). The annex names the old one (p. 24). |
| Digital Lending Directions, 2025 | Commercial Banks – Credit Facilities Directions, 2025 | 28 Nov 2025 | "the existing Directions, instructions, and guidelines relating to Credit Facilities as applicable to commercial banks stand repealed" (p. 133) |
| Card Directions, 2022, and their 2024 amendment | Commercial Banks – Credit Cards and Debit Cards Directions, 2025 | 28 Nov 2025 | "the existing Directions, instructions, and guidelines relating to Credit Card and Debit Card: Issuance and Conduct as applicable for Commercial Banks stand repealed" (p. 34) |
| Each November 2025 text | The same directions, updated | 1 Oct 2026 | "(Updated as on October 1, 2026)" (p. 1) |

- **Only the first row names the old document.** The next two repeal by subject. The old documents are
  on RBI's list of circulars withdrawn on 28 November 2025, but that list does not say what replaced
  each one. The last row has no repeal line: it is one document with later amendments merged in.
- **Missing versions.** RBI also updated the credit facilities directions on 1 April, 23 June, 1 July
  and 15 July 2026. Those texts are not loaded, so answers from it for 1 April to 30 September 2026 are
  marked uncertain. RBI lists no such updates for the card directions.
- **Narrower scope.** The November 2025 directions are for commercial banks. RBI issued separate ones
  for small finance banks, NBFCs and others, which are not loaded.
- **Parts with their own dates.** Two paragraphs of the Digital Lending Directions started later than
  8 May 2025 (15 June and 1 November). DocAI keeps one date per document, so it is wrong about those.
- **The 2022 card directions** are only on RBI's site as amended on 7 March 2024, so that is their date
  here. Questions about cards before then find nothing.
- **Failed transactions, 2019:** no replacement found. It is not on RBI's withdrawn list, and RBI's 2026
  ATM directions still refer to it.
- **Unauthorised transactions, 2017** is on the withdrawn list too, but its replacement is not loaded, so
  it is left out of this check.

**Results.** Two questions, asked for the day before, the day of and the day after each change they
cover, plus the gap and today: 18 cases in all. The expected document and wording were written from the
source pages before the first run.

| Check | Passed |
|---|---|
| Cites only the version in force, and is marked uncertain only in the gap | 18 of 18 |
| The passages given to the model contain the answer | 18 of 18 |
| The mock model quoted the sentence that holds the answer | 7 of 18 |

The last row is the mock's word matching: all 11 misses quote the sentence next to the one with the
number of days. The second row was added after the first run, to tell search mistakes from the mock's.
A real model has to be measured again. The worker suggested all 6 real replacements. It also suggested 3
that skip a version, such as the 2022 card directions with the October 2026 text, which is why a person
has to choose.

To repeat it:

```
python demo/fetch.py
docker compose up -d --build
docker compose run --rm eval python -m eval.versions load
docker compose run --rm eval python -m eval.versions
```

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

## Answer results: mock and Nova

100 questions through the real flow, on 23 December 2026. Nova 2 Lite, temperature 0, `us-east-1`.

| | Mock | Nova 2 Lite |
|---|---|---|
| Right answer, one expected page | 4 of 52 | 43 of 52 |
| Right answer from the right version (18 dated, 2 "what changed") | 8 of 20 | 20 of 20 |
| **All answerable questions** | **12 of 72** | **63 of 72** |
| Said "not found" when the documents have no answer | 26 of 28 | 25 of 28 |
| Said "not found" or "out of scope" when they do | 47 of 72 | 6 of 72 |
| Citations of the expected page or version | 28 of 29 | 78 of 88 |
| Quotes found word for word in the passage | 31 of 31 | 92 of 93 |
| Cost of the run | nothing | $0.17 |

**How it is graded.** The facts a right answer must contain were written from the source pages and
committed before Nova saw any question. They are matched as patterns, with no second model as the judge.
All 72 answers to answerable questions were then read by the AI assistant that built this, not yet by a
second person. By that reading Nova has 62 right: one answer about refunds passed for a question about a
cancelled card's balance. Of its 10 citations of other pages, 4 also support the sentence and 6 do not.

**What the numbers do not show.** The mock's good "not found" score is because it nearly always says that.
The 20 version questions are two subjects asked on many dates, so they test versions more than reading.
One question is about 1.4 points of the 72, and each was asked once.

**What Nova got wrong.**
- It answered 3 questions that the documents do not, such as how many credit cards one person may hold.
  The quotes were real, but did not answer the question. The quote check cannot catch that.
- It refused 6 that they do. One was right, but its quote had one added ".0", so the check removed it.
- 2 answers did not contain the expected fact, and one reply was badly formed.

**Changes made during the run.** AWS's limit on calls a minute stopped 69 questions on the first attempt,
and only those were asked again, with the same prompts. The pattern for "one day" also matched the "(1)" of a
numbered paragraph, which had given the mock 7 points too many. It was corrected for both.

### Using Nova

`LLM=nova` chooses it. There are no AWS keys in the project: the AWS library finds temporary ones itself.
Set a budget alert first. A full run costs about $0.20. In Git Bash, after `aws login`:

```bash
eval "$(aws configure export-credentials --format env)"
docker compose run --rm -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY -e AWS_SESSION_TOKEN \
  eval python -m eval.answers nova
aws logout
```

It needs the documents loaded by `eval.retrieval` and `eval.versions load`. Use `mock` in place of `nova`
for the free one. Every answer is in `backend/eval/results`.

## Known limitations

- The interface has no screen for managing users. An admin adds members through the API.
- A conversation is kept only until the page is reloaded, and each question is answered on its own,
  without the ones before it.
- Compare works on the extracted text. Contents pages and tables can show up as odd fragments, and a
  heavily rewritten sentence appears as one removed and one added.
- The interface was checked by hand in Chrome, on desktop and phone sizes. It has no automated tests.
- The calendar that opens from a date box is the browser's own, so its colours are too.
- Missing spaces are only noticed in runs of 24 letters or more. Shorter ones are left as they
  are: on 2 of the manual's 125 pages, single joined words such as "Sessionmethod" remain.
- Changing the chunk size or how text is read does not update documents already processed. Upload them again.
- Nova sometimes gives the same sentence twice with two citations, and once did not fill in the form
  properly. The user then sees "please try again", never a false "not found".
- The app shows an error when AWS's limit on calls a minute is reached. It does not queue questions.
- Still missing from the evaluation: the comparison with a plain RAG baseline, and the whole time a user
  waits, p50 and p95.
- The mock model matches words, not meaning. It needs a sentence with at least two thirds of
  the question's main words, so it often says "not found" when an answer is worded differently,
  and can still quote a sentence that does not answer the question.
- A document is replaced as a whole. An amendment that changes a few paragraphs of a longer document
  cannot be linked to just that part. Upload the publisher's updated full text instead.
- "What changed" in Ask compares each version's best passages for the question. For a full comparison of
  two documents, use Compare. With reranking on, it is also slower, because every version is searched.
- "Today" is the date in UTC, so in India a change shows up at 5:30 in the morning.
- Two versions processed at the same moment by two workers would not be suggested as a pair. There is one
  worker now, and they can still be linked by hand.
- With `RERANK=false` the low-score check is off, since only the reranker's score shows how
  good a match is.
- The search results above were measured without any versions linked, so old and new circulars were
  searched alike.
- Search is for English only.
- Limits restart on the hour, or every 15 minutes for sign-in, so someone can ask up to twice the limit in a short time
  around it.
- OCR reads English only.
- A page with any text of its own is not OCRed, so a scan with a typed header or page number
  keeps only that typed text.
- A sentence that runs over a page break is split between two chunks.
- One worker takes documents in order of upload, so a long scan delays everyone behind it.
- Files are at most 50 MB and 1000 pages. The API checks the size after receiving the file,
  but Caddy, which every browser request goes through, already stops anything over 52 MB.
- One server runs everything, so there is no spare if it fails, and the site is down while it is stopped.
- The database is on the server's disk with no automatic backup.
- The server's Ubuntu applies its own security updates, but new versions of the app are installed by hand.
- One email belongs to one organisation.
- No email is sent. An admin passes on temporary passwords, and there is no self-service
  reset: a sole admin who forgets their password is locked out.
- Sign-up reveals whether an email is already registered.
- Changing a password does not cancel tokens already issued. They last up to 60 minutes.
  Removing a user does take effect at once.
