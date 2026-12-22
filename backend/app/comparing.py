"""What changed between two versions of a document, sentence by sentence.

No model is involved. Every difference shown is really in the two texts, and it costs nothing.
Sentences found in both versions are set aside, wherever they moved to. Of the rest, those that
share most of their words are paired as "changed", and what is left was added or removed.
"""

import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Literal

# A pair must share at least half of all the different words in the two sentences.
SIMILAR = 0.5
# Words in more sentences than this say little about which two belong together. Skipping them
# keeps long documents fast, because each sentence is only compared with a few others.
COMMON = 40

# The number in front of a paragraph: 12. or (iv) or b)
LABEL = re.compile(r"\(?(\d+(\.\d+)*|[a-z]|[ivxl]+)[.)]+", re.I)
# A full stop here does not end a sentence.
ABBREVIATIONS = frozenset(
    "no. nos. rs. mr. mrs. ms. dr. e.g. i.e. viz. w.e.f. para. sec. vs.".split()
)
# A line of a table of contents: dots, then perhaps a page number.
CONTENTS_LINE = re.compile(r"\.{5,}|(\s\.{2,}|…)[\s.…\d]*$")
# Notes at the foot of a page: a line that starts with a small number and no full stop.
FOOTNOTE = re.compile(r"\d{1,2} [A-Z]")
FOOTNOTE_LINES = 8
# The number of a footnote stuck to the front of a word: 2This, or 1[Each. But not 31March.
MONTH = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"
FOOTNOTE_MARK = re.compile(rf"^\d{{1,2}}(\[|(?=[A-Z][a-z])(?!{MONTH}))")
PUNCTUATION = ".,;:?!()[]\"'“”‘’•–—\ufffd\uf0b7"


@dataclass(frozen=True)
class Span:
    text: str
    changed: bool


@dataclass(frozen=True)
class Side:
    page: int
    spans: tuple[Span, ...]


@dataclass(frozen=True)
class Change:
    kind: Literal["changed", "added", "removed"]
    old: Side | None
    new: Side | None


@dataclass(frozen=True)
class Comparison:
    same: int  # sentences of the new version that are also in the old one
    changes: tuple[Change, ...]


class Sentence:
    def __init__(self, page: int, words: list[str]) -> None:
        self.page = page
        self.words = words
        self.keys = [key(word) for word in words]
        # Renumbering a paragraph is not a change to what it says.
        start = 1 if len(words) > 1 and LABEL.fullmatch(words[0]) else 0
        self.key = tuple(k for k in self.keys[start:] if k)
        self.distinct = set(self.key)


def key(word: str) -> str:
    """The word without case or the punctuation around it. What is inside stays: 1.5 is not 15."""
    return FOOTNOTE_MARK.sub("", word).casefold().strip(PUNCTUATION)


def compare(
    old_chunks: Iterable[tuple[int, str]], new_chunks: Iterable[tuple[int, str]]
) -> Comparison:
    """Each chunk is (page, text), in reading order."""
    old, new = sentences(old_chunks), sentences(new_chunks)
    old_of, new_of = match_identical(old, new)
    same = len(new_of)
    pairs = match_similar(
        [i for i in range(len(old)) if i not in old_of],
        [j for j in range(len(new)) if j not in new_of],
        old,
        new,
    )
    # In the order of the new version. A removed passage goes where its neighbours are now.
    placed, places, place = [], {}, -1
    for i, sentence in enumerate(old):
        if i in old_of:
            place = old_of[i]
        elif i in pairs:
            place = pairs[i]
            placed.append(((place, 0, i), Change("changed", *mark_words(sentence, new[place]))))
        else:
            places[i] = place
    for run in runs(list(places), old):
        place = places[run[0]]
        placed.append(((place, 1, run[0]), Change("removed", whole(run, old), None)))
    paired = set(pairs.values())
    for run in runs([j for j in range(len(new)) if j not in new_of and j not in paired], new):
        placed.append(((run[0], 0, 0), Change("added", None, whole(run, new))))
    placed.sort(key=lambda item: item[0])
    return Comparison(same, tuple(change for _, change in placed))


