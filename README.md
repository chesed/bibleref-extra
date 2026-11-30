# bibleref-extra

Non-canonical scripture citations for the **bibleref** stack. Lets an author
cite pseudepigraphal, **Qumran**, and patristic texts inline with the same
`\bref` entry point they already use for canonical books, and have them indexed
under proper headings (e.g. **Qumran**) exactly like any other book.

Every citation is **also** a clickable PDF hyperlink — styled as **plain text**
(no colour, underline, or box, even under `colorlinks=true`) — and a **PDF hover
tooltip** showing the verse text. Each item in a list gets its own independent
link and tooltip; the semicolons, spaces, and `cf.` prefixes stay plain text
outside the link rectangles.

Links are routed to **Logos** (default), **Biblia**, or **BibleGateway**; Qumran
shelf marks always route to a **Logos search** (Biblia/BibleGateway do not host
Dead Sea Scrolls). Tooltip verse text comes from an **offline** JSON cache —
**no network access at compile time, ever.**

It is a small, self-contained extension package. It depends only on stock TeX
Live packages (`bibleref`, `bibleref-parse`, `bibleref-sbl`, `xstring`,
`kvoptions`, `etoolbox`, `hyperref`, `pdfcomment`) plus its own offline Lua
engine (`bibleref-extra.lua`) and offline verse cache (`bible.json`; an
optional `bibleref-verses.json` fallback is recognised by the engine but not
shipped).

---

## 1. What it does

| Need | How it works |
|---|---|
| Cite a **named** non-canonical book (`1 Clement`, `1 Enoch`, `1QS`, `11QTempl`) with its SBL abbreviation | Registered once via `\brx@newbook`; `\bref` and `\ibibleverse` then treat it like a canonical book. |
| Cite an **anonymous Qumran shelf mark** (`4Q413`, `4Q521`, `11Q5`, …) with no per-document setup | Detected by rule (digit + capital `Q`) and **auto-registered on the fly**; cited via `\qref`; indexed under **Qumran**. |
| **Index** all of the above under stable, auto-numbered headings | Each book is filed under a category (`qumran`, `stl`, `cf`) with an auto-assigned entry number. |
| **Click any citation** to open it in an online Bible app | Each `\bref`/`\qref` item is wrapped in `\href{<provider URL>}{…}`, styled as plain text. |
| **Hover any citation** to read the verse | Each item carries a `\pdftooltip{…}{<verse text>}`; the actual ESV text from `bible.json`, with a navigation-label fallback. |

**The author never registers anything and never touches the network.** `\bref` is
the single entry point; Qumran marks just work; links and tooltips are automatic.

---

## 2. Configuration

### Package options (defaults in parentheses)

```latex
\usepackage[
  provider=logos,      % logos | biblia | biblegateway     (default: logos)
  translation=ESV,     % ESV, NRSV, LEB, NIV, ...          (default: ESV)
  tooltip=true,        % hover tooltip on every citation   (default: true)
  links=true,          % clickable links                   (default: true)
  hidelinks=true       % style links as plain text         (default: true)
]{bibleref-extra}
```

### Runtime switching

```latex
\brxsetup{provider=biblia, translation=LEB}   % switch provider mid-document
\brxsetup{links=false}                          % plain text, no links
\brxsetup{tooltip=false}                        % links only, no hover text
```
`\brxsetup{…}` sets the options and re-initialises the Lua engine (re-reading the
verse cache), so it can be called from anywhere in the document.

### Load order (important)

- Load `hyperref` (with your options) **before** `bibleref-extra` to avoid an
  option clash. This package loads `hyperref` and `pdfcomment` itself when they
  are not already loaded.
- Load `bibleref-extra` after `bibleref`, `bibleref-parse`, `bibleref-sbl`.
- **Links and tooltips require LuaTeX.** Under another engine the package still
  loads and citations render as plain text (a warning explains why).

---

## 3. The two entry points

### `\bref{…}` — the router (lives in this package)

`\bref` is the author's entry point. It **routes** each citation item:

- **Standard books** (OT / NT / Deuterocanonical, and registered named books)
  flow through the stock `bibleref-parse` + `bibleref-sbl` pipeline, unchanged.
- **Qumran items** are handed to `\qref`.

It preserves the stock `\bref` dispatch (`s` → `\pibiblechvs`, `o` →
`\pibiblevs`, plain → `\pibibleverse`) for the standard runs, and inserts the
book's `\BRchsep` between items. **Every item is individually wrapped as its own
link + tooltip** (see §5).

**Book carry-over.** A bare item (chapters/verses only, no book name) inherits
the book — or Qumran shelf — of the nearest preceding item that has one, in the
style of `bibleref-parse`'s own `\brp@bookname` handling:

```latex
\bref{Heb. 1:1; 3:1-6}          % 3:1-6 inherits Heb.  ->  Heb. 3:1-6
\bref{1 Cor. 10:1-6; Heb. 1:1; 3:1-6}   % per-item links preserved
\bref{2 Peter 2, 3:16; 1:18, 21}  % comma-list items too
\bref{1QS 1:1; 2:5}             % bare item inherits the Qumran shelf -> 1QS 2:5
```

Carry-over is applied **before** Qumran routing, URL/tooltip computation and
rendering, so an inherited bare item links, tooltips and indexes exactly as if
it had been written in full form (the book name is typeset, e.g.
`3:1-6` → `Heb. 3:1-6`). Each `;`-item is still its own link + tooltip. A bare
item with **no** preceding book is unchanged and still fails to parse — it is
genuinely malformed. Inheritance state is per-`\bref` (reset on each call and
on `\brxsetup`); the author's source text is never modified.

