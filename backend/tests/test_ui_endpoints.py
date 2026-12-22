"""What the web interface needs beyond the earlier steps: page pictures, the comparison of two
versions, and feedback. Each is also checked from another tenant."""

from datetime import date
from uuid import UUID, uuid4

import pdfs
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from test_search import add_document, without_rls  # noqa: F401

from app.comparing import compare
from app.db import SessionLocal, set_tenant
from app.versions import is_earlier_version

OLD = "Staff who resign must serve a notice period of thirty days."
NEW = "Staff who resign must serve a notice period of sixty days."
KEPT = "The canteen opens at noon."


@pytest.fixture
def a(signup):
    return signup()


@pytest.fixture
def b(signup):
    return signup()


@pytest.fixture
def versions(a, client):
    old = add_document(a, [KEPT, OLD], "Notice 2024", effective_date=date(2024, 1, 1))
    new = add_document(a, [NEW, KEPT], "Notice 2025", effective_date=date(2025, 6, 1))
    linked = client.put(f"/documents/{new}/replaces/{old}", headers=a.headers)
    assert linked.status_code == 200
    return old, new


def changes(old: list[str], new: list[str]):
    """Compare texts given as one string per page. Returns (kind, old marked words, new ...)."""
    result = compare(enumerate(old, start=1), enumerate(new, start=1))
    return result.same, [(c.kind, marked(c.old), marked(c.new)) for c in result.changes]


def marked(side):
    return side and [span.text for span in side.spans if span.changed]


# --- Comparing ---


def test_only_the_words_that_differ_are_marked():
    assert changes([OLD], [NEW]) == (0, [("changed", ["thirty"], ["sixty"])])


def test_moved_renumbered_and_rewrapped_sentences_are_the_same():
    old = [f"1. {KEPT} 2. {OLD}"]
    new = ["5. Staff who resign must\nserve a notice period of thirty  days.", f"6. {KEPT}"]
    assert changes(old, new) == (2, [])


def test_added_and_removed_passages():
    extra = "Visitors must sign the register."
    assert changes([KEPT], [f"{KEPT} {extra}"]) == (1, [("added", None, [extra])])
    assert changes([f"{KEPT} {extra}"], [KEPT]) == (1, [("removed", [extra], None)])


def test_a_dropped_repeat_is_still_a_change():
    assert changes([f"{KEPT} {KEPT}"], [KEPT]) == (1, [("removed", [KEPT], None)])


@pytest.mark.parametrize(
    ("before", "after"),
    [("1.5%", "15%"), ("₹5,000", "₹50,000"), ("30March", "31March"), ("35A", "10A")],
)
def test_a_changed_number_is_never_hidden(before, after):
    rule = "The fee that applies to every late payment is {} from now on."
    found = changes([rule.format(before)], [rule.format(after)])
    assert found == (0, [("changed", [before], [after])])


def test_a_number_ending_a_page_is_kept_unless_it_stands_alone():
    page_numbers = [f"1\n{KEPT}", f"{OLD}\n2"]
    assert changes(page_numbers, [KEPT, OLD]) == (2, [])
    _, [(kind, before, after)] = changes(["Pay within 30", "days."], ["Pay within 45", "days."])
    assert (kind, before, after) == ("changed", ["30"], ["45"])


def test_sentence_over_a_page_break_stays_whole_around_a_footnote():
    split = ["Staff who resign must serve a\n1 Inserted by the 2025 amendment.", OLD[30:]]
    same, found = changes([OLD], split)
    assert (same, found) == (1, [("added", None, ["1 Inserted by the 2025 amendment."])])


def test_overlapping_chunks_are_not_counted_twice():
    chunks = [(1, f"{KEPT} {OLD}"), (1, f"{OLD} The office is closed on Sunday.")]
    assert compare(chunks, chunks) == compare(
        chunks[:1] + [(1, "The office is closed on Sunday.")], chunks
    )
    assert compare(chunks, chunks).same == 3


def test_compare_endpoint_gives_pages_and_follows_the_chain(a, client, versions):
    old, new = versions
    newest = add_document(a, [KEPT], "Notice 2026", effective_date=date(2026, 2, 1))
    client.put(f"/documents/{newest}/replaces/{new}", headers=a.headers)
    body = client.get(f"/documents/{new}/changes-since/{old}", headers=a.headers).json()
    [change] = body["changes"]
    assert (body["same"], change["kind"]) == (1, "changed")
    assert (change["old"]["page"], change["new"]["page"]) == (2, 1)
    # The first and the last version can be compared directly too.
    body = client.get(f"/documents/{newest}/changes-since/{old}", headers=a.headers).json()
    assert [c["kind"] for c in body["changes"]] == ["removed"]


