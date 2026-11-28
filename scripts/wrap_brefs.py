#!/usr/bin/env python3
"""
wrap_brefs.py -- find unwrapped Bible references in a .tex file and wrap them
in \\bref{...}, merging a run of references into a single \\bref.

Conservative by design: a string is only wrapped when it is anchored by a known
book token and every bare chapter number is plausible for its book. Content
already inside \\bref{...}, \\bref*{...}, \\qref{...} or \\textit{...}, or
inside a TeX line comment, is never touched (override with --no-comments),
and a bare chapter:verse with no preceding book is never wrapped on its own.
A book preceded by a numeral ('4 Ezra') is not treated as the canonical book.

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
# book.  bibleref-parse (default comma=list) accepts a bare chapter after ','
# or ';' as a NEW chapter of the inherited book, so 'Acts 15, 21' and
# '2 Cor 11,13' are both valid.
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
    """All bare-chapter numbers in this book's segment must be plausible."""
    lim = _MAXBARE.get(book)
    if lim is None:
        return True                       # Qumran mark: no chapter data
    unit_re = re.compile(
        rf"\d+(?::\s*\d+)?(?:\s*{_DASH}\s*\d+(?::\s*\d+)?)?")
    for m in unit_re.finditer(segment):
        if segment[m.end():m.end() + 1] == "Q":
            continue                      # Qumran shelf-mark, not a chapter
        if not _unit_ok(m.group(), lim):
            return False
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


def _comment_spans(text):
    """Spans of TeX line comments: an unescaped % to the end of its line.

    Comment text is never typeset, so a 'reference' found in one (e.g. a
    %NOTE line) must not be wrapped.
    """
    return [m.span() for m in re.finditer(r"(?<!\\)%[^\n]*", text)]


def _protected_spans(text, protect_comments=True):
    spans = []
    for cmd in (r"\bref*", r"\bref", r"\qref", r"\textit"):
        spans.extend(_find_balanced(text, cmd))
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


def wrap_text(text, protect_comments=True):
    """Return (new_text, list_of_wraps). Each wrap is (start, end, book)."""
    protected = _protected_spans(text, protect_comments)

    wraps = []
    for ps, pe in _split_paragraphs(text):
        para = text[ps:pe]
        for m in _STRING_RE.finditer(para):
            span = (ps + m.start(), ps + m.end())
            if _overlaps(span, protected):
                continue
            inner = m.group(0)
            if not _all_bare_ok(inner):
                continue                 # implausible chapter = page number
            first = _ANYBOOK_TOKEN_RE.search(inner)
            book = first.group().rstrip(".") if first else ""
            wraps.append((span[0], span[1], book))

    # Apply in reverse so earlier positions stay valid.
    out = text
    for s, e, _book in sorted(wraps, key=lambda w: w[0], reverse=True):
        out = out[:s] + r"\bref{" + text[s:e] + "}" + out[e:]

    return out, list(reversed(wraps))


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _process_file(path, inplace, dry_run, verbose, protect_comments=True):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    new_text, wraps = wrap_text(text, protect_comments)
    changed = new_text != text

    if verbose and wraps:
        for s, e, book in wraps:
            snippet = text[s:e].replace("\n", "\\n")
            print(f"  + {snippet}")

    if dry_run:
        print(f"{path}: {len(wraps)} reference(s) would be wrapped")
        return len(wraps)

    if changed and not inplace:
        out = os.path.splitext(path)[0] + ".wrapped" + os.path.splitext(path)[1]
        with open(out, "w", encoding="utf-8") as f:
            f.write(new_text)
        print(f"{path}: wrote {out} ({len(wraps)} wrapped)")
    elif changed:
        with open(path, "w", encoding="utf-8") as f:
            f.write(new_text)
        print(f"{path}: updated in place ({len(wraps)} wrapped)")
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
    args = ap.parse_args(argv)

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
                protect_comments=not args.no_comments)
        except Exception as exc:  # keep going on per-file errors
            print(f"error processing {f}: {exc}", file=sys.stderr)

    if args.dry_run:
        print(f"\n{total} reference(s) across {len(files)} file(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
