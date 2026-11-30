#!/usr/bin/env python3
"""
wrap_brefs.py -- find unwrapped Bible references in a .tex file and wrap them
in \\bref{...}, merging a run of references into a single \\bref.

Conservative by design: a string is only wrapped when it is anchored by a
known book token.  Content already inside \\bref{...}, \\bref*{...},
\\qref{...}, \\textit{...} or \\label{...}, inside a TeX line comment, or
inside the braced argument of another command, is never touched by default
(open comments up with --wrap-in-comments, other commands with
--wrap-in-commands; \\footnote is typeset body copy and is always wrappable),
and a bare chapter:verse with no preceding book is never wrapped on its own by
default.  A book preceded by a numeral ('4 Ezra') is not treated as the
canonical book.

Optional behaviours, all off by default:
  --with-plausibility-check   reject a book-anchored string (or an orphaned
                              ref) whose bare chapter numbers are implausible
                              for the governing book (e.g. '2 Peter ... 4:13').
                              bibleref-parse performs the real verification, so
                              this gate is opt-in.
  --wrap-orphaned-references  also wrap bookless 'ch:vv' refs, inheriting the
                              last book mentioned in the current or previous
                              paragraph(s) (--orphaned-paragraphs N).  These
                              become \\bref*{<book> <ref>}; if no book is in
                              scope the ref is silently left alone.  A ref
                              directly preceded by an all-caps source acronym
                              (WCF 3:1) or a Qumran mark is never orphan-
                              wrapped.

                              Orphaned candidates go through the CONFIRMATION
                              FLOW described below; --auto-accept restores the
                              old blind wrap-everything behaviour.
  --wrap-in-commands          also wrap refs inside the braced argument of
                              \\command{...} (off by default: command arguments
                              are never touched; \\footnote is always wrappable
                              and \\label is always protected).
  --wrap-in-comments          also wrap refs inside TeX line comments (off by
                              default: '%' comments are never touched).

Confirmation flow for orphaned candidates (book-anchored refs are never
confirmed -- they stay fully automatic):
  Every candidate is given a stable identity (its file plus a local context
  window that is unaffected by wrapping of nearby refs) and checked against
  a decision log, a JSON file (--review-file, default .bref-review.json):
    - already "accept"  -> wrapped automatically, never re-asked
    - already "reject"  -> left alone, never re-proposed
    - already "correct" -> wrapped with the user-typed book
    - new / "pending"   -> confirmed interactively when stdin is a TTY
                           (keys below), otherwise recorded as "pending"
                           for a later decision.
  New candidates are shown in batches of five: a table of the batch
  (# | line | ref | proposed book | text, where text is 50 chars before the
  ref and 20 chars after), then each item is queried one at a time,
  reproducing its own table row.  Keys per item:
    a  accept the proposed book        (bare Return = accept, the default)
    r  reject -- leave the ref bare
    e  edit the book for this item only
    A  accept all remaining items in the batch (proposed books)
    E  edit the book for all remaining items in the batch
    s  skip the rest -- stop asking, keep decisions made so far
    q  quit -- same as s, exit status 130 (Ctrl-C does the same)
  Decisions are applied on the run they are made -- there is no separate
  "apply" step and no re-run is needed to take effect.  The log is kept with
  the full details (file, line, ref, proposed book, snippet, your decision)
  so you can re-run, audit, or undo later.  Useful flags:
    --interactive / --no-interactive   force the prompt on / off
    --auto-accept                      wrap every orphan, no log, no prompts
    --reset-review                     discard the log and start a fresh review

Usage:
    python3 wrap_brefs.py FILE.tex                 # write FILE.wrapped.tex
    python3 wrap_brefs.py FILE.tex --inplace       # modify FILE in place
    python3 wrap_brefs.py FILE.tex --dry-run       # report only, change nothing
    python3 wrap_brefs.py DIR/                     # process every .tex in DIR
    python3 wrap_brefs.py FILE.tex --wrap-in-comments
                                   # also wrap refs in % comments
    python3 wrap_brefs.py FILE.tex --wrap-orphaned-references
                                   # confirm each new orphan (interactive on TTY)
    python3 wrap_brefs.py FILE.tex --wrap-orphaned-references --no-interactive
                                   # log new orphans as pending, apply remembered
    python3 wrap_brefs.py FILE.tex --wrap-orphaned-references --auto-accept
                                   # legacy: wrap every orphan without review

Exit status: 0 on success (even if nothing was wrapped), 1 on error,
             130 if a review is quit (q or Ctrl-C; decisions made so far are
             kept in the review file).
"""

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone

# ---------------------------------------------------------------------------
# Book list -- curated to AVOID false positives.
#
# Only tokens that resolve to the correct book are included. Bare tokens that
# the engine mis-resolves to the WRONG book (Corinthians->Col, Timothy->Titus,
# Samuel->Zech, Chronicles->Col, Clement->Col, Solomon->Song) and tokens that
# do not resolve at all (Peter, Pet., Jub./Jubilees, 4 Ezra, Obad, Phlm) are
# deliberately EXCLUDED. Numbered full names (1 Peter, 2 John, 1 Clement, ...)
# are safe and are the form the user actually cites.
# ---------------------------------------------------------------------------
_BOOKS = [
    # Old Testament
    "Gen", "Genesis", "Exo", "Exodus", "Lev", "Leviticus", "Num", "Numbers",
    "Deut", "Deuteronomy", "Josh", "Joshua", "Judg", "Judges", "Ruth",
    "1 Sam", "1Sam", "1 Samuel", "2 Sam", "2Sam", "2 Samuel",
    "1 Kgs", "1Kgs", "1 Kings", "2 Kgs", "2Kgs", "2 Kings",
    "1 Chr", "1Chr", "1 Chronicles", "2 Chr", "2Chr", "2 Chronicles",
    "Ezra", "Neh", "Nehemiah", "Esth", "Esther", "Job",
    "Ps", "Psa", "Psalms", "Psalm",
    "Prov", "Proverbs", "Eccl", "Ecclesiastes", "Song",
    "Isa", "Isaiah", "Jer", "Jeremiah", "Lam", "Lamentations",
    "Ezek", "Ezekiel", "Dan", "Daniel", "Hos", "Hosea", "Joel", "Amos",
    "Jonah", "Mic", "Micah", "Nah", "Nahum",
    "Hab", "Habakkuk", "Zeph", "Zephaniah", "Hag", "Haggai",
    "Zech", "Zechariah", "Mal", "Malachi",
    # New Testament
    "Matt", "Matthew", "Mark", "Mk", "Luke", "Lk", "John", "Acts",
    "Rom", "Romans",
    "1 Cor", "1Cor", "1 Corinthians", "2 Cor", "2Cor", "2 Corinthians",
    "Gal", "Galatians", "Eph", "Ephesians", "Phil", "Philippians",
    "Col", "Colossians",
    "1 Thess", "1Thess", "1 Thessalonians", "2 Thess", "2Thess",
    "2 Thessalonians",
    "1 Tim", "1Tim", "1 Timothy", "2 Tim", "2Tim", "2 Timothy",
    "Titus", "Heb", "Hebrews", "Jas", "James",
    "1 Pet", "1Pet", "1 Peter", "2 Pet", "2Pet", "2 Peter",
    "1 John", "1John", "2 John", "2John", "3 John", "3John",
    "Jude", "Rev", "Revelation",
    # Pseudepigraphal / patristic (registered by bibleref-extra)
    "1 Clement", "1Clem", "1 Enoch", "1En",
]

