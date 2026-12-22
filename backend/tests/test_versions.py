"""Which version answers a question, who decides that one replaces another, and proof that
none of it crosses tenants. The rule in these tests changes on 1 June 2025."""

from datetime import date, timedelta
from uuid import UUID, uuid4

import pdfs
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from test_search import add_document, search_as, without_rls  # noqa: F401

from app.answering import NO_DATE, NOT_FOUND
from app.db import SessionLocal, set_tenant
from app.llm import MockModel, Reading
from app.search import search
from app.versions import lineage, suggest_replacements, today

OLD = "Staff who resign must serve a notice period of thirty days."
NEW = "Staff who resign must serve a notice period of sixty days."
QUESTION = "What notice period must staff who resign serve?"
CHANGED = "What changed in the notice period staff who resign must serve?"


@pytest.fixture
def a(signup):
    return signup()


@pytest.fixture
def b(signup):
    return signup()


@pytest.fixture
def ask(client):
    def post(who, question=QUESTION, as_of=None):
        body = {"question": question} | ({"as_of": str(as_of)} if as_of else {})
        response = client.post("/ask", json=body, headers=who.headers)
        assert response.status_code == 200, response.text
        return response.json()

    return post


@pytest.fixture
def link(client):
    def call(who, newer, older, status=200, method="PUT"):
        path = f"/documents/{newer}/replaces/{older}"
        response = client.request(method, path, headers=who.headers)
        assert response.status_code == status, response.text
        return response.json()

    return call


@pytest.fixture
def get(client):
    def fetch(who, document_id):
        return client.get(f"/documents/{document_id}", headers=who.headers).json()

    return fetch


@pytest.fixture
def edit(client):
    def patch(who, document_id, status=200, **fields):
        path = f"/documents/{document_id}"
        response = client.patch(path, json=fields, headers=who.headers)
        assert response.status_code == status, response.text
        return response.json()

    return patch


@pytest.fixture
def versions(a, link):
    """The old rule from 2024, replaced by the new one on 1 June 2025."""
    old = add_document(a, [OLD], "Notice 2024", effective_date=date(2024, 1, 1))
    new = add_document(a, [NEW], "Notice 2025", effective_date=date(2025, 6, 1))
    link(a, new, old)
    return old, new


def quotes(answer):
    return [citation["quote"] for citation in answer["citations"]]


# --- Before, on and after the change ---


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(2023, 12, 31), []),
        (date(2024, 1, 1), [OLD]),
        (date(2025, 5, 31), [OLD]),
        (date(2025, 6, 1), [NEW]),
        (date(2025, 6, 2), [NEW]),
    ],
    ids=["before either", "old begins", "day before", "day of", "day after"],
)
def test_answer_comes_from_the_version_in_force_on_that_date(a, ask, versions, day, expected):
    picked = ask(a, as_of=day)
    written = ask(a, f"What notice period must staff who resign serve as of {day}?")
    for answer in (picked, written):
        assert (answer["intent"], answer["as_of"]) == ("as_of", str(day))
        assert quotes(answer) == expected
        assert f"in force on {day.day} {day:%B %Y}" in answer["note"]


def test_only_the_version_in_force_reaches_the_model(a, versions):
    for day, expected in ((date(2025, 5, 31), OLD), (date(2025, 6, 1), NEW)):
        assert [r.text for r in search_as(a, QUESTION, as_of=day)] == [expected]


def test_question_without_a_date_uses_the_current_version(a, ask, versions):
    answer = ask(a)
    assert (answer["intent"], quotes(answer), answer["note"]) == ("current", [NEW], None)
    assert answer["citations"][0]["effective_date"] == "2025-06-01"


def test_replacement_dated_in_the_future_waits_for_its_date(a, ask, link):
    starts = today() + timedelta(days=30)
    old = add_document(a, [OLD], effective_date=date(2024, 1, 1))
    link(a, add_document(a, [NEW], effective_date=starts), old)
    assert quotes(ask(a)) == [OLD]
    assert quotes(ask(a, as_of=starts - timedelta(days=1))) == [OLD]
    assert quotes(ask(a, as_of=starts)) == [NEW]


def test_date_in_the_question_wins_over_the_picker(a, ask, versions):
    answer = ask(a, f"{QUESTION[:-1]} as of 31 May 2025?", as_of=date(2025, 6, 1))
    assert (answer["as_of"], quotes(answer)) == ("2025-05-31", [OLD])


def test_undated_document_is_used_but_the_answer_says_so(a, ask):
    add_document(a, [OLD], "Handbook")
    now, then = ask(a), ask(a, as_of=date(2020, 1, 1))
    assert (now["note"], now["uncertain"]) == (None, False)
    assert then["uncertain"]
    assert "'Handbook' has no effective date" in then["note"]