```latex
\bref{Gen. 1:1}                 % standard
\bref{1QS 23:1}                 % Qumran -> \qref
\bref{Gen. 1:1; 1QS 23:1; Num 17:12}   % mixed: standard, Qumran, standard
```

### `\qref{…}` — the Qumran command (lives in this package)

`\qref` holds **all** Qumran-specific logic. Given a shelf mark with an optional
reference, it:

1. **Splits** the argument into *shelf mark* + *reference* (e.g. `4Q413 32:1`
   → shelf `4Q413`, ref `32:1`; bare `4Q521` → shelf `4Q521`, no ref) — via
   **xstring** (§8, item 8).
2. **Registers** the shelf mark on the fly if it is not already known
   (idempotent; named texts like `1QS`/`11QTempl` keep their aliases).
3. **Renders** as `\ibibleverse{<shelf>}(<ref>)` (bare: `\ibibleverse{<shelf>}`).
4. **Indexes** it under **Qumran** via the existing `\@bible@verse` hook.
5. **Wraps** the whole thing as its own link + tooltip (§5).

```latex
\qref{4Q413 32:1}   % ->  4Q413 32:1
\qref{1QS 23:1}     % ->  1QS 23:1
\qref{4Q521}        % ->  4Q521
```

`(\bref)` only ever *calls* `\qref` for Qumran items; it contains no Qumran
rendering or registration logic itself.

---

## 4. Architecture

```
\bref{ARG}
  └─ router: split ARG on ";", walk items in reading order
       ├─ standard item ──> \brx@wrapstd
       │     ├─ \brx@compute  -> brx.compute_link (Lua): URL + tooltip
       │     ├─ \pibibleverse / \pibiblechvs / \pibiblevs   (stock pipeline)
       │     └─ \brx@apply    -> {\hypersetup{hidelinks}\pdftooltip{\href{…}{…}}{tip}}
       └─ Qumran item ───> \qref
             ├─ split shelf | ref          (xstring: \IfSubStr + \StrBefore/\StrBehind)
             ├─ \ibibleverse{shelf}(ref)
             │     └─ \@bible@verse hook ──> \brx@qumrantry
             │                                   ├─ register (if unknown)   [GLOBAL]
             │                                   ├─ render
             │                                   └─ index  (28@Qumran)
             └─ \brx@apply  -> same link + tooltip wrapper
```

**Why pre-route instead of hooking the parser?** The stock parser
(`\brp@parse@book`) **truncates digit-letter-digit names** and its numeric-prefix
table mis-maps shelf marks (`4Q17 12:1` → "Numbers 1712:1"). So Qumran items
**bypass the stock parser entirely**; `\qref` emits the already-parsed
`\ibibleverse{…}(…)` form directly.

**The split.** The shelf mark is always the **first word** (`1QS`, `4Q413`,
`11QTempl`, `11Q5`); the reference is the rest. We split on the **first space**
with **xstring** — an `\IfSubStr` presence gate plus `\StrBefore`/`\StrBehind` —
not with a character scan: every hand-rolled space test in plain LaTeX/expl3 is
a dead end (§8, item 7). xstring is already loaded by bibleref and handles
spaces in strings correctly.

**The link/tooltip layer.** Lua computes **data only** (the destination URL and
the tooltip text) and emits `\def\brx@url{…}` / `\def\brx@tip{…}`; all
*rendering* stays in TeX (`\brx@apply`). If the Lua engine is unavailable or an
item fails to parse, `\brx@apply` degrades to plain text — citations never break.

---

## 5. Hyperlinks & tooltips

### Plain-text styling

`hidelinks` (on by default) makes every link look like the surrounding prose.
Because some documents set `colorlinks=true` globally, the wrapper **also**
enforces it locally with a group-scoped, **valueless** key:

```latex
{\hypersetup{hidelinks}\href{<URL>}{<rendered>}}
```

The valueless form (`hidelinks`, not `hidelinks=true`) is what avoids hyperref's
"Unexpected value" warning. Inside that group hyperref suppresses its colour /
border / box operations — verified: zero colour ops in the PDF even with
`colorlinks=true` loaded first.

### Provider URL routing