# Qumran shelf marks: digit-initial token containing a capital Q (4Q17, 1QS,
# 1QpHab, 11QTempl, ...). Auto-registered on the fly by bibleref-extra, so any
# such token is valid inside a \bref. They are NEVER a string-starter.
_QUMRAN = r"\d+Q[A-Za-z0-9]*"

# ---------------------------------------------------------------------------
# Maximum number allowed in a BARE (chapter-only) unit, per book.  For
# multi-chapter books this is the chapter count; for single-chapter books the
# number is a verse, so the verse count is used.  A bare number above the
# limit ("Matthew. 342") is a page number, not a reference, and is rejected.
# ---------------------------------------------------------------------------
_LIMITS = [
    (50, ["Gen", "Genesis"]), (40, ["Exo", "Exodus"]),
    (27, ["Lev", "Leviticus"]), (36, ["Num", "Numbers"]),
    (34, ["Deut", "Deuteronomy"]), (24, ["Josh", "Joshua"]),
    (21, ["Judg", "Judges"]), (4, ["Ruth"]),
    (31, ["1 Sam", "1Sam", "1 Samuel"]), (24, ["2 Sam", "2Sam", "2 Samuel"]),
    (22, ["1 Kgs", "1Kgs", "1 Kings"]), (25, ["2 Kgs", "2Kgs", "2 Kings"]),
    (29, ["1 Chr", "1Chr", "1 Chronicles"]),
    (36, ["2 Chr", "2Chr", "2 Chronicles"]),
    (10, ["Ezra"]), (13, ["Neh", "Nehemiah"]), (10, ["Esth", "Esther"]),
    (42, ["Job"]), (150, ["Ps", "Psa", "Psalm", "Psalms"]),
    (31, ["Prov", "Proverbs"]), (12, ["Eccl", "Ecclesiastes"]), (8, ["Song"]),
    (66, ["Isa", "Isaiah"]), (52, ["Jer", "Jeremiah"]),
    (5, ["Lam", "Lamentations"]), (48, ["Ezek", "Ezekiel"]),
    (12, ["Dan", "Daniel"]), (14, ["Hos", "Hosea"]), (4, ["Joel"]),
    (9, ["Amos"]), (4, ["Jonah"]), (7, ["Mic", "Micah"]),
    (3, ["Nah", "Nahum"]), (3, ["Hab", "Habakkuk"]),
    (3, ["Zeph", "Zephaniah"]), (2, ["Hag", "Haggai"]),
    (14, ["Zech", "Zechariah"]), (4, ["Mal", "Malachi"]),
    (28, ["Matt", "Matthew"]), (16, ["Mark", "Mk"]),
    (24, ["Luke", "Lk"]), (21, ["John"]), (28, ["Acts"]),
    (16, ["Rom", "Romans"]),
    (16, ["1 Cor", "1Cor", "1 Corinthians"]),
    (13, ["2 Cor", "2Cor", "2 Corinthians"]),
    (6, ["Gal", "Galatians"]), (6, ["Eph", "Ephesians"]),
    (4, ["Phil", "Philippians"]), (4, ["Col", "Colossians"]),
    (5, ["1 Thess", "1Thess", "1 Thessalonians"]),
    (3, ["2 Thess", "2Thess", "2 Thessalonians"]),
    (6, ["1 Tim", "1Tim", "1 Timothy"]),
    (4, ["2 Tim", "2Tim", "2 Timothy"]),
    (3, ["Titus"]), (13, ["Heb", "Hebrews"]),
    (5, ["Jas", "James"]),
    (5, ["1 Pet", "1Pet", "1 Peter"]), (3, ["2 Pet", "2Pet", "2 Peter"]),
    (5, ["1 John", "1John"]),
    (17, ["2 John", "2John"]), (15, ["3 John", "3John"]),
    (25, ["Jude"]), (22, ["Rev", "Revelation"]),
    (64, ["1 Clement", "1Clem"]), (108, ["1 Enoch", "1En"]),
]
_MAXBARE = {}
for _lim, _toks in _LIMITS:
    for _t in _toks:
        _MAXBARE[_t] = _lim