# --- A version that was never uploaded ---


@pytest.mark.parametrize(
    ("day", "uncertain"),
    [
        (date(2025, 1, 31), False),
        (date(2025, 2, 1), True),
        (date(2025, 5, 31), True),
        (date(2025, 6, 1), False),
    ],
    ids=["before the gap", "gap begins", "gap ends", "next version"],
)
def test_answers_in_a_known_gap_are_marked_uncertain(a, ask, edit, versions, day, uncertain):
    edit(a, versions[0], uncertain_from="2025-02-01")
    answer = ask(a, as_of=day)
    assert (answer["status"], answer["uncertain"]) == ("answered", uncertain)
    warning = "'Notice 2024' was amended on 1 February 2025 and that version is not uploaded"
    assert (warning in answer["note"]) == uncertain


def test_gap_also_marks_current_changed_and_not_found_answers(a, ask, edit, versions):
    old, new = versions
    assert not ask(a, CHANGED)["uncertain"]
    edit(a, old, uncertain_from="2025-02-01")
    assert not ask(a)["uncertain"]  # today's version has no gap
    assert ask(a, CHANGED)["uncertain"]
    # The missing version may hold the answer, so "not found" is uncertain too.
    missing = ask(a, "What notice pay do contractors get in March 2025?")
    assert (missing["status"], missing["uncertain"]) == ("not_found", True)
    edit(a, new, uncertain_from="2025-07-01")
    assert ask(a)["uncertain"]


def test_gap_in_an_unquoted_version_still_marks_what_changed(a, ask, edit, link, versions):
    same = add_document(a, [NEW], "Notice 2026", effective_date=date(2026, 2, 1))
    edit(a, same, uncertain_from="2026-03-01")
    link(a, same, versions[1])
    answer = ask(a, CHANGED)
    assert (quotes(answer), answer["uncertain"]) == ([OLD, NEW], True)


def test_gap_must_start_after_the_effective_date(a, edit, versions):
    edit(a, versions[1], 409, uncertain_from="2025-06-01")
    edit(a, versions[1], uncertain_from="2025-06-02")
    edit(a, versions[1], 409, effective_date="2025-06-02")
    assert edit(a, versions[1], uncertain_from=None)["uncertain_from"] is None


def test_as_of_question_without_a_readable_date_asks_for_one(a, ask, versions, monkeypatch):
    monkeypatch.setattr(MockModel, "classify", lambda *_: Reading("as_of"))
    assert ask(a)["answer"] == NO_DATE


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("What applied as of 2025-05-31?", date(2025, 5, 31)),
        ("What applied on 31 May 2025?", date(2025, 5, 31)),
        ("What applied on May 31, 2025?", date(2025, 5, 31)),
        ("What applied before June 1, 2025?", date(2025, 5, 31)),
        ("What applied in February 2024?", date(2024, 2, 29)),
        ("What applied in December 2024?", date(2024, 12, 31)),
        ("What applied in 2024?", date(2024, 12, 31)),
        ("What applied before 2024?", date(2023, 12, 31)),
        ("What applied on 31 June 2025?", None),
        ("What do the 2022 Directions say?", None),
    ],
)
def test_mock_model_reads_dates(question, expected):
    assert MockModel().classify(question).as_of == expected


# --- What changed ---


def test_what_changed_quotes_every_version_oldest_first(a, ask, link, versions):
    newest_rule = "Staff who resign must serve a notice period of ninety days."
    newest = add_document(a, [newest_rule], "Notice 2026", effective_date=date(2026, 2, 1))
    link(a, newest, versions[1])
    answer = ask(a, CHANGED)
    assert (answer["intent"], quotes(answer)) == ("what_changed", [OLD, NEW, newest_rule])
    assert answer["answer"] == (
        f"From 1 January 2024: {OLD} [1] From 1 June 2025: {NEW} [2] "
        f"From 1 February 2026: {newest_rule} [3]"
    )
    # With a date, it stops at the version in force then.
    assert quotes(ask(a, CHANGED, as_of=date(2025, 12, 31))) == [OLD, NEW]


def test_what_changed_skips_a_version_that_repeats_the_last(a, ask, link, versions):
    link(a, add_document(a, [NEW], effective_date=date(2026, 2, 1)), versions[1])
    assert quotes(ask(a, CHANGED)) == [OLD, NEW]


