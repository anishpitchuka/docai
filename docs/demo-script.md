# Demo video script (2 minutes)

Record this on the live site, which uses Amazon Nova. The local app uses the mock model, so its answers
will not match.

## 1. Before recording

### Load the documents, the day before if you can

This is the slow part. One worker reads the files one at a time, and two of them have 169 and 153 pages.
Loading a similar set took about 3 minutes on the laptop. The server has only 2 CPUs, so allow longer.

1. Start the server and sign in. It stops itself at 1:00 every night in India.
2. If `demo/pdfs` is empty, run `python demo/fetch.py`.
3. On **Documents**, click **Upload a PDF**. Fill in **PDF file**, **Title (optional)** and
   **In force from (optional)**, then click **Upload**. Do this for each row, in this order:

| # | File in `demo/pdfs` | Title | In force from |
|---|---|---|---|
| 1 | `failed-transactions-2019.pdf` | Failed transactions circular, 2019 | 15 Oct 2019 |
| 2 | `digital-lending-2022.pdf` | Digital lending guidelines, 2022 | 2 Sep 2022 |
| 3 | `card-directions-2022.pdf` | Card directions, 2022 | 7 Mar 2024 |
| 4 | `digital-lending-2025.pdf` | Digital lending directions, 2025 | 8 May 2025 |
| 5 | `versions/cards-2025-11.pdf` | Card directions, November 2025 | 28 Nov 2025 |
| 6 | `versions/cards-2026-10.pdf` | Card directions, October 2026 | 1 Oct 2026 |
| 7 | `versions/credit-facilities-2025-11.pdf` | Credit facilities directions, November 2025 | 28 Nov 2025 |
| 8 | `versions/credit-facilities-2026-10.pdf` | Credit facilities directions, October 2026 | 1 Oct 2026 |

Row 3 really is 7 March 2024: RBI's site only has the 2022 text as amended on that day.
The limit is 20 uploads an hour, so there is room for a few mistakes.

### Link the versions

Wait until no document says **Processing**. A green box on **Documents** then asks about possible new
versions. Click **Yes, it replaces it** for these five pairs only:

| Older | Replaced by |
|---|---|
| Digital lending guidelines, 2022 | Digital lending directions, 2025 |
| Digital lending directions, 2025 | Credit facilities directions, November 2025 |
| Credit facilities directions, November 2025 | Credit facilities directions, October 2026 |
| Card directions, 2022 | Card directions, November 2025 |
| Card directions, November 2025 | Card directions, October 2026 |

- If it asks about any other pair, click **No, keep both**.
- If a pair is not suggested, open the newer document. Under **Replaces another document?**, choose the
  older one and click **Link as replaced**.
- Open **Credit facilities directions, November 2025**. Under **Title and dates**, set
  **Amended on, if that version is missing** to 1 Apr 2026 and click **Save**. RBI changed that text in
  2026 and those versions are not loaded. The timeline shows the gap with stripes.

**Check:** the timeline should look like `docs/screenshots/documents.png`. The credit facilities group has
four rows and the card group has three. Only the October 2026 documents and the 2019 circular are
**In force**.

### Rehearse the answers

Keep these two questions in a note, so you can paste them:

```
What is the minimum cooling off period for a digital loan, in days?
What is the current repo rate?
```

| Question | As of | Expected answer | Expected source |
|---|---|---|---|
| Cooling off | Today | Not less than **one day** | Credit facilities directions, October 2026, **page 22**. Version 4 of 4 |
| Cooling off | 7 May 2025 | **Three days** for loans of seven days or more, one day for shorter loans | Digital lending guidelines, 2022, **page 7**. Version 1 of 4 |
| Repo rate | Today | **Not found** | None |

These match Nova's saved answers in `backend/eval/results/nova.json`. The wording may differ a little. If the
number, document or page differs, stop and check the dates and links.

The repo rate question was tested without the credit facilities documents. They do not give the rate, but
rehearse it. If it goes wrong, use "How many days of maternity leave do bank employees get?", which Nova
also answered with "not found".