# ---------------------------------------------------------------------------
# Reference grammar.
#   unit   := num (':num')? (dash num (':num')?)?
#   ref    := unit (sep unit)*           sep := ',' or ';'
#   item   := (book ' ')? ref            book := any book or Qumran mark
#   string := starter-book ' ' ref (sep? item)*
# A bare ref (no book) is a carry-over that inherits the nearest preceding
# book.  bibleref-parse list rules: a bare number after ',' or ';' is a
# whole chapter at the start of the list or after a bare atom ('Acts 15, 21'
# = chapters 15 and 21; '2 Cor 11, 13' = chapters 11 and 13), but a VERSE in
# the previous chapter right after a ch:vv atom ('3:9, 13' = 3:9 and 3:13,
# valid for 2 Peter).  After a dash, a number is a verse when the unit just
# ended in a verse ('1:18-22'), otherwise a chapter ('7-8').
# ---------------------------------------------------------------------------
_NUM = r"\d+"
_DASH = r"[-\u2013\u2014]{1,2}"
# A digit run that starts a Qumran shelf-mark (4Q17, 11QTempl) is NOT a
# chapter number: a unit must never begin at such a position.
_NOTQ = r"(?!\d+Q[A-Za-z0-9])"
# A digit that is the numeral of a numbered book ("2 Tim", "1 John",
# "1 Clement", "1 Enoch") must not be read as a carry-over chapter.
_NOTNUMBOOK = (
    r"(?!\s+(?:Samuel|Chronicles|Corinthians|Thessalonians|Timothy|Kings|"
    r"Peter|John|Clement|Enoch|Sam|Kgs|Chr|Cor|Thess|Tim|Pet|"
    r"Q[A-Za-z0-9])\.?(?!\w))"
)
_UNIT = (
    rf"{_NOTQ}{_NUM}{_NOTNUMBOOK}(?::\s*{_NUM})?"
    rf"(?:\s*{_DASH}\s*{_NOTQ}{_NUM}{_NOTNUMBOOK}(?::\s*{_NUM})?)?"
)
_REF = rf"{_UNIT}(?:\s*[,;]\s*{_UNIT})*"

def _alts(books):
    return "|".join(re.escape(b) for b in sorted(books, key=len, reverse=True))

_BOOK_ALTS = _alts(_BOOKS)
# Numbered books ('1 Peter', '2 Tim') may legitimately follow a chapter
# number ('Matt. 16:6, 12 2 Tim 2:17'); unnumbered ones must not be
# preceded by 'digit space' -- that is a numbered (often non-canonical)
# book, e.g. '4 Ezra', not 'Ezra'.
_BOOK_ALTS_UNNUM = _alts([b for b in _BOOKS if not b[0].isdigit()])
_BOOK_ALTS_NUM = _alts([b for b in _BOOKS if b[0].isdigit()])
_BOOK_RE = rf"(?:{_BOOK_ALTS})\.?"
_ANYBOOK_RE = rf"(?:{_BOOK_ALTS}|{_QUMRAN})\.?"
_ITEM = rf"(?:{_ANYBOOK_RE}\s+)?{_REF}"
_ITEMSEP = r"(?:\s*[,;]\s*|\s+)"
_STRING_RE = re.compile(
    rf"(?:(?<!\d[ \t])\b(?:{_BOOK_ALTS_UNNUM})\.?"
    rf"|\b(?:{_BOOK_ALTS_NUM})\.?)"
    rf"\s+{_REF}({_ITEMSEP}{_ITEM})*"
)
_ANYBOOK_TOKEN_RE = re.compile(rf"\b(?:{_BOOK_ALTS}|{_QUMRAN})\.?")

# ---------------------------------------------------------------------------
# Orphaned (bookless) references -- for --wrap-orphaned-references only.
# The FIRST unit must carry a colon ('ch:vv'); later comma/semicolon units
# may be bare chapters (bibleref-parse carry-over, e.g. '3:2, 7').  Orphaned
# refs are always wrapped as \bref*{<inherited book> <ref>}.
# ---------------------------------------------------------------------------
_ORPHAN_UNIT = (
    rf"{_NOTQ}{_NUM}:\s*{_NUM}"
    rf"(?:\s*{_DASH}\s*{_NOTQ}{_NUM}(?::\s*{_NUM})?)?"
)
_ORPHAN_REF = rf"{_ORPHAN_UNIT}(?:\s*[,;]\s*{_UNIT})*"
_ORPHAN_RE = re.compile(_ORPHAN_REF)

# Predecessor guards for orphaned refs: an all-caps source acronym (WCF, BDAG,
# ESV, NRSV, ...) or a Qumran shelf-mark directly before '3:1' means it is a
# citation of THAT source, not a carry-over of the last Bible book.
_ACRONYM_RE = re.compile(r"^[A-Z][A-Z0-9]{1,9}\.?$")
_QUMRAN_TOKEN_RE = re.compile(rf"^\d+Q[A-Za-z0-9]*\.?$")


def _unit_ok(unit, lim):
    """True if every bare-chapter number in the unit is <= lim.

    A bare number after a dash counts as a verse when the previous component
    was a verse ('1:18-22'); otherwise it is a chapter ('7-8').
    """
    prev_versed = False
    for comp in re.split(rf"\s*{_DASH}\s*", unit):
        m = re.match(r"(\d+)(?::\s*(\d+))?", comp.strip())
        if not m:
            continue
        ch, vv = m.group(1), m.group(2)
        # A component is a CHAPTER when it has a verse part, or when the
        # previous component was not a verse ('7-8'); otherwise it is a verse
        # in a range like '1:18-22' and is not chapter-bounded.
        if (vv is not None or not prev_versed) and int(ch) > lim:
            return False
        prev_versed = vv is not None
    return True


def _check_segment(book, segment):
    """All chapter numbers in this book's segment must be plausible.

    Mirrors bibleref-parse's list rules (see its parse_refpart): a bare
    number is a whole chapter at the start of the list or after a bare atom
    ('Acts 15, 21' = chapters 15 and 21), and a bare dash range is ALWAYS
    whole chapters ('1:18, 21-22' = v 1:18, ch 21-22); but a bare number
    right after a ch:vv atom is a VERSE in that chapter ('3:9, 13' = 3:9 and
    3:13, valid for 2 Peter).
    """
    lim = _MAXBARE.get(book)
    if lim is None:
        return True                       # Qumran mark: no chapter data
    prev_ch = False
    for atom in re.split(r"\s*[,;]\s*", segment):
        atom = atom.strip()
        if not atom:
            continue
        if re.match(r"^\d+Q", atom):
            continue                      # Qumran shelf-mark: no chapter data
        if re.search(r"\d+\s*:\s*\d+", atom):
            if not _unit_ok(atom, lim):
                return False
            prev_ch = True                # bare number after this is a verse
        elif re.search(rf"\d+\s*{_DASH}\s*\d+", atom):
            if not _unit_ok(atom, lim):
                return False              # bare dash range = whole chapters
            prev_ch = False
        else:                             # single bare number
            if not prev_ch and not _unit_ok(atom, lim):
                return False              # whole chapter
            # verse carry-over: prev_ch STAYS set (lua does not reset it)
    return True