def test_only_linked_versions_in_the_right_order_can_be_compared(a, client, versions):
    old, new = versions
    other = add_document(a, [KEPT], "Canteen")
    for newer, older in ((old, new), (new, other), (new, new)):
        response = client.get(f"/documents/{newer}/changes-since/{older}", headers=a.headers)
        assert response.status_code == 409
        assert "is not an earlier version" in response.json()["detail"]


# --- Page pictures ---


def test_page_is_drawn_and_missing_pages_are_404(a, client, upload, run_worker):
    document = upload(a, pdfs.normal())["id"]
    waiting = client.get(f"/documents/{document}/pages/1", headers=a.headers)
    assert waiting.status_code == 404
    run_worker()
    first, second = (
        client.get(f"/documents/{document}/pages/{n}", headers=a.headers) for n in (1, 2)
    )
    assert first.headers["content-type"] == "image/png"
    assert first.headers["cache-control"] == "no-store"
    assert first.content.startswith(b"\x89PNG") and first.content != second.content
    for number in (0, 3, -1):
        missing = client.get(f"/documents/{document}/pages/{number}", headers=a.headers)
        assert missing.status_code == 404


# --- Feedback ---


def test_feedback_is_saved_with_the_words(a, b, client):
    body = {"question": "What notice?", "answer": OLD, "helpful": False}
    assert client.post("/ask/feedback", json=body, headers=a.headers).status_code == 204
    rows = text("SELECT user_id, question, answer, helpful FROM feedback")
    for who, expected in ((a, [(UUID(a.id), "What notice?", OLD, False)]), (b, [])):
        with SessionLocal() as session:
            set_tenant(session, UUID(who.tenant_id))
            assert [tuple(row) for row in session.execute(rows)] == expected


def test_me_names_the_organisation(a, client):
    assert client.get("/auth/me", headers=a.headers).json()["organisation"]


# --- Tenant isolation ---


def test_pages_and_comparisons_are_404_for_another_tenant(
    a, b, client, versions, upload, run_worker
):
    old, new = versions
    document = upload(a, pdfs.normal())["id"]
    run_worker()
    theirs = add_document(b, [OLD], effective_date=date(2023, 1, 1))
    for path in (
        f"/documents/{document}/pages/1",
        f"/documents/{uuid4()}/pages/1",
        f"/documents/{new}/changes-since/{old}",
        f"/documents/{theirs}/changes-since/{old}",
        f"/documents/{new}/changes-since/{theirs}",
    ):
        response = client.get(path, headers=b.headers)
        assert response.status_code == 404
        assert response.json() == {"detail": "Document not found"}
        assert client.get(path).status_code == 401


def test_feedback_cannot_be_written_for_another_tenant(a, b):
    insert = text(
        "INSERT INTO feedback (id, tenant_id, question, answer, helpful) "
        "VALUES (:id, :tenant, 'q', 'a', true)"
    )
    with SessionLocal() as session:
        set_tenant(session, UUID(a.tenant_id))
        with pytest.raises(DBAPIError, match="row-level security"), session.begin_nested():
            session.execute(insert, {"id": uuid4(), "tenant": b.tenant_id})


def test_version_check_filters_by_tenant_without_rls(a, b, versions, without_rls):  # noqa: F811
    old, new = versions
    assert is_earlier_version(without_rls, UUID(a.tenant_id), old, new)
    assert not is_earlier_version(without_rls, UUID(b.tenant_id), old, new)


def test_the_closest_sentence_is_found_among_many_that_share_as_many_words():
    """Only the first ten used to be looked at, in an order that changed with every restart."""
    shared = "The card issuer shall refund the fee"
    longer = [f"{shared} within {n} days of claim{n} number{n}." for n in range(20)]
    result = compare([(1, f"{shared} today.")], [(1, " ".join([*longer, f"{shared} promptly."]))])
    changed = [change for change in result.changes if change.kind == "changed"]
    assert len(changed) == 1
    assert " ".join(span.text for span in changed[0].new.spans) == f"{shared} promptly."