def sentences(chunks: Iterable[tuple[int, str]]) -> list[Sentence]:
    """Rebuild the text from its overlapping chunks, then cut it into sentences. A sentence that
    runs over a page break stays whole, and belongs to the page it starts on."""
    pages: dict[int, list[list[str]]] = {}
    for page, text in chunks:
        lines = [line.strip() for line in text.splitlines()]
        pages.setdefault(page, []).append([line for line in lines if line])

    found: list[Sentence] = []
    running: list[tuple[int, str]] = []
    for page, parts in pages.items():
        # A number alone on the first or last line is the page number.
        if parts[0][0].isdigit():
            parts[0] = parts[0][1:]
        if parts[-1] and parts[-1][-1].isdigit():
            parts[-1] = parts[-1][:-1]
        words: list[str] = []
        for lines in parts:
            part = split_words([line for line in lines if not CONTENTS_LINE.search(line)])
            longest = min(len(words), len(part))
            overlap = next((n for n in range(longest, 0, -1) if words[-n:] == part[:n]), 0)
            words += part[overlap:]
        # Notes at the foot are kept apart, so they do not land inside a sentence that runs on.
        last = [line for line in parts[-1] if not CONTENTS_LINE.search(line)][-FOOTNOTE_LINES:]
        foot = next((n for n, line in enumerate(last) if FOOTNOTE.match(line)), len(last))
        end = len(words) - len(split_words(last[foot:]))
        body, note = words[:end], words[end:]
        done, running = cut(running + [(page, word) for word in body], unfinished=True)
        found += done + cut([(page, word) for word in note])[0]
    found += cut(running)[0]
    return [sentence for sentence in found if sentence.key]


def split_words(lines: list[str]) -> list[str]:
    """PDFs often leave a space after the hyphen in words such as card- issuer."""
    return re.sub(r"(\w-) (?=\w)", r"\1", " ".join(" ".join(lines).split())).split()


def cut(words: list[tuple[int, str]], unfinished=False) -> tuple[list[Sentence], list]:
    """Sentences, and the words after the last one if it may go on over the page."""
    found, current = [], []

    def finish() -> None:
        found.append(Sentence(current[0][0], [word for _, word in current]))
        current.clear()

    for n, (page, word) in enumerate(words):
        following = words[n + 1][1] if n + 1 < len(words) else None
        starts = following is not None and not following[0].islower()
        # A heading such as "Form Factor A. Issue of cards" is cut before its letter.
        if len(current) > 1 and re.fullmatch(r"[A-Z]\.", word) and starts:
            finish()
        current.append((page, word))
        if len(current) == 1 and LABEL.fullmatch(word):
            continue
        bare = word.rstrip("\"')”’]")
        if bare.endswith((";", ":", "?", "!")) or (
            bare.endswith(".")
            and bare.lower() not in ABBREVIATIONS
            and (starts or following is None)
        ):
            finish()
    if current and not unfinished:
        finish()
    return found, current


def match_identical(old: list[Sentence], new: list[Sentence]) -> tuple[dict, dict]:
    """Pair sentences that say the same, each used once, so a dropped repeat still shows."""
    waiting = defaultdict(list)
    for j in reversed(range(len(new))):
        waiting[new[j].key].append(j)
    old_of = {}
    for i, sentence in enumerate(old):
        if waiting[sentence.key]:
            old_of[i] = waiting[sentence.key].pop()
    return old_of, {j: i for i, j in old_of.items()}


def match_similar(
    old_left: list[int], new_left: list[int], old: list[Sentence], new: list[Sentence]
) -> dict[int, int]:
    """Pair the most similar sentences first, each used once."""
    containing = defaultdict(list)
    for j in new_left:
        for word in new[j].distinct:
            containing[word].append(j)
    scored = []
    for i in old_left:
        words = old[i].distinct
        shared = Counter(
            j
            for word in words
            if len(containing.get(word, ())) <= COMMON
            for j in containing.get(word, ())
        )
        for j, _ in shared.most_common(10):
            score = len(words & new[j].distinct) / len(words | new[j].distinct)
            if score >= SIMILAR:
                scored.append((-score, abs(i - j), i, j))
    pairs, used = {}, set()
    for _, _, i, j in sorted(scored):
        if i not in pairs and j not in used:
            pairs[i] = j
            used.add(j)
    return pairs


def mark_words(old: Sentence, new: Sentence) -> tuple[Side, Side]:
    """The same two sentences, with the words that differ marked on each side."""
    before, after = [], []
    matcher = SequenceMatcher(None, old.keys, new.keys, autojunk=False)
    for kind, i1, i2, j1, j2 in matcher.get_opcodes():
        for spans, words in ((before, old.words[i1:i2]), (after, new.words[j1:j2])):
            if words:
                spans.append(Span(" ".join(words), kind != "equal"))
    return Side(old.page, tuple(before)), Side(new.page, tuple(after))


def runs(places: list[int], text: list[Sentence]) -> list[list[int]]:
    """Group sentences that follow each other on one page, so they read as one passage."""
    grouped: list[list[int]] = []
    for n in places:
        if grouped and grouped[-1][-1] == n - 1 and text[n - 1].page == text[n].page:
            grouped[-1].append(n)
        else:
            grouped.append([n])
    return grouped


def whole(run: list[int], text: list[Sentence]) -> Side:
    words = " ".join(word for n in run for word in text[n].words)
    return Side(text[run[0]].page, (Span(words, True),))