def _all_bare_ok(s):
    """Every bare-chapter number in the string must fit its governing book."""
    books = list(_ANYBOOK_TOKEN_RE.finditer(s))
    for i, bm in enumerate(books):
        end = books[i + 1].start() if i + 1 < len(books) else len(s)
        if not _check_segment(bm.group().rstrip("."), s[bm.end():end]):
            return False
    return True


def _find_balanced(text, cmd):
    """Return (start, end) spans of every `cmd{...}` with balanced braces."""
    spans = []
    needle = cmd + "{"
    i = 0
    while True:
        idx = text.find(needle, i)
        if idx == -1:
            break
        j = idx + len(cmd)          # position of the opening brace
        depth = 0
        while j < len(text):
            if text[j] == "{":
                depth += 1
            elif text[j] == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        if depth == 0:
            spans.append((idx, j + 1))
            i = j + 1
        else:
            i = idx + 1
    return spans


def _brace_end(text, open_idx):
    """Index of the '}' closing the '{' at open_idx, or None if unbalanced."""
    depth = 0
    j = open_idx
    while j < len(text):
        c = text[j]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return j
        j += 1
    return None


# Command names whose braced argument is NEVER treated as protected, even
# when command-arg protection is active (i.e. unless --wrap-in-commands):
# footnote text is typeset body copy and is exactly where the author wants
# references wrapped.
_ALLCMD_EXCLUDE = frozenset({"footnote"})


def _all_command_arg_spans(text):
    """Spans of the braced argument of every `\\name{...}` command.

    `name` is any run of letters with an optional trailing '*'.  For
    `\\begin{env}` the environment's citation argument -- the braced group
    directly following `\\begin{env}` (e.g. `\\begin{epigraph}{2 Peter 3:9}`)
    -- is protected as well.
    """
    spans = []
    for m in re.finditer(r"\\([A-Za-z]+)\*?", text):
        if m.group(1) in _ALLCMD_EXCLUDE:
            continue
        j = m.end()
        while j < len(text) and text[j] in " \t":
            j += 1
        if j >= len(text) or text[j] != "{":
            continue
        k = _brace_end(text, j)
        if k is None:
            continue
        spans.append((j, k + 1))
        if m.group(1) == "begin":
            j = k + 1
            while j < len(text) and text[j] in " \t":
                j += 1
            if j < len(text) and text[j] == "{":
                k = _brace_end(text, j)
                if k is not None:
                    spans.append((j, k + 1))
    return spans


def _comment_spans(text):
    """Spans of TeX line comments: an unescaped % to the end of its line.

    Comment text is never typeset, so a 'reference' found in one (e.g. a
    %NOTE line) must not be wrapped.
    """
    return [m.span() for m in re.finditer(r"(?<!\\)%[^\n]*", text)]


def _protected_spans(text, protect_comments=True, protect_all_commands=False):
    spans = []
    # \label is ALWAYS protected: a label must stay plain text, so wrapping a
    # ref inside one corrupts the label.
    for cmd in (r"\bref*", r"\bref", r"\qref", r"\textit", r"\label"):
        spans.extend(_find_balanced(text, cmd))
    if protect_all_commands:
        spans.extend(_all_command_arg_spans(text))
    if protect_comments:
        spans.extend(_comment_spans(text))
    spans = [s for s in spans if s[1] > s[0]]
    spans.sort()
    merged = []
    for s, e in spans:
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    return merged


def _overlaps(span, protected):
    s, e = span
    for ps, pe in protected:
        if s < pe and e > ps:
            return True
    return False


def _split_paragraphs(text):
    """Return (start, end) offsets of the blank-line-separated paragraphs.

    In TeX a single newline is a space, but a blank line is a paragraph break;
    a reference string never spans a paragraph break.
    """
    spans = []
    lines = text.split("\n")
    offs = [0]
    for ln in lines[:-1]:
        offs.append(offs[-1] + len(ln) + 1)
    start = None
    for i, ln in enumerate(lines):
        if ln.strip():
            if start is None:
                start = i
        elif start is not None:
            spans.append((offs[start], offs[i]))
            start = None
    if start is not None:
        spans.append((offs[start], len(text)))
    return spans


def _orphan_preceded_ok(text, s):
    """False if the char/word before the orphaned ref at s disqualifies it.

    Kills 'WCF 3:1', 'BDAG 2:15', '11QTempl 12:5' (all-caps source / Qumran
    mark directly before, no paren in between) and refs glued to a preceding
    token.  'Paul (3:15)' is NOT disqualified: the '(' ends the predecessor
    test, and that IS a carry-over of the last mentioned book.
    """
    if s == 0:
        return True
    prev = text[s - 1]
    if prev.isalnum() or prev == "_":
        return False                    # glued to a preceding token
    if prev not in " \t":
        return True                     # '(', '"', ',', ';' ...: fine
    m = re.search(r"(\S+)\s*$", text[:s])
    if m and (_ACRONYM_RE.match(m.group(1)) or _QUMRAN_TOKEN_RE.match(m.group(1))):
        return False
    return True


def _last_book_before_pos(text, pos, win_start, comment_spans):
    """(book, offset) of the last book token before `pos` (scanning from
    `win_start`), or None.

    Book tokens inside \\bref{...}/\\bref*{...} count as mentions (they are
    explicit in the text); book tokens inside TeX comments do not.
    """
    best = None
    for m in _ANYBOOK_TOKEN_RE.finditer(text, win_start, pos):
        if _overlaps(m.span(), comment_spans):
            continue
        best = (m.group().rstrip("."), m.start())
    return best