| Provider | Standard book | Qumran shelf mark |
|---|---|---|
| **`logos`** (default) | `https://ref.ly/<Book><Ch>.<Vs>?translation=<Trans>` | `https://app.logos.com/search?q=<Shelf>+<Ref>` |
| **`biblia`** | `https://biblia.com/bible/<trans-lower>/<Book><Ch>.<Vs>` | → Logos search (Biblia doesn't host DSS) |
| **`biblegateway`** | `https://www.biblegateway.com/passage/?search=<Full>+<Ch>%3A<Vs>&version=<Trans>` | → Logos search (BibleGateway doesn't host DSS) |

Examples (each a clickable link + tooltip):

| Citation | `logos` | `biblia` | `biblegateway` |
|---|---|---|---|
| `Gen 1:1` (ESV) | `ref.ly/Gen1.1?translation=ESV` | `biblia.com/bible/esv/Gen1.1` | `…/passage/?search=Genesis+1%3A1&version=ESV` |
| `John 3:16-17` (NRSV) | `ref.ly/Jn3.16-17?translation=NRSV` | `biblia.com/bible/nrsv/John3.16-17` | `…/search=John+3%3A16-17&version=NRSV` |
| `1 Pet 2:9` (LEB) | `ref.ly/1Pet2.9?translation=LEB` | `biblia.com/bible/leb/1Pet2.9` | `…/search=1+Peter+2%3A9&version=LEB` |
| `1QS 23:1` | `app.logos.com/search?q=1QS+23:1` | *same* | *same* |
| `4Q521` (bare) | `app.logos.com/search?q=4Q521` | *same* | *same* |

Book-name handling by provider: **logos** uses the SBL abbreviation (spaces
removed), with a `John → Jn` override (Logos's own code; `ref.ly` resolves both);
**biblia** uses the book token as written (spaces removed); **biblegateway**
**expands** to the full name and URL-encodes the colon as `%3A`. An unknown
`provider` value is safe: it links to `https://example.com` and the fallback
tooltip says so.

### Tooltip text

`\pdftooltip{\href{…}{…}}{…}` — `\href` is **always** nested inside
`\pdftooltip`. The tooltip is a clean single line:

- **Verse text** → the actual biblical text looked up from the verse source
  (§6), joined verse-by-verse for ranges, e.g. `1 Pet 1:10-12` shows all
  three verses.
- **Length cap** → tooltips longer than 1100 characters are truncated with a
  trailing ` …` (U+2026) so PDF viewers don't choke on huge strings.
- **Not found** → a navigation label, e.g.
  `[Genesis 1:1 (ESV) — Click to open in Logos]` (standard) or
  `[1QS 10:2 — Click to open in Logos]` (Qumran). The `—` is a real em dash
  (U+2014). Hovering is always useful and never fails.

The verse lookup is forgiving:

- **Book-name aliases** — common non-SBL spellings used in real citations
  (`Exo`, `Dtr`, `Eze`, `Eccl`, `2 Chron`, `Ob`, `Lk`, `Mk`, `Psa`, `Tit`,
  …) resolve to the canonical book for the lookup; the link URL keeps the
  token as written (byte-identical to the pre-alias behaviour).
- **Single-chapter books** (`Jude`, `Obadiah`, `Philemon`, `2 John`,
  `3 John`) — a bare number or range is read as a verse of chapter 1:
  `Jude 4` → Jude 1:4, `Jude 6-7` → Jude 1:6-7. Multi-chapter books keep
  chapter semantics (`Exo 7-12` = chapters 7–12; `Esther 15` stays a missing
  chapter and falls back). Bare `1` on a single-chapter book means the whole
  chapter (e.g. `3 John 1` → the whole book), never verse 1:1.
- **Keys** — the cache keys are **full book names** (`"Genesis 1:1"`). Each
  lookup tries the book **as written**, its SBL abbreviation, and its full
  name, with case and punctuation normalised — so `Gen. 1:1`, `gen 1:1` and
  `Genesis 1:1` all resolve to the key `Genesis 1:1`, and `1 Clem. 1:1` would
  match a `1 Clement 1:1` key (the shipped `bible.json` is canonical-only, so
  1 Clement falls back to the navigation label). A **book-only** reference
  (`\bref{Gen}`) tries a book-level cache key (older cache formats kept
  whole-book entries) and otherwise falls back; a **chapter-only** reference
  (`\bref{Gen 1}`) reads the chapter's verses one by one, subject to the
  1100-char tooltip cap.

### Independent links in lists

In `\bref{Gen 1:1; Num 17:12}` each citation is **its own** link and tooltip;
the `;\ ` separator and any `cf.` prefix are plain text outside the link
rectangles.

---

## 6. Offline-first design

- **No network at compile time.** `bibleref-extra.lua` reads the verse source
  once into memory; every lookup is local.
- **Verse source — the engine reads exactly ONE file (first found wins; the
  two files are NOT merged):**
  1. **`bible.json`** (primary; **the only verse source shipped**) — a flat
     JSON object of 31,085 ESV verse texts, key `"<Full Book> Ch:Vs"`, e.g.
     ```json
     {
       "Genesis 1:1": "In the beginning, God created the heavens and the earth.",
       "1 John 5:1":  "Everyone who believes that Jesus is the Messiah has been born of God."
     }
     ```
     Covers all 66 canonical books — with **Song of Songs keyed as
     `Song of Solomon`** (the ESV book title); the Lua engine aliases
     `Song of Solomon` → `Song of Songs` in verse lookups, so `Song 2:10`,
     `Sgs 2:10` and `Song of Songs 2:10` all resolve (verified 2026-11-29).
     Apocrypha and Qumran shelf marks are not included (they fall back to
     the navigation label). Underscore-prefixed
     keys (e.g. a `_meta` object) are tolerated by the flat reader and
     ignored by the engine; the shipped file has none.
  2. **`bibleref-verses.json`** (fallback) — same flat format; read **only**
     when `bible.json` is absent. **Not shipped in the repo** (it was never
     committed) — create it locally (next to the document or in the texmf
     tree) if you want to add Qumran / apocryphal texts by hand.
- **Path resolution (in Lua):** for each file in turn — `kpsewhich` (the
  kpathsea CLI — same search as the `.sty`, current directory first, no
  network), then a plain local file. A project's `bible.json` therefore
  shadows the one shipped with the package; if neither file is found the
  engine still works, with fallback tooltips only.
- **Planned helper (not yet written):** `scripts/fetch_verses.py` — an authoring-time
  utility to pre-populate the cache from a `.tex` file for a chosen translation.
  It would run at authoring time only, **never** during the build (see §9).

---

## 7. The Qumran detection rule

An item is a Qumran shelf mark **iff its first token starts with a digit AND
contains a capital `Q`**. Implemented as two bounded, **non-recursive** `\ifx`
chains (see §8 for why they must stay non-recursive):

- `\brx@testfisd{token}` → true iff the first character is a digit.
- `\brx@testhasq{token}` → true iff the token contains a `Q`.

Both are no-ops once a book is already known, so named texts keep their
registered identities and nothing is double-registered.

---

## 8. Index categories

Categories are registered once; books auto-file and auto-number under them.

| Key      | Sort | Heading                    |
|----------|------|----------------------------|
| `stl`    | 25   | Second Temple Literature   |
| `qumran` | 28   | Qumran                     |
| `cf`     | 40   | Church Fathers             |

These slot between the stock headings owned by `bibleref-sbl`
(OT `10@`, Deuterocanonical `20@`, NT `30@`). Entries land in
`<jobname>-ancient-sources.idx` via **imakeidx** (not `makeindex`).

**Stable numbering.** `\brx@newbook` runs the whole registration inside
`\begingroup\globaldefs=1 … \endgroup` so that the **local** `\def`s made by
`\addbiblebook` (`br@<name>`), `\brpDefineBook` (`brp@bk@<name>`), and
`\biblerefmap` (the sort key) all survive to `\printindex`. This matters because
on-the-fly registration fires *inside* TeX groups (the `\bref` router, the
`\brx@apply` link wrapper, the `\brp@bookname` / `\@bible@verse` hooks); with
local defs the `\@ifundefined{br@<name>}` guard would re-pass and the book would
be **re-filed** (bumping the category counter) on every citation, and the sort
key would be lost. The global scope fixes all three at once — the index is
byte-identical to a pre-links build except for the (unavoidable) `hyperref`
`|hyperxindexformat{\textrm}` marker.

---

## 9. API

### Add a book — one line
```latex
\brx@newbook {canonical} {SBL abbreviation} {aliases,comma,list} {category}
\brx@newbook {1Clem} {1~Clem.} {1Clem,1Clement} {cf}
\brx@newbook {1QS}   {1QS}     {1QS}            {qumran}
```

### Add a category — one line
```latex
\brx@newcategory{key}{sort-number}{Heading}
\brx@newcategory{qumran}{28}{Qumran}
```

Books are numbered automatically in the order added; you never hand-maintain
`\biblerefmap` lines or book numbers.

### Wrap existing citations (authoring time) — `scripts/wrap_brefs.py`

The repo's only script (and, unlike `fetch_verses.py`, **it exists**): finds
unwrapped Bible references in a `.tex` file and wraps them in `\bref{…}`,
merging a run of references into a single `\bref`. Authoring-time only — it
never runs during the build.

```bash
python3 scripts/wrap_brefs.py FILE.tex                 # writes FILE.wrapped.tex
python3 scripts/wrap_brefs.py FILE.tex --inplace       # modify in place
python3 scripts/wrap_brefs.py FILE.tex --dry-run -v    # report only, list each wrap
python3 scripts/wrap_brefs.py DIR/                     # every .tex under DIR
```

Conservative by default: a string is wrapped only when anchored by a known
book token; content already inside `\bref`/`\bref*`/`\qref`/`\label` is never
touched; refs inside a TeX `%` comment or inside the braced argument of any
`\command{…}` (except `\footnote{…}`) are left alone; a bare `ch:vv` with no
book in scope is never wrapped on its own; a book preceded by a numeral
(`4 Ezra`) is not treated as a canonical book.

Optional flags — each *enables* one extra behaviour (all off by default):

- `--wrap-in-comments` — also wrap refs inside `%` comments.
- `--wrap-in-commands` — also wrap refs inside the braced argument of any
  `\command{…}` (refs in `\footnote{…}` are wrappable with or without this
  flag; `\bref`, `\bref*`, `\qref` and `\label` remain protected even with
  this flag).
- `--wrap-orphaned-references` — wrap bookless `ch:vv` refs as
  `\bref*{<book> <ref>}`, inheriting the last book of the current/previous
  paragraph(s); `--orphaned-paragraphs N` sets the lookback.
- `--with-plausibility-check` — reject strings whose bare chapter numbers are
  implausible for the governing book (e.g. `2 Peter … 4:13`); bibleref-parse
  does the real verification, so this gate is opt-in.

#### Orphaned refs: the confirmation flow

`--wrap-orphaned-references` is **not** blind. Book-anchored refs stay fully
automatic; bookless refs (`ch:vv` with an inherited book) are **proposed** and
you decide, so a wrong inheritance never silently becomes a `\bref*` in your
text. Each candidate gets a stable identity (its file + the unwrapped source
line it sits on), checked against a decision log — **`.bref-review.json`**
(`--review-file PATH` to move it) — that remembers:

- `accept` → wrapped automatically on every later run, never re-asked
- `reject` → left bare, never re-proposed
- `correct` → wrapped with the book you typed
- `pending` → still undecided (only ever written in non-interactive mode)

On a **TTY**, new candidates are reviewed in **batches of five**: a table of
the batch — `# | line | ref | proposed book | text` (the text column shows
50 chars before the reference and 20 after) — then each item queried one at
a time, reproducing its own row. Keys:

| Key | Action |
|---|---|
| `a` (or bare Return — the default) | accept the proposed book |
| `r` | reject — leave the ref bare |
| `e` | type a different book, for this item only |
| `A` | accept **all remaining items in the batch** at their proposed books |
| `E` | type one book, applied to **all remaining items in the batch** |
| `s` | skip the rest — stop asking, keep decisions made so far |
| `q` | quit — as `s`, exit status **130** (Ctrl-C does the same) |

Decisions are **applied on the run they are made** — there is no separate
apply step and no re-run is needed. The log is kept (full details: file,
line, ref, proposed book, snippet, decision) for audit and undo; a re-run
applies the remembered decisions and asks only about new candidates.
`--reset-review` discards the log and starts a fresh review.

Related flags:

- `--interactive` / `--no-interactive` — force the prompt on / off (default:
  prompt iff stdin is a TTY; without a TTY, new candidates are just recorded
  as `pending` — CI-safe, no hanged builds).
- `--auto-accept` — legacy blind behaviour: wrap every orphan, no prompts,
  log untouched.
- `--orphaned-paragraphs N` — how many paragraphs back to look for an
  inheritable book (default 1).

Tested: `python3 scripts/test_wrap_brefs.py` (30 tests, all green).

### Populate the verse cache (planned, authoring time)

**Planned, not yet written.** When it lands, `scripts/fetch_verses.py` will scan
a `.tex` file for `\bref{…}`/`\qref{…}`, fetch each passage's text for a chosen
translation from a free/open Bible API, and merge the results into
`bibleref-verses.json`:

```bash
python3 scripts/fetch_verses.py main.tex --translation ESV --out bibleref-verses.json
```

Until then, extend the shipped `bibleref-verses.json` by hand — the build itself
never needs the network.

---

## 10. Constraints & known issues (read before editing)

1. **No recursive `\ifx` self-scans.** A recursive `\ifx#1\relax …` scan trips a
   **LuaTeX 1.24.0 engine bug** ("there is a problem in getting a node, case 3")
   in this build. Keep `\brx@testfisd` / `\brx@testhasq` as **bounded,
   non-recursive** `\ifx` chains.
2. **`\ExplSyntaxOn` drops spaces at read time** (space catcode → ignore). Any
   content the splitter reads must be read in **LaTeX catcodes** (the `m`
   argument of `\bref`/`\qref`, called from the document body). Do not wrap the
   splitter input in an explicit `\ExplSyntaxOn…\ExplSyntaxOff`.
3. **`\ibibleverse{…}(<ref>)` — the `(` must be adjacent** (no space) or
   bibleref's `\new@ifnextchar(` misses it.
4. **Expand the shelf mark to literal characters before it becomes the
   bookname**, or on-the-fly registration silently fails.
5. **`\@ifundefined{br@<name>}`** is the correct idiom to test "is this book
   known?"; do **not** use `\ifdefined\csname br@<name>\endcsname` (it consumes
   the `\csname` primitive and leaks `! Extra \endcsname`).
6. **`l3regex2` is not installed** → the whole regex route is dead. Do not use it.
7. **`\ifcat` space-detection is dead — do not retry.** Three independent
   failures: a 15-parameter `\def` is invalid (TeX caps definitions at 9
   parameters); `\ifcat` with a space operand → `! Incomplete \ifcat`; and TeX
   **skips spaces** when reading single-token parameters, so an unbraced
   `\ifcat#N <space>` scan can never see the space. Same verdict for the older
   attempts: `\seq_set_split` on a space, `\tl_if_head_eq_charcode:nTF`,
   `\ifcat#1 ^^20` on a parameter-held space, and expl3 space-token tests in
   general.
8. **xstring (the split mechanism) — verified from `xstring.tex` (2026-11-22).**
   Already loaded by `bibleref`. **The `Str*` functions ASSIGN a result; the
   result is an optional bracket argument `[<macro>]` — they are NOT
   expandable, never `\edef`-capture them:** `\StrBefore{<string>}{<sub>}{\res}`
   (L718) · `\StrBehind{…}{…}{\res}` (L724) · `\StrPosition{…}{…}{\res}` (L959,
   returns `0` when absent). `\IfSubStr{<string>}{<sub>}{<then>}{<else>}` (L444)
   branches. A space is a first-class, matchable syntax unit. When the delimiter
   is **absent**, `\StrBefore`/`\StrBehind` both return **empty** (not the whole
   string, L410) → gate on `\IfSubStr{<str>}{ }{…}{…}` for bare shelf marks.
   Calling `\StrBefore{str}{ }` **without** brackets prints directly to PDF.
9. **Inline `\directlua{…}` chunks must be pure Lua.** TeX token-converts an
   inline `\directlua` argument, so any stray backslash (a `\csname`, a `\def`,
   a `\fi`) breaks the chunk. That is why the `.sty` carries a **pure-Lua
   bootstrap stub** (no backslashes) that degrades to plain text, and why the
   real engine is loaded from disk with `require("bibleref-extra")`.
10. **`\brx@reinit` must stay one line.** TeX swallows the end-of-line after a
    `\fi` (and even a trailing space before it), which would glue the Lua
    statements together. Keep the `\protected\edef` chunk on a single line with a
    token (comma / closing paren) after every `\fi`.
11. **TeX Live 2026 removed the TeX-side `\kpsewhich`.** Do not try to resolve
    the `.lua` or `.json` path on the TeX side. The engine loads via Lua
    `require` (kpathsea), and the JSON path is resolved **in Lua**
    (`resolve_json_path`: `io.popen("kpsewhich …")`, then a local file, then
    `nil`). The TeX side only carries `\def\brx@jsonpath{}`.
12. **The em-dash escape is `\226\128\148`.** In **Lua**, `\ddd` is a *decimal*
    character code (not octal, as in C/TeX), so `\226\128\148` = bytes `E2 80 94`
    = U+2014 (a valid UTF-8 em dash). The PDF tooltip font is `/TU`, which
    decodes those bytes as UTF-8 before emitting UTF-16BE — so the sequence must
    be *valid* UTF-8. The tempting `\226\200\224` is **wrong**: it is bytes
    `E2 C8 E0`, an *invalid* UTF-8 sequence, and triggers
    "String contains an invalid utf-8 sequence". Use `\226\128\148`; it is
    verified to decode to a real U+2014 in the PDF.
13. **Registration must be `\globaldefs=1` (see §8).** On-the-fly book
    registration fires inside groups; the local `\def`s from `\addbiblebook`,
    `\brpDefineBook`, and `\biblerefmap` are otherwise lost at group end,
    re-filing the book on every citation and losing its index sort key.

---

## 11. Status (2026-11-29)

- **Documented (2026-11-29) — docs audited against code and data:**
  - Fixed the "52 canonical books" figure — `bible.json` actually contains
    **all 66** canonical books (31,085 keys; Song of Songs keyed as
    `Song of Solomon`).
  - Corrected §5/§6: the engine reads **one** JSON file (first found wins, no
    merge); `bibleref-verses.json` is a supported fallback that is **not
    shipped**; cache keys are full book names; chapter-only vs book-only
    references behave as verified (see §5 "Keys").
  - Documented `scripts/wrap_brefs.py` in §9 (previously undocumented).
  - **Known issue found (2026-11-29) — now fixed:** Song of Songs tooltips
    fell back to the navigation label — `bible.json` keys the book as
    `Song of Solomon` while the lookup candidates for `Song` / `Sgs` /
    `Song of Songs` never included that spelling. Fixed in
    `bibleref-extra.lua`: `Sgs` added to the book table and a full-name
    alias `Song of Solomon` → `Song of Songs` tried by verse lookups
    (`FULL_ALIASES`). Verified against the live engine: `Song 2:10`,
    `Sgs 2:10`, `Song of Songs 2:10` and `Song of Solomon 2:10` all return
    verse text; `Gen 1:1` unaffected.
- **Completed & verified (2026-11-27 — tooltips show real verse text):**
  1. **Verse source** — `bible.json` (31,085 ESV verse texts, all 66 canonical
     books, Song of Songs keyed as `Song of Solomon`) is now the primary
     lookup source; `bibleref-verses.json` remains as a compatibility fallback
     (§6).
  2. **Lua 5.5.1 float-concat bug fixed** — `parse_refpart` atom fields are
     `tonumber`-ed and verse keys are built with `("%d"):format`, so verse N no
     longer stringifies as `N.0` and looks up the right text.
  3. **Book-name aliases** — `Exo`, `Dtr`, `Eze`, `Eccl`, `2 Chron`, `Ob`,
     `Lk`, `Mk`, `Psa`, `Tit` resolve to the canonical book for verse lookup;
     `abbr_by_full` is first-wins and list-ordered (deterministic).
  4. **Single-chapter books** — bare numbers on `Jude`/`Obadiah`/`Philemon`/
     `2 John`/`3 John` are read as chapter-1 verses (`Jude 4` → 1:4);
     multi-chapter books keep chapter semantics (`Exo 7-12` = ch. 7–12).
  5. **`book_peter` verified** — 799 tooltips, 771 verse text, 28 fallbacks
     (27 unique: 2 Qumran, 15 apocryphal, 9 out-of-range, 1 malformed — all
     legitimate); the previous 54-unique fallback set shrank by exactly the
     27 alias/single-chapter citations, with zero new fallbacks.
  6. **Regression gates green** — engine harness 70/70; sandbox
     `test-links` (28 links / 26 widgets), `test-split` (idx identical modulo
     `|hyperxindexformat{\textrm}`), `test-carryover` clean,
     `test-barefail` still errors as designed; `book_peter` 0 parse errors,
     2474 links / 799 widgets.
     *(Note, 2026-11-29: the sandboxes named here lived in `/tmp` and are gone;
     `test-links.tex` is the only regression harness committed to the repo,
     and `book_peter` lives outside it, at
     `/home/tommy/Nephos/Writing/book_peter`.)*

- **Completed & verified (2026-11-25/26):**
  1. **Hyperlinks** — every `\bref`/`\qref` item is a clickable `\href`, styled
     as plain text (verified: zero colour/border/box ops with
     `colorlinks=true` loaded first).
  2. **Multi-provider routing** — `logos` (default), `biblia`, `biblegateway`;
     Qumran → Logos search under all three; unknown provider → safe
     `example.com`. All 28 harness URIs verified against spec §3.2.
  3. **Hover tooltips** — 26/26 PDF `/TU` strings decode as valid UTF-16BE;
     cached verse text and all em-dash fallbacks present (real U+2014).
  4. **Offline & deterministic** — 100% local; engine test `0 failure(s)`.
  5. **No regressions** — `test-split.tex` index is byte-identical to the
     pre-links baseline (22/22 entries, on-the-fly books stable at
     `4Q413=03 / 4Q17=04 / 4Q521=05`), except the unavoidable
     `|hyperxindexformat{\textrm}` marker that any `hyperref` load produces.
  6. **`brx.init` takes six parameters** `(provider, translation,
     tooltip_enabled, json_path, links, hidelinks)`; the 4-arg spec form still
     works (`links`/`hidelinks` default on).

- **Done in prior rounds:** shelf/ref split via presence-gated `xstring`;
  `\qref`; the `\bref{s o m}` router (star/opt/cf. handling); modular
  `\brx@newcategory` + `\brx@newbook`; `book_peter/main.tex` deduped.

- **Pending / optional:**
  - `scripts/fetch_verses.py` — the authoring-time cache populator (§9). Not yet
    written; `bible.json` (shipped) already covers the test suite's canonical
    citations — `bibleref-verses.json` was never shipped.

---

## 12. Changelog

- **2026-11-30** — `wrap_brefs.py` rewritten: **confirmation flow for
  orphaned refs**. Book-anchored refs stay fully automatic; bookless
  `ch:vv` refs are proposed (inherited book shown) and decided interactively
  in batches of five — table `# | line | ref | proposed book | text`
  (50 chars before / 20 after the ref), then per-item keys `a` (default on
  bare Return) / `r` / `e` (edit book) / `A` (accept all in batch) / `E`
  (edit book for all in batch) / `s` (skip rest) / `q` (quit, exit 130).
  Decisions persist in `.bref-review.json` (stable per-candidate sha256
  identity; accept / reject / correct / pending) and are applied on the run
  they are made — no separate apply step. New flags: `--review-file`,
  `--reset-review`, `--interactive`, `--no-interactive`, `--auto-accept`
  (legacy blind wrap). Non-TTY/CI-safe: new candidates are recorded
  `pending` instead of hanging on input. Test suite:
  `scripts/test_wrap_brefs.py`, 30 tests, all green.
- **2026-11-29** — Documentation audit: every claim re-checked against the code
  and the shipped `bible.json` (see §11 "Documented"):
  - "52 canonical books" corrected to **66** (§6, §11). Verified: `bible.json`
    has 31,085 keys across all 66 canonical books — it has had 66 since the
    commit that introduced it (eb77f18); the "52" figure was never accurate.
    Song of Songs is keyed `Song of Solomon` (ESV book title).
  - §6 corrected: the engine reads **exactly one** JSON file (first found
    wins — `resolve_json_path` returns a single path; the two files are not
    merged, contrary to the earlier "filled from here" wording).
    `bibleref-verses.json` is a supported fallback but **was never shipped**
    (not in git, not on disk); §6/§9/§11 no longer call it shipped.
  - §5 "Keys" corrected to the actual mechanism: keys are full book names;
    candidates = book as written / SBL abbreviation / full name; book-only
    refs try a book-level key, chapter-only refs read the chapter's verses
    (both behaviours verified against the live engine, incl. `Jude 4` → 1:4,
    `Ob 15` → 1:15, `3 John 1` → whole book, `Esther 15` → fallback).
  - §6 JSON example: `_meta` shown as optional (the shipped file has none;
    the engine tolerates and ignores underscore-prefixed keys).
  - §9: `scripts/wrap_brefs.py` documented for the first time (it is the
    repo's only script; the planned `fetch_verses.py` remains marked planned).
  - **`wrap_brefs.py` behaviour change (2026-11-29, on request):** the script
    is now fully conservative out of the box — TeX comments and the braced
    argument of every command (except `\footnote`) are protected by default.
    Flags now *enable* functionality rather than disable protection:
    `--no-comments` → `--wrap-in-comments`, `--protect-all-commands` →
    `--wrap-in-commands`; `--wrap-orphaned-references` was already an enabling
    flag and is unchanged. Verified: under defaults, refs in `%` comments, in
    `\emph{…}` and in `\begin{epigraph}{…}` are left alone while
    `\footnote{…}` refs are wrapped; the new flags then wrap all three, and
    `\bref`/`\bref*`/`\qref`/`\label` stay protected under every combination.
  - §11: noted that the `/tmp` regression sandboxes (`test-split`,
    `test-carryover`, `test-barefail`, engine harness) no longer exist;
    `test-links.tex` is the only committed harness.
  - **Bug fixed: Song of Songs tooltips** — `bible.json` keys the book under
    its ESV title `Song of Solomon`, but the lookup candidates for `Song` /
    `Sgs` / `Song of Songs` never included that spelling, so every Song of
    Songs tooltip fell back to the navigation label (verified broken against
    the live engine before the fix). Fix in `bibleref-extra.lua`: `Sgs` added
    to the book table (line 131), `Song of Solomon` → `Song of Songs` added
    as a full-name alias (line 132), and a new `FULL_ALIASES` table makes
    verse lookups for the canonical name also try `Song of Solomon`
    (lines 139-141, used at 523 and 644). Verified after the fix: `Song
    2:10`, `Sgs 2:10`, `Song of Songs 2:10` and `Song of Solomon 2:10` all
    return the verse text; `Gen 1:1` unaffected.
- **2026-11-27** — Tooltips show the actual verse text:
  - `bible.json` (31,085 ESV verse texts, all 52 canonical books, 4.6 MB) is
    now the primary verse source; `resolve_json_path` tries it first, then
    `bibleref-verses.json`. Both are read once into an in-memory cache; still
    100% offline.
  - **Lua 5.5.1 fix:** Lua 5.5 stringifies a float `1.0` as `"1.0"` in
    concatenation, so verse N was looked up as N0 (e.g. Gen 1:1 → key
    `genesis1.0:1`). All `parse_refpart` atom fields are now `tonumber`-ed and
    the `verse_text` key is built with `("%d"):format`.
  - **Book-name aliases:** non-SBL spellings found in real citations —
    `Exo`, `Dtr`, `Eze`, `Eccl`, `2 Chron`, `Ob`, `Lk`, `Mk`, `Psa`, `Tit` —
    resolve to the canonical book for verse lookup. `abbr_by_full` is built in
    list order, first-wins, so `Exodus` → canonical `Exod` deterministically
    (no `pairs()`-order dependence); the link URL keeps the token as written
    (byte-identical to pre-alias behaviour).
  - **Single-chapter books:** `brx.single_ch` is derived from `bible.json`
    (books whose maximum chapter number is 1: `Jude`, `Obadiah`, `Philemon`,
    `2 John`, `3 John`). A bare number/range on such a book is read as
    chapter-1 verses: `Jude 4` → 1:4, `Jude 6-7` → 1:6-7, `Ob 15` → Obadiah
    1:15. Bare `1` stays "whole chapter" everywhere (`3 John 1` → whole book).
    Multi-chapter books keep chapter semantics: `Exo 7-12` = chapters 7–12,
    `Esther 15` stays a missing chapter (fallback, not 1:15).
  - Caps: tooltips truncate at 1100 chars + ` …` (U+2026); chapter spans cap
    at 60 chapters × 300 verses.
  - Verified: engine harness 70/70; `book_peter` 799 tooltips → 771 verse
    text, fallbacks 54 → 27 unique (all 27 removed were alias/single-chapter
    citations; the remainder are legitimate: Qumran, apocrypha not in
    `bible.json`, out-of-range refs, one malformed `James 1:22-2`). Sandbox
    gates green: test-links 28/26, test-split idx identical modulo
    `|hyperxindexformat{\textrm}`, test-carryover clean, test-barefail errors
    as designed.
  - **Known follow-up (not fixed):** the URL builder still can't parse `--`
    ranges, comma lists or cross-chapter spans (malformed book URLs);
    ref.ly handles same-book lists, not multi-book. Also `Jude 4`'s tooltip is
    now the verse text while its link stays `ref.ly/Jude4` (links untouched by
    design this round).
- **2026-11-26** — Book carry-over across `;`-items:
  - A bare chapter/verse item (`3:1-6`) now inherits the book or Qumran shelf
    of the nearest preceding item, before routing, link/tooltip computation and
    rendering — so `Heb. 1:1; 3:1-6` links both items and typesets `Heb. 3:1-6`.
    Fixes ~100 `unknown bookname` parse failures in `book_peter` (e.g.
    `1 Cor. 10:1-6; Heb. 1:1; 3:1-6; 1 Peter 1:10-12`).
  - New: `book_of` / `brx.inherit` / `brx.begin_bref` in `bibleref-extra.lua`
    (per-`\bref` book state, reset on re-init); `\brx@inherit` macro in
    `bibleref-extra.sty` (pre-sets `\brx@normitem` to the item as pass-through,
    mirrors the `\brx@compute` reset-then-call idiom); no-op bootstrap stubs.
  - Per-item links + tooltips preserved (18/18 in `test-carryover` sandbox);
    genuinely malformed bare-first items still fail to parse; v1.1 regression
    gates green (test-links 28 links / 26 widgets, test-split idx identical
    modulo `|hyperxindexformat{\textrm}`); `book_peter` compiles clean, 0
    parse errors, 2478 links.
- **2026-11-25** — Hyperlinks & hover tooltips (v1.1):
  - New `bibleref-extra.lua` offline engine: reference parsing, provider URL
    builder (logos / biblia / biblegateway), verse-cache manager, fallback
    tooltips. Emits `\def\brx@url`/`\def\brx@tip` only — all rendering stays in
    TeX.
  - `bibleref-extra.sty` extended: KV options (`provider`, `translation`,
    `tooltip`, `links`, `hidelinks`), `\RequirePackage{hyperref}` +
    `pdfcomment`, per-item link/tooltip wrapper (`\brx@compute` /
    `\brx@apply`), pure-Lua bootstrap stub, `require`-based engine load, one-line
    `\brx@reinit`, runtime `\brxsetup`.
  - **Index-stability fix:** `\brx@newbook` now registers under `\globaldefs=1`
    so `br@<name>` / `brp@bk@<name>` / `\biblerefmap` survive the group — kills
    the on-the-fly re-filing / number drift and the lost sort key (see §8, §10.13).
  - New starter `bibleref-verses.json` + `test-links.tex` harness (cases A–E).
  - Verified: 28 links / 26 widgets, all URIs per spec §3.2, all 26 tooltips
    valid UTF-16BE (real U+2014), zero stray colour ops, and `test-split.tex`
    index byte-identical to baseline.
  - Noted: TeX Live 2026 dropped the TeX-side `\kpsewhich` (engine + JSON now
    resolved in Lua); em-dash escape is `\226\128\148` (valid UTF-8 → `/TU`).
- **2026-11-22 (late afternoon)** — Implemented and proven end-to-end:
  correct xstring bracket-assignment API; `\qref` and `\bref` router added;
  contiguous standard-run grouping + `cf.` handling + `s`/`o` dispatch; harness
  `test-split.tex` compiles clean; `book_peter/main.tex` local `\bref` removed.
- **2026-11-22** — xstring API verified from source (`Str*` assign via optional
  bracket argument; a space is a matchable syntax unit).
- **2026-11-22 (morning)** — Split mechanism settled on **xstring**;
  `\ifcat` space-detection retired as a dead end (§10.7); project doc written;
  `PLAN.md` superseded.
- **2026-11-19** — Modular non-canonical book registration
  (`\brx@newcategory` + `\brx@newbook`); registered 1 Clement (`cf`),
  1 Enoch + 1QS (`stl`), `11QTempl` (`qumran`).