def test_what_changed_with_a_single_version_says_so(a, ask):
    add_document(a, [OLD], "Handbook")
    answer = ask(a, CHANGED)
    assert (answer["status"], answer["answer"]) == ("not_found", NOT_FOUND)
    assert "'Handbook' has no earlier version" in answer["note"]


# --- A likely replacement is a question to the user, never a change ---


def test_likely_new_version_waits_for_the_user(a, ask, get, link, upload, run_worker):
    other = "The canteen serves a hot lunch from noon until two on every working day."
    old = upload(a, pdfs.normal([OLD]), title="Old", effective_date="2024-01-01")["id"]
    upload(a, pdfs.normal([other]), title="Canteen")
    run_worker()
    new = upload(a, pdfs.normal([NEW]), title="New", effective_date="2025-06-01")["id"]
    run_worker()

    [guess] = get(a, new)["may_replace"]
    assert (guess["document_id"], guess["title"]) == (old, "Old")
    assert guess["shared"] == 1
    # Nothing has changed yet: the old document is still in force next to the new one.
    assert get(a, old)["replaced_by"] is None
    assert {r.text for r in search_as(a, QUESTION)} >= {OLD, NEW}

    assert link(a, new, old)["may_replace"] == []
    assert get(a, old)["replaced_by"] == new
    assert OLD not in {r.text for r in search_as(a, QUESTION)}
    assert quotes(ask(a)) == [NEW]


def test_saying_no_drops_the_suggestion_and_changes_nothing(a, get, link, upload, run_worker):
    old, new = (upload(a, pdfs.normal([body]))["id"] for body in (OLD, NEW))
    run_worker()
    assert [g["document_id"] for g in get(a, new)["may_replace"]] == [old]
    assert link(a, new, old, method="DELETE")["may_replace"] == []
    assert get(a, old)["replaced_by"] is None
    assert len(search_as(a, QUESTION)) == 2


def test_dates_decide_which_is_newer_not_upload_order(a, get, upload, run_worker):
    new = upload(a, pdfs.normal([NEW]), effective_date="2025-06-01")["id"]
    old = upload(a, pdfs.normal([OLD]), effective_date="2024-01-01")["id"]
    run_worker()
    assert [g["document_id"] for g in get(a, new)["may_replace"]] == [old]
    assert get(a, old)["may_replace"] == []


def test_replaced_or_same_day_documents_are_not_suggested(a, get, versions, upload, run_worker):
    later = upload(a, pdfs.normal([NEW]), effective_date="2026-02-01")["id"]
    same_day = upload(a, pdfs.normal([NEW]), effective_date="2025-06-01")["id"]
    run_worker()
    # The 2024 version is left out, because it already has a replacement.
    assert {g["document_id"] for g in get(a, later)["may_replace"]} == {same_day, str(versions[1])}
    assert get(a, same_day)["may_replace"] == []


def test_a_link_can_be_undone(a, ask, link, versions):
    old, new = versions
    link(a, new, old, method="DELETE")
    assert {r.text for r in search_as(a, QUESTION)} == {OLD, NEW}


def test_deleting_the_new_version_puts_the_old_one_back_in_force(a, client, ask, get, versions):
    old, new = versions
    assert client.delete(f"/documents/{new}", headers=a.headers).status_code == 204
    assert get(a, old)["replaced_by"] is None
    assert quotes(ask(a)) == [OLD]


def test_members_can_confirm(a, add_member, link):
    old = add_document(a, [OLD])
    new = add_document(a, [NEW], effective_date=date(2025, 6, 1))
    link(add_member(a), new, old)


# --- Links that would make no sense are refused ---


def test_impossible_replacements_are_refused(a, link, upload):
    dated = add_document(a, [OLD], effective_date=date(2024, 1, 1))
    undated = add_document(a, [NEW])
    same_day = add_document(a, [NEW], effective_date=date(2024, 1, 1))
    later = add_document(a, [NEW], effective_date=date(2025, 6, 1))
    latest = add_document(a, [NEW], effective_date=date(2026, 6, 1))
    waiting = upload(a, effective_date="2025-06-01")["id"]
    assert "cannot replace itself" in link(a, dated, dated, 409)["detail"]
    assert "Set the effective date" in link(a, undated, dated, 409)["detail"]
    assert "must take effect after" in link(a, same_day, dated, 409)["detail"]
    assert "must take effect after" in link(a, dated, later, 409)["detail"]
    assert "not been processed" in link(a, waiting, dated, 409)["detail"]
    link(a, later, dated)
    link(a, later, dated)  # saying yes twice is harmless
    assert "already been replaced" in link(a, latest, dated, 409)["detail"]