def _last_book_before(text, pos, win_start, comment_spans):
    """The last book token before `pos`, or None (no offset)."""
    hit = _last_book_before_pos(text, pos, win_start, comment_spans)
    return hit[0] if hit else None


def discover(text, protect_comments=True, plausibility=False,
             wrap_orphaned=False, orphaned_paragraphs=1,
             protect_all_commands=True):
    """Find the wraps WITHOUT applying them.  Returns (anchored, orphans).

    anchored: book-anchored wraps (kind "bref"), in file order.
    orphans:  orphaned candidates (kind "bref*"), in file order; each also
              carries book_pos (offset of the inherited book token),
              inherited_where ("this paragraph" / "an earlier paragraph")
              and para_start / para_end.
    Common wrap fields:
        kind    "bref"  -- book-anchored string, wrapped as \\bref{<text>}
                "bref*" -- orphaned ref, wrapped as \\bref*{<book> <text>}
        start   offset of the first char of the original match
        end     offset just past the last char of the original match
        book    anchor book ("bref") or inherited book ("bref*")
        text    the matched source text
    """
    protected = _protected_spans(
        text, protect_comments, protect_all_commands)
    comments = _comment_spans(text) if protect_comments else []

    paras = _split_paragraphs(text)
    anchored = []
    anchored_spans = []

    # Pass 1: book-anchored strings -> \bref{...}
    for ps, pe in paras:
        para = text[ps:pe]
        for m in _STRING_RE.finditer(para):
            span = (ps + m.start(), ps + m.end())
            if _overlaps(span, protected):
                continue
            inner = m.group(0)
            if plausibility and not _all_bare_ok(inner):
                continue                 # implausible chapter = page number
            first = _ANYBOOK_TOKEN_RE.search(inner)
            book = first.group().rstrip(".") if first else ""
            anchored.append({"kind": "bref", "start": span[0], "end": span[1],
                             "book": book, "text": inner})
            anchored_spans.append(span)

    # Pass 2: orphaned (bookless) refs -> \bref*{<inherited book> <ref>}
    orphans = []
    if wrap_orphaned:
        for idx, (ps, pe) in enumerate(paras):
            para = text[ps:pe]
            win_start = paras[max(0, idx - orphaned_paragraphs)][0]
            for m in _ORPHAN_RE.finditer(para):
                s, e = ps + m.start(), ps + m.end()
                if _overlaps((s, e), protected) or \
                   _overlaps((s, e), anchored_spans):
                    continue            # carry-over of an anchored string
                if not _orphan_preceded_ok(text, s):
                    continue
                inherited = _last_book_before_pos(text, s, win_start, comments)
                if inherited is None:
                    continue            # nothing to inherit: silent no-match
                book, book_pos = inherited
                if plausibility and not _check_segment(book, m.group(0)):
                    continue
                where = "this paragraph" if ps <= book_pos < pe \
                        else "an earlier paragraph"
                orphans.append({"kind": "bref*", "start": s, "end": e,
                                "book": book, "text": m.group(0),
                                "book_pos": book_pos,
                                "inherited_where": where,
                                "para_start": ps, "para_end": pe})

    return anchored, orphans


def apply_wraps(text, wraps):
    """Insert the given wraps (applied in reverse so earlier offsets stay
    valid)."""
    out = text
    for w in sorted(wraps, key=lambda w: w["start"], reverse=True):
        if w["kind"] == "bref":
            rep = r"\bref{" + w["text"] + "}"
        else:
            rep = r"\bref*{" + w["book"] + " " + w["text"] + "}"
        out = out[:w["start"]] + rep + out[w["end"]:]
    return out


def wrap_text(text, protect_comments=True, plausibility=False,
              wrap_orphaned=False, orphaned_paragraphs=1,
              protect_all_commands=True):
    """Return (new_text, wraps) -- discovery plus blind application of every
    candidate (the pre-confirmation behaviour; kept for compatibility)."""
    anchored, orphans = discover(
        text, protect_comments=protect_comments, plausibility=plausibility,
        wrap_orphaned=wrap_orphaned, orphaned_paragraphs=orphaned_paragraphs,
        protect_all_commands=protect_all_commands)
    wraps = anchored + orphans
    return apply_wraps(text, wraps), list(reversed(wraps))


# ---------------------------------------------------------------------------
# Stable candidate identity + decision log (the "review file").
#
# The JSON log has the shape:
#   {"version": 1, "candidates": [ {id, path, line, start, end, refText,
#     proposedBook, inheritedWhere, snippet, decision, correctedBook,
#     decidedBy, createdAt, updatedAt} ]}
#
# decision: "pending"  -- recorded, not yet judged
#           "accept"   -- wrap with proposedBook
#           "reject"   -- leave bare; never re-proposed
#           "correct"  -- wrap with correctedBook (a user-typed book token)
# ---------------------------------------------------------------------------

REVIEW_VERSION = 1
DEFAULT_REVIEW_FILE = ".bref-review.json"
_SNIPPET_WINDOW = 120

# Wrapping commands whose spans are stripped (inner text kept) when computing
# a candidate's identity window, so that an orphan candidate's id does not
# change just because a neighbouring reference got wrapped in an earlier run.
_WRAP_CMDS = ("\\bref*", "\\bref", "\\qref")


def _clean_slice(text, a, b):
    """text[a:b] with \\bref{...} / \\bref*{...} / \\qref{...} spans replaced
    by their inner text (i.e. 'unwrapped').  Other content is untouched."""
    out = []
    i = a
    n = len(text)
    while i < b:
        if text[i] == "\\":
            handled = False
            for cmd in _WRAP_CMDS:
                if text.startswith(cmd, i):
                    j = i + len(cmd)
                    if j < n and text[j] == "{":
                        k = _brace_end(text, j)
                        if k is not None:
                            out.append(text[j + 1:k])
                            i = k + 1
                            handled = True
                            break
            if not handled:
                out.append(text[i])
                i += 1
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def _candidate_window(text, s, e):
    """The candidate's own TeX line, 'unwrapped' (see _clean_slice).

    A line (not a fixed char count) is used so the window is immune to
    offset drift: wrapping or editing text ELSEWHERE on the line changes the
    raw offsets but not the cleaned line content.
    """
    ls = text.rfind("\n", 0, s) + 1
    le = text.find("\n", e)
    if le == -1:
        le = len(text)
    return _clean_slice(text, ls, le)


