#!/usr/bin/env python3
"""
wrap_brefs.py -- find unwrapped Bible references in a .tex file and wrap them
in \\bref{...}, merging a run of references into a single \\bref.

Conservative by design: a string is only wrapped when it is anchored by a
known book token.  Content already inside \\bref{...}, \\bref*{...},
\\qref{...}, \\textit{...} or \\label{...}, or inside a TeX line comment, is
never touched (override comments with --no-comments), and a bare chapter:verse
with no preceding book is never wrapped on its own by default.  A book
preceded by a numeral ('4 Ezra') is not treated as the canonical book.

Optional behaviours, all off by default:
  --with-plausibility-check   reject a book-anchored string (or an orphaned
                              ref) whose bare chapter numbers are implausible
                              for the governing book (e.g. '2 Peter ... 4:13').
                              bibleref-parse performs the real verification, so
                              this gate is opt-in.
  --wrap-orphaned-references  also wrap bookless 'ch:vv' refs, inheriting the
                              last book mentioned in the current or previous
                              paragraph(s) (--orphaned-paragraphs N).  These are
                              ALWAYS wrapped in the starred form
                              \\bref*{<book> <ref>}; if no book is in scope the
                              ref is silently left alone.  A ref directly
                              preceded by an all-caps source acronym (WCF 3:1)
                              or a Qumran mark is never orphan-wrapped.
  --protect-all-commands      never wrap a ref inside the braced argument of
                              any \\command{...}, except \\footnote{...}
                              (\\label is always protected, even without this).

Usage:
    python3 wrap_brefs.py FILE.tex                 # write FILE.wrapped.tex
    python3 wrap_brefs.py FILE.tex --inplace       # modify FILE in place
    python3 wrap_brefs.py FILE.tex --dry-run       # report only, change nothing
    python3 wrap_brefs.py DIR/                     # process every .tex in DIR
    python3 wrap_brefs.py FILE.tex --no-comments   # also wrap refs in % comments

Exit status: 0 on success (even if nothing was wrapped), 1 on error.
"""

import argparse
import os
import re
import sys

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


# Command names whose braced argument must NEVER be treated as protected
# even under --protect-all-commands: footnote text is typeset body copy and
# is exactly where the author wants references wrapped.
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


def _last_book_before(text, pos, win_start, comment_spans):
    """The last book token before `pos` (scanning from `win_start`), or None.

    Book tokens inside \\bref{...}/\\bref*{...} count as mentions (they are
    explicit in the text); book tokens inside TeX comments do not.
    """
    best = None
    for m in _ANYBOOK_TOKEN_RE.finditer(text, win_start, pos):
        if _overlaps(m.span(), comment_spans):
            continue
        best = m.group().rstrip(".")
    return best


def wrap_text(text, protect_comments=True, plausibility=False,
              wrap_orphaned=False, orphaned_paragraphs=1,
              protect_all_commands=False):
    """Return (new_text, wraps).

    Each wrap is a dict:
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
    wraps = []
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
            wraps.append({"kind": "bref", "start": span[0], "end": span[1],
                          "book": book, "text": inner})
            anchored_spans.append(span)

    # Pass 2: orphaned (bookless) refs -> \bref*{<inherited book> <ref>}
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
                book = _last_book_before(text, s, win_start, comments)
                if book is None:
                    continue            # nothing to inherit: silent no-match
                if plausibility and not _check_segment(book, m.group(0)):
                    continue
                wraps.append({"kind": "bref*", "start": s, "end": e,
                              "book": book, "text": m.group(0)})

    # Apply in reverse so earlier positions stay valid.
    out = text
    for w in sorted(wraps, key=lambda w: w["start"], reverse=True):
        if w["kind"] == "bref":
            rep = r"\bref{" + w["text"] + "}"
        else:
            rep = r"\bref*{" + w["book"] + " " + w["text"] + "}"
        out = out[:w["start"]] + rep + out[w["end"]:]

    return out, list(reversed(wraps))


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _process_file(path, inplace, dry_run, verbose, protect_comments=True,
                  plausibility=False, wrap_orphaned=False,
                  orphaned_paragraphs=1, protect_all_commands=False):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    new_text, wraps = wrap_text(
        text, protect_comments=protect_comments, plausibility=plausibility,
        wrap_orphaned=wrap_orphaned,
        orphaned_paragraphs=orphaned_paragraphs,
        protect_all_commands=protect_all_commands)
    changed = new_text != text
    n_plain = sum(1 for w in wraps if w["kind"] == "bref")
    n_star = len(wraps) - n_plain

    if verbose and wraps:
        if n_plain:
            print(f"  book-anchored (\\bref): {n_plain}")
            for w in wraps:
                if w["kind"] == "bref":
                    print(f"    + {w['text'].replace(chr(10), '\\n')}")
        if n_star:
            print(f"  orphaned, inherited (\\bref*): {n_star}")
            for w in wraps:
                if w["kind"] == "bref*":
                    print(f"    + \\bref*{{{w['book']} {w['text']}}}"
                          f"   [inherited {w['book']}]")

    if dry_run:
        print(f"{path}: {len(wraps)} reference(s) would be wrapped "
              f"({n_plain} book-anchored, {n_star} orphaned/inherited)")
        return len(wraps)

    if changed and not inplace:
        out = os.path.splitext(path)[0] + ".wrapped" + os.path.splitext(path)[1]
        with open(out, "w", encoding="utf-8") as f:
            f.write(new_text)
        print(f"{path}: wrote {out} "
              f"({n_plain} book-anchored, {n_star} orphaned)")
    elif changed:
        with open(path, "w", encoding="utf-8") as f:
            f.write(new_text)
        print(f"{path}: updated in place "
              f"({n_plain} book-anchored, {n_star} orphaned)")
    else:
        print(f"{path}: nothing to wrap")

    return len(wraps)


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
    ap.add_argument("--no-comments", action="store_true",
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
    ap.add_argument("--protect-all-commands", action="store_true",
                    help="never wrap refs inside the braced argument of any "
                         "\\command{...}, except \\footnote{...}; \\label is "
                         "always protected even without this flag")
    args = ap.parse_args(argv)

    if args.orphaned_paragraphs < 0:
        ap.error("--orphaned-paragraphs must be >= 0")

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
    for f in files:
        try:
            total += _process_file(
                f, args.inplace, args.dry_run, args.verbose,
                protect_comments=not args.no_comments,
                plausibility=args.with_plausibility_check,
                wrap_orphaned=args.wrap_orphaned_references,
                orphaned_paragraphs=args.orphaned_paragraphs,
                protect_all_commands=args.protect_all_commands)
        except Exception as exc:  # keep going on per-file errors
            print(f"error processing {f}: {exc}", file=sys.stderr)

    if args.dry_run:
        print(f"\n{total} reference(s) across {len(files)} file(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