### Just before you press record

- Sign in first, so your email and password are not in the video. A sign-in lasts 60 minutes.
- Reload the page to clear the rehearsal questions from **Ask**. Start on **Documents**.
- Use a wide window. The timeline is hidden on a phone-sized one.
- Do not rest the mouse on the organisation name at the top right. It shows your email.
- Each user can ask 30 questions an hour, and rehearsals count.
- An answer can take several seconds. Keep recording and cut the waits afterwards. If you cut them, put
  "Waiting time cut" on the screen.

## 2. The script

| Time | Click or type | Say |
|---|---|---|
| 0:00 | Show **Documents**. | This is DocAI. It answers questions from PDFs, and it knows when one document replaces another. These are public circulars from the Reserve Bank of India. |
| 0:12 | Move the mouse down the four bars of the credit facilities group. | Green is in force today. Grey has been replaced. These four replaced one another, each on its own date. |
| 0:21 | Click **Ask** in the top menu. Paste the cooling off question. Click the **Ask** button. | How long must a borrower get to leave a digital loan without a penalty? That is the cooling-off period. |
| 0:30 | Point at the answer, then at the quote under **Source**. | Today, it is at least one day. Under the answer are the exact quote, the document, the page and the version. |
| 0:40 | Click **page 22** under **Source**. Point at paragraph 11. Click **Close**. | The page number opens the original PDF page, so I can check the quote myself. |
| 0:48 | Set **As of** to 7 May 2025. Paste the same question. Click the **Ask** button. | Now the same question, as of the seventh of May, 2025. That is one day before the rule changed. |
| 0:57 | Point at "three days", then at **page 7** and "Version 1 of 4". | The old rule was three days, for loans of seven days or more. This comes from the 2022 guidelines. Search only used documents in force on that date. |
| 1:10 | Click **Use today**. Paste the repo rate question. Click the **Ask** button. | Now, something these documents do not contain: the current repo rate. |
| 1:16 | Point at **Not found**. | It says "not found". In my tests, it did that for 25 of 28 questions with no answer. |
| 1:25 | Click **Compare**. Under **Older version**, choose "Card directions, November 2025". Leave **Newer version** on "Card directions, October 2026". | Compare shows what changed between two versions. Here, 382 sentences are the same. |
| 1:32 | Type `committee` in **Find in changes**. Point at the green words in the first result. | This credit card policy needed the board's approval. Now a committee can approve it, if the board allows it. Compare uses no AI model. |
| 1:43 | Click **Documents**. | Each organisation sees only its own documents, and both the API and the database enforce that. |
| 1:50 | Stay on **Documents**. | Everything runs on one AWS server, with no AWS keys stored on it. Thanks for watching. |
| 2:00 | Stop. | |

**Two things to get right**

- Click **Use today** before the repo rate question. The date you picked stays set until you do.
- **Compare** should say 21 changed, 8 added and 0 removed. If it does not, a wrong version is chosen.

## 3. Likely interview questions

**How do you stop the model from making up a source?**
The model must give an exact quote for each sentence. My code checks that the quote is really in the passage.
If it is not, the sentence is removed. The document and page come from the database, not from the model.
This proves the quote is real, not that the answer is right. In my test, Nova got 63 of 72 answerable
questions right. It also answered 3 of the 28 that had no answer in the documents.

**How does it know which version to use for a date?**
Each document has a start date and can point to the one that replaced it. It is in force from its own start
date until the day its replacement starts. The search removes documents that were not in force before it
ranks anything, so an outdated version cannot be used for a dated question. The app suggests likely
replacements by comparing the texts, but only a person can confirm one.

**How do you keep one organisation's documents away from another's?**
There are two layers. The API takes the organisation from the signed login token, never from the request,
and filters every query by it. PostgreSQL also has row-level security, so it hides other organisations' rows
even if a query forgets the filter. The API's database user cannot turn that off. Tests cover this.