def _candidate_id(path, text, s, e):
    """Stable identity of an orphan candidate.

    sha256 over the absolute file path and the candidate's own TeX line,
    with already-wrapped refs 'unwrapped' (see _clean_slice).  Because the
    window is the whole line, the id survives wrapping of nearby refs on that
    line; it changes only if the candidate's own line was edited -- which is
    exactly when re-confirmation is wanted.
    """
    h = hashlib.sha256()
    h.update(os.path.abspath(path).encode("utf-8"))
    h.update(b"\x1f")
    h.update(_candidate_window(text, s, e).encode("utf-8"))
    return h.hexdigest()


def _load_review(path):
    """Return { (abs_path, id): record } from the log; {} if absent/bad."""
    by_key = {}
    if not path or not os.path.isfile(path):
        return by_key
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as exc:
        print(f"warning: cannot read review file {path}: {exc}",
              file=sys.stderr)
        return by_key
    for rec in data.get("candidates", []):
        if not isinstance(rec, dict):
            continue
        p, i = rec.get("path"), rec.get("id")
        if isinstance(p, str) and isinstance(i, str):
            by_key[(os.path.abspath(p), i)] = rec
    return by_key


def _save_review(path, by_key):
    recs = sorted(by_key.values(),
                  key=lambda r: (r.get("path", ""), r.get("id", "")))
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"version": REVIEW_VERSION, "candidates": recs},
                  f, indent=2, ensure_ascii=False)
        f.write("\n")


def _new_record(path, text, cand):
    s, e = cand["start"], cand["end"]
    a = max(0, s - _SNIPPET_WINDOW)
    b = min(len(text), e + _SNIPPET_WINDOW)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return {
        "id": _candidate_id(path, text, s, e),
        "path": os.path.abspath(path),
        "line": 1 + text.count("\n", 0, s),
        "start": s,
        "end": e,
        "refText": cand["text"],
        "proposedBook": cand["book"],
        "inheritedWhere": cand["inherited_where"],
        "snippet": _clean_slice(text, a, b).replace("\n", " / "),
        "decision": "pending",
        "correctedBook": None,
        "decidedBy": None,
        "createdAt": now,
        "updatedAt": now,
    }


def _decide(rec, decision, corrected_book):
    rec["decision"] = decision
    rec["correctedBook"] = corrected_book
    rec["decidedBy"] = "user"
    rec["updatedAt"] = datetime.now(timezone.utc).isoformat(
        timespec="seconds")


def _orphan_wrap(cand, book):
    return {"kind": "bref*", "start": cand["start"], "end": cand["end"],
            "book": book, "text": cand["text"]}


REVIEW_BATCH = 5          # candidates shown/queried per batch
_TEXT_BEFORE = 50         # chars of context shown before the ref
_TEXT_AFTER = 20          # ...and after it


def _candidate_text(text, s, e):
    """Context for a candidate: _TEXT_BEFORE chars before the ref, the ref
    itself, and _TEXT_AFTER chars after it (newlines flattened)."""
    a = max(0, s - _TEXT_BEFORE)
    b = min(len(text), e + _TEXT_AFTER)
    snippet = text[a:b].replace("\n", " ")
    return ("…" if a else "") + snippet + ("…" if b < len(text) else "")


def _print_batch_table(batch, offset, n, text):
    """Print one batch (<= REVIEW_BATCH) of candidates as a grid:
    # | line | ref | proposed book | text."""
    headers = ("#", "line", "ref", "proposed book", "text")
    rows = []
    for j, (cand, _rec) in enumerate(batch):
        line = 1 + text.count("\n", 0, cand["start"])
        rows.append((str(offset + j + 1), str(line), cand["text"],
                     cand["book"],
                     _candidate_text(text, cand["start"], cand["end"])))
    widths = [max(len(h), max((len(r[c]) for r in rows), default=0))
              for c, h in enumerate(headers)]

    def fmt(cells):
        return ("|" + "|".join(" " + c.ljust(w) for c, w in zip(cells, widths))
                + "|")

    batch_no = offset // REVIEW_BATCH + 1
    n_batches = (n + REVIEW_BATCH - 1) // REVIEW_BATCH
    last = min(offset + REVIEW_BATCH, n)
    print(f"\n[batch {batch_no} of {n_batches}]  items {offset + 1}-{last} of {n}")
    print(fmt(headers))
    print("|" + "|".join("-" * (w + 2) for w in widths) + "|")
    for r in rows:
        print(fmt(r))


_CANCEL = object()        # sentinel: user bailed out of the book prompt


def _prompt_candidate(item_no, n, cand, text, batch_remaining):
    """Ask one interactive question.  Returns (action, corrected_book).

    action: "accept" | "reject" | "correct" | "accept_all" | "correct_all"
            | "skip_rest" | "quit"
    """
    s, e = cand["start"], cand["end"]
    line = 1 + text.count("\n", 0, s)
    # Reproduce the item's table row: # | line | ref | proposed book | text.
    print(f"\n  [{item_no}/{n}]  {line}  {cand['text']}  {cand['book']}")
    print(f'     "{_candidate_text(text, s, e)}"')
    while True:
        try:
            raw = input(f"  accept (a) / reject (r) / edit book (e) / "
                        f"accept all {batch_remaining} (A) / "
                        f"edit book for all {batch_remaining} (E) / "
                        "skip rest (s) / quit (q)? [a] ").strip()
        except EOFError:
            return "skip_rest", None
        low = raw.lower()
        if raw == "A" or low in ("all", "acceptall", "accept all",
                                "accept-all"):
            return "accept_all", None
        if not low:
            low = "a"
        if low in ("a", "accept", "y", "yes"):
            return "accept", None
        if low in ("r", "reject", "n", "no"):
            return "reject", None
        if low in ("s", "skip", "skiprest", "skip rest", "skip-rest"):
            return "skip_rest", None
        if low in ("q", "quit", "x", "exit"):
            return "quit", None
        if raw == "E" or low in ("editall", "edit all", "edit-all",
                                "bookall", "book all", "book-all"):
            tok = _ask_book(cand)
            if tok is _CANCEL:
                continue                  # back to the main question
            if tok is None:
                return "skip_rest", None  # EOF
            return "correct_all", tok
        if low in ("e", "edit", "b", "book"):
            tok = _ask_book(cand)
            if tok is _CANCEL:
                continue                  # back to the main question
            if tok is None:
                return "skip_rest", None  # EOF
            return "correct", tok
        # anything else: ask again