def test_dates_cannot_be_changed_into_an_impossible_order(a, edit, versions):
    old, new = versions
    for document, day in ((new, None), (new, "2024-01-01"), (old, "2025-06-01")):
        edit(a, document, 409, effective_date=day)
    assert edit(a, new, effective_date="2025-07-01")["effective_date"] == "2025-07-01"
    assert [r.text for r in search_as(a, QUESTION, as_of=date(2025, 6, 30))] == [OLD]


def test_edit_changes_only_the_fields_sent(a, edit, versions):
    renamed = edit(a, versions[0], title="Renamed")
    assert (renamed["title"], renamed["effective_date"]) == ("Renamed", "2024-01-01")
    assert edit(a, versions[0], effective_date=None)["title"] == "Renamed"
    edit(a, versions[0], 422, title=None)


# --- Tenant isolation ---


def test_cannot_link_or_unlink_across_tenants(a, b, get, link, versions):
    old, new = versions
    theirs = add_document(b, [NEW], effective_date=date(2026, 1, 1))
    for method in ("PUT", "DELETE"):
        for newer, older in ((theirs, new), (new, theirs), (theirs, uuid4())):
            refused = link(a, newer, older, 404, method)
            assert refused == {"detail": "Document not found"}
        link(b, new, old, 404, method)
    assert get(a, old)["replaced_by"] == str(new)
    assert get(b, theirs)["replaced_by"] is None


def test_identical_documents_in_two_tenants_are_never_suggested(a, b, get, upload, run_worker):
    ids = [(who, upload(who, pdfs.normal([OLD]))["id"]) for who in (a, b)]
    run_worker()
    assert [get(who, document_id)["may_replace"] for who, document_id in ids] == [[], []]


def test_version_answers_never_use_another_tenants_documents(a, b, ask, link):
    old = add_document(b, [OLD], effective_date=date(2024, 1, 1))
    link(b, add_document(b, [NEW], effective_date=date(2025, 6, 1)), old)
    add_document(a, ["The canteen opens at noon."])
    assert quotes(ask(b, as_of=date(2024, 6, 1))) == [OLD]
    assert quotes(ask(b, CHANGED)) == [OLD, NEW]
    assert ask(a, as_of=date(2024, 6, 1))["citations"] == []
    assert ask(a, CHANGED)["citations"] == []


def test_postgres_blocks_a_link_to_another_tenant(a, b):
    own, theirs = add_document(a, [OLD]), add_document(b, [NEW])
    values = {"tenant": a.tenant_id, "own": own, "theirs": theirs}
    with SessionLocal() as session:
        set_tenant(session, UUID(a.tenant_id))
        for statement in (
            "UPDATE documents SET replaced_by = :theirs WHERE id = :own",
            "INSERT INTO likely_replacements VALUES (:tenant, :own, :theirs, 1)",
        ):
            with pytest.raises(IntegrityError, match="foreign key"), session.begin_nested():
                session.execute(text(statement), values)
        insert = "INSERT INTO likely_replacements VALUES (:tenant, :theirs, :theirs, 1)"
        with pytest.raises(DBAPIError, match="row-level security"), session.begin_nested():
            session.execute(text(insert), {**values, "tenant": b.tenant_id})


def test_suggestions_are_hidden_from_other_tenants(a, b, upload, run_worker):
    for body in (OLD, NEW):
        upload(b, pdfs.normal([body]))
    run_worker()
    count = text("SELECT count(*) FROM likely_replacements")
    for who, expected in ((b, 1), (a, 0)):
        with SessionLocal() as session:
            set_tenant(session, UUID(who.tenant_id))
            assert session.scalar(count) == expected


def test_version_queries_filter_by_tenant_without_rls(a, b, link, without_rls):  # noqa: F811
    """As the owner, whom RLS does not stop, so only the filters in the SQL are left."""
    tenant = UUID(a.tenant_id)
    own = add_document(a, [OLD], effective_date=date(2024, 1, 1))
    old = add_document(b, [OLD], effective_date=date(2024, 1, 1))
    new = add_document(b, [NEW], effective_date=date(2025, 6, 1))
    link(b, new, old)
    found = search(without_rls, tenant, QUESTION, as_of=date(2025, 7, 1))
    assert [result.document_id for result in found] == [own]
    assert search(without_rls, tenant, QUESTION, document_id=new) == []
    assert lineage(without_rls, tenant, new, 5) == []
    for document_id in (own, new):
        suggest_replacements(without_rls, tenant, document_id)
    made = text("SELECT count(*) FROM likely_replacements WHERE document_id IN (:own, :old, :new)")
    assert without_rls.scalar(made, {"own": own, "old": old, "new": new}) == 0