def _ask_book(cand):
    """Ask for a corrected book token.  Returns the token, _CANCEL if the
    user bailed out, or None on EOF."""
    while True:
        try:
            tok = input(f"  book token [proposed: {cand['book']},"
                        " cancel]? ").strip()
        except EOFError:
            return None
        if tok.lower() in ("cancel", "c", "q"):
            return _CANCEL
        tok = tok.rstrip(".")
        if tok in _BOOKS or _QUMRAN_TOKEN_RE.match(tok):
            return tok
        print("  not a recognised book token (try '2 Peter', '1QS',"
              " '4Q413') -- again, or 'cancel'.")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _process_file(path, inplace, dry_run, verbose, review_file=None,
                  interactive=None, auto_accept=False,
                  protect_comments=True, plausibility=False,
                  wrap_orphaned=False, orphaned_paragraphs=1,
                  protect_all_commands=True):
    """Process one file through the confirmation flow.

    Returns (wraps_applied, quit_requested).  `interactive` is True/False to
    force, or None for auto (prompt iff stdin is a TTY).
    """
    with open(path, encoding="utf-8") as f:
        text = f.read()

    anchored, orphans = discover(
        text, protect_comments=protect_comments, plausibility=plausibility,
        wrap_orphaned=wrap_orphaned,
        orphaned_paragraphs=orphaned_paragraphs,
        protect_all_commands=protect_all_commands)

    by_key = {} if auto_accept else _load_review(review_file)
    log_changed = False
    accepted = []
    n_remembered_acc = n_remembered_rej = 0
    quit_requested = False

    try:
        if verbose and anchored:
            print(f"  book-anchored (\\bref): {len(anchored)}")
            for w in anchored:
                print(f"    + {w['text'].replace(chr(10), '\\n')}")

        # Resolve each orphaned candidate against the decision log.
        fresh = []                     # (candidate, record) needing a decision
        for cand in orphans:
            if auto_accept:
                accepted.append(_orphan_wrap(cand, cand["book"]))
                n_remembered_acc += 1
                continue
            key = (os.path.abspath(path),
                   _candidate_id(path, text, cand["start"], cand["end"]))
            rec = by_key.get(key)
            if rec is not None and rec.get("decision") == "accept":
                accepted.append(_orphan_wrap(cand, cand["book"]))
                n_remembered_acc += 1
            elif rec is not None and rec.get("decision") == "correct":
                accepted.append(_orphan_wrap(
                    cand, rec.get("correctedBook") or cand["book"]))
                n_remembered_acc += 1
            elif rec is not None and rec.get("decision") == "reject":
                n_remembered_rej += 1
            else:
                if rec is None:
                    rec = _new_record(path, text, cand)
                    by_key[key] = rec
                    log_changed = True
                fresh.append((cand, rec))

        n_new = len(fresh)
        want_prompt = (interactive is True) or \
            (interactive is None and not dry_run and sys.stdin.isatty())
        if n_new:
            if dry_run:
                print(f"  orphaned: {n_new} new (would be reviewed),"
                      f" {n_remembered_acc} remembered-accept,"
                      f" {n_remembered_rej} remembered-reject")
            elif want_prompt:
                print(f"  reviewing {n_new} new orphaned candidate(s)"
                      f" ({n_remembered_acc} already accepted,"
                      f" {n_remembered_rej} already rejected)")
            elif n_remembered_acc + n_remembered_rej:
                print(f"  {n_remembered_acc} remembered-accept,"
                      f" {n_remembered_rej} remembered-reject")
            else:
                where = f" in {review_file}" if review_file else ""
                print(f"  {n_new} new orphaned candidate(s) recorded as"
                      f" pending{where}")

        if want_prompt and n_new:
            n = len(fresh)
            i = 0
            while i < n:
                batch = fresh[i:i + REVIEW_BATCH]
                _print_batch_table(batch, i, n, text)
                resume = i + len(batch)      # default: continue at next batch
                stop_all = False
                for j, (cand, rec) in enumerate(batch):
                    action, corrected = _prompt_candidate(
                        i + j + 1, n, cand, text, len(batch) - j)
                    if action == "quit":
                        quit_requested = True
                        stop_all = True
                        break
                    if action == "skip_rest":
                        stop_all = True
                        break
                    if action == "accept_all":
                        # Accept this item and every remaining one in the batch.
                        for k in range(j, len(batch)):
                            c2, r2 = batch[k]
                            _decide(r2, "accept", None)
                            accepted.append(_orphan_wrap(c2, c2["book"]))
                        log_changed = True
                        if review_file and not dry_run:
                            _save_review(review_file, by_key)
                        break                  # resume = i + len(batch)
                    if action == "correct_all":
                        # Correct this item and every remaining one in the
                        # batch to the same book.
                        for k in range(j, len(batch)):
                            c2, r2 = batch[k]
                            _decide(r2, "correct", corrected)
                            accepted.append(_orphan_wrap(c2, corrected))
                        log_changed = True
                        if review_file and not dry_run:
                            _save_review(review_file, by_key)
                        break                  # resume = i + len(batch)
                    if action == "accept":
                        _decide(rec, "accept", None)
                        accepted.append(_orphan_wrap(cand, cand["book"]))
                    elif action == "reject":
                        _decide(rec, "reject", None)
                    elif action == "correct":
                        _decide(rec, "correct", corrected)
                        accepted.append(_orphan_wrap(cand, corrected))
                    log_changed = True
                    if review_file and not dry_run:
                        _save_review(review_file, by_key)
                if stop_all:
                    break
                i = resume

        n_pending = sum(1 for _c, r in fresh
                        if r.get("decision") == "pending")
        n_acc = len(accepted)

        if dry_run:
            msg = (f"{path}: {len(anchored)} book-anchored + {n_acc} "
                   f"orphaned reference(s) would be wrapped")
            if n_pending:
                msg += f" ({n_pending} orphan(s) pending decision)"
            print(msg)
            return len(anchored) + n_acc, False

        if quit_requested:
            print(f"{path}: review ended -- no file written "
                  f"(decisions made so far saved to the review file)")
            return 0, True

        wraps = anchored + accepted
        new_text = apply_wraps(text, wraps) if wraps else text
        tail = f", {n_pending} pending" if n_pending else ""
        if wraps and not inplace:
            out = (os.path.splitext(path)[0] + ".wrapped"
                   + os.path.splitext(path)[1])
            with open(out, "w", encoding="utf-8") as f:
                f.write(new_text)
            print(f"{path}: wrote {out} "
                  f"({len(anchored)} book-anchored, {n_acc} orphaned{tail})")
        elif wraps:
            with open(path, "w", encoding="utf-8") as f:
                f.write(new_text)
            print(f"{path}: updated in place "
                  f"({len(anchored)} book-anchored, {n_acc} orphaned{tail})")
        elif n_pending:
            print(f"{path}: nothing to wrap yet "
                  f"({n_pending} orphan(s) pending decision in {review_file})")
        else:
            print(f"{path}: nothing to wrap")

        return len(anchored) + n_acc, quit_requested
    finally:
        if review_file and log_changed and not dry_run:
            _save_review(review_file, by_key)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Wrap unwrapped Bible references in \\bref{...}.")
    ap.add_argument("paths", nargs="+",
                    help=".tex files or directories to process")
    ap.add_argument("--inplace", action="store_true",
                    help="modify the input file(s) in place")
    ap.add_argument("--dry-run", action="store_true",
                    help="report what would be wrapped, change nothing")
    ap.add_argument("--verbose", "-v", action="store_true",
                    help="print each wrapped reference")
    ap.add_argument("--wrap-in-comments", action="store_true",
                    help="also wrap references inside TeX line comments "
                         "(by default, '%%' comments are never touched)")
    ap.add_argument("--with-plausibility-check", action="store_true",
                    help="reject strings whose carry-over chapter numbers are "
                         "implausible for their book (e.g. '2 Peter ... 4:13'); "
                         "off by default -- bibleref-parse does the real "
                         "verification")
    ap.add_argument("--wrap-orphaned-references", action="store_true",
                    help="also wrap bookless 'ch:vv' refs as "
                         "\\bref*{<book> <ref>}, inheriting the last book "
                         "mentioned in the current or previous paragraph(s); "
                         "refs with no book in scope are silently skipped")
    ap.add_argument("--orphaned-paragraphs", type=int, default=1,
                    help="how many PREVIOUS paragraphs to search for an "
                         "inherited book (default: 1; 0 = current paragraph "
                         "only)")
    ap.add_argument("--wrap-in-commands", action="store_true",
                    help="wrap refs inside the braced argument of \\command{...} "
                         "(by default, command arguments are never touched; "
                         "\\footnote is typeset body copy and is always "
                         "wrappable; \\label is always protected)")
    # Confirmation-flow flags (orphaned candidates only).
    ap.add_argument("--review-file", default=DEFAULT_REVIEW_FILE,
                    metavar="PATH",
                    help="decision log for orphaned candidates "
                         "(default: .bref-review.json)")
    ap.add_argument("--reset-review", action="store_true",
                    help="discard the existing decision log and start a "
                         "fresh review")
    ap.add_argument("--interactive", dest="interactive", default=None,
                    action="store_const", const=True,
                    help="always confirm new orphaned candidates "
                         "interactively (even without a TTY)")
    ap.add_argument("--no-interactive", dest="interactive", default=None,
                    action="store_const", const=False,
                    help="never prompt; new orphaned candidates are recorded "
                         "as pending in the review file")
    ap.add_argument("--auto-accept", action="store_true",
                    help="legacy behaviour: wrap every orphaned candidate "
                         "automatically, no review file, no prompts")
    args = ap.parse_args(argv)

    if args.orphaned_paragraphs < 0:
        ap.error("--orphaned-paragraphs must be >= 0")

    if args.reset_review and os.path.isfile(args.review_file):
        os.remove(args.review_file)

    files = []
    for p in args.paths:
        if os.path.isdir(p):
            for root, _dirs, names in os.walk(p):
                for n in sorted(names):
                    if n.endswith(".tex"):
                        files.append(os.path.join(root, n))
        elif os.path.isfile(p):
            files.append(p)
        else:
            print(f"warning: {p} not found", file=sys.stderr)

    if not files:
        print("error: no .tex files to process", file=sys.stderr)
        return 1

    total = 0
    try:
        for f in files:
            try:
                n, quit_requested = _process_file(
                    f, args.inplace, args.dry_run, args.verbose,
                    review_file=args.review_file,
                    interactive=args.interactive,
                    auto_accept=args.auto_accept,
                    protect_comments=not args.wrap_in_comments,
                    plausibility=args.with_plausibility_check,
                    wrap_orphaned=args.wrap_orphaned_references,
                    orphaned_paragraphs=args.orphaned_paragraphs,
                    protect_all_commands=not args.wrap_in_commands)
                total += n
                if quit_requested:
                    print("stopping -- remaining file(s) not processed",
                          file=sys.stderr)
                    return 130
            except Exception as exc:  # keep going on per-file errors
                print(f"error processing {f}: {exc}", file=sys.stderr)
    except KeyboardInterrupt:
        print("\ninterrupted -- decisions made so far saved to the review "
              "file", file=sys.stderr)
        return 130

    if args.dry_run:
        print(f"\n{total} reference(s) across {len(files)} file(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
