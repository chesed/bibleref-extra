# PLANS.md — bibleref-extra

Pending-work ledger: suggestions, known gaps, follow-ups.
Precedence (per `AGENT_INSTRUCTIONS.md`): **Code > README.md > PLANS.md**.
If this file disagrees with the code, the code wins and this file gets fixed.

## State (2026-11-30)

- **S7 decision made (2026-11-30): the rewrite is adopted.** `wrap_brefs.py`
  (confirmation flow for orphaned refs) + `scripts/test_wrap_brefs.py`
  (30 tests, all green) + README §9/§12 entries + `.gitignore` additions
  (`.bref-review.json`, neovim/vim state) are staged for the commit.
- Earlier state (2026-11-29): staged 8 files — Song of Songs lookup fix
  (`bibleref-extra.lua`), `wrap_brefs.py` conservative defaults +
  enabling-flag renames, README audit + changelog, `test-links.tex` header
  cleanup, `.gitignore`, `AGENT_INSTRUCTIONS.md` newly tracked,
  `README.md.bak` → `README.md`.
- Everything verified: `luac -p`, `py_compile`, live engine lookups
  (`Song`/`Sgs`/`Song of Songs`/`Song of Solomon` 2:10 resolve; `Gen 1:1`
  untouched), `wrap_brefs` dry-run regression (defaults, all flags, old flag
  names rejected), `test_wrap_brefs.py` 30/30, live interactive demos of
  batch table + `A`/`E` shortcuts + bare-Return default.

## Suggestions

### S1 — Commit a test harness (recommended)
The only regression coverage today is the manual `test-links.tex` compile.
Two small committed harnesses would lock this session's fixes in:

- `tests/lookup_test.lua` — stub `tex`, `loadfile` `bibleref-extra.lua`,
  `brx.init("logos","ESV",true, <repo>/bible.json, true, true)`, then assert:
  `Song 2:10`, `Sgs 2:10`, `Song of Songs 2:10`, `Song of Solomon 2:10`
  all return verse text; `Gen 1:1` and `Psa 23:1` resolve; a nonsense ref
  falls back to the label. Run with system `lua` (5.5.1, zero deps):
  `lua tests/lookup_test.lua`.
- `tests/wrap_brefs_test.py` — ship the fixture currently living at
  `/tmp/opencode/wrapt/sample.tex` into the repo and assert: defaults wrap
  only plain + `\footnote` refs (leave `%` comment, `\emph{…}`,
  `\begin{epigraph}{…}` alone); the three enabling flags wrap all 7;
  `\bref`/`\bref*`/`\qref`/`\label` contents stay untouched under every
  flag combination; old flag names exit non-zero.

### S2 — Version header in `bibleref-extra.sty`
The `.sty` carries no version marker at all. Add one
(`%% v1.2 — 2026-11-29: Song of Songs alias fix; wrap_brefs.py conservative
defaults + enabling flags`), and bump it with every change worth noting.
Costs one line, ends the guesswork.

### S3 — Normalise Song of Songs keying in `bible.json` (optional, larger)
The alias fix works, but the root mismatch remains: `bible.json` keys the
book under the ESV title `Song of Solomon` while the engine's canonical
name is `Song of Songs`. A one-off key rename in `bible.json` (66 books,
31,085 keys — trivially scriptable) would let `FULL_ALIASES` be dropped and
make every book key equal its canonical name. Low urgency: the alias is in
place and tested. Do it (if at all) together with S1, so the harness catches
any keying regression.

### S4 — `fetch_verses.py` is still "planned"
README §9/§11 mark it planned, not yet written (confirmed: not on disk
anywhere). Decision needed: implement it (the §9 spec at lines 404-410 is
ready to build from) or drop the promise. Without it the ESV cache can
never be refreshed, re-keyed (S3) or ported.

### S5 — Rebuild `book_peter` end-to-end
The Song of Songs fix is verified against the bare engine. The last mile is
a full `lualatex` pass of the real document
(`/home/tommy/Nephos/Writing/book_peter`) and a qpdf check that a Song of
Songs item's `/Widget` annotation now carries the verse text as `/TU`.

### ~~S7 — Decide on the 2026-11-30 `wrap_brefs.py` rewrite (blocking)~~ — **RESOLVED 2026-11-30**
**Decision: adopt the rewrite.** All follow-through done: both script files
staged (test suite now 30 tests, all green — 27 + `A`/`E` batch-shortcut
tests), README §9 gained the confirmation-flow subsection + the five new
flags, README §12 changelog entry added, `.gitignore` extended with
`.bref-review.json` and editor-state patterns. Committed. (Was: see
Review pass, findings D/E/F.)

### S6 — Deprecated flag aliases (optional)
The old flag names (`--no-comments`, `--protect-all-commands`) now
hard-error. If any muscle-memory or external script uses them, a
deprecation warning for one release is cheap; if not, keep the hard error —
it is the honest failure mode.

## Review pass (local, 2026-11-30)

_The `@reviewer` subagent was launched 2026-11-29 and died after ~3.5 h on a
provider error ("gemini-3.8-flash high demand") — it had completed no report.
The review was finished locally against the staged diff plus the then-current
files. Findings:_

- **A — Lua alias chain: clean.** All four Song-of-Songs spellings
  (`Song`, `Sgs`, `Song of Songs`, `Song of Solomon`) converge on the
  `Song of Solomon` cache key via the three candidates + `FULL_ALIASES`
  (consulted at L523-524, verse path, and L644-645, book-only path — both
  changelog line numbers accurate). Table build is deterministic
  (ipairs, first-wins, L150-158).
- **B — Systematic keying check: clean.** Compared all 66 `bible.json`
  books against the reachable candidate set (book tables + ALIASES +
  FULL_ALIASES, pure-Python re-implementation of `verse_text`'s candidate
  logic). **Song of Songs was the only cache keying mismatch** — the
  bug was not a class. Inverse: Tobit, Judith, Wisdom, Sirach, Baruch,
  1/2 Maccabees (deuterocanonical) and 1/2 Clement, 1 Enoch, Jubilees
  (EXTRA) have no ESV cache entries — by design (ESV = 66 canonical
  books); their tooltips use the navigation-label fallback and the links
  still work. If pseudepigraphal *tooltips* are ever wanted, that is the
  job for the still-unwritten `fetch_verses.py` (S4).
- **C — wrap_brefs.py: healthy — but see D/F.** The worktree version
  (rewritten 2026-11-30 08:27, 658 → 1091 lines) is a strict superset of
  the staged snapshot: same conservative defaults and enabling flags,
  plus a **confirmation flow for orphaned candidates** (decision log
  `.bref-review.json` with stable per-candidate sha256 identity,
  interactive a/r/e/s/q prompts, `--review-file`, `--reset-review`,
  `--interactive`, `--no-interactive`, `--auto-accept` for legacy
  behaviour, exit 130 on quit/interrupt). The old docstring's `\textit`
  protection gap is now documented. Imports correct.
  **`scripts/test_wrap_brefs.py` (new, untracked): 27 tests, all pass
  (0.012 s).**
- **D — README gap — RESOLVED 2026-11-30.** §9 now carries a
  "Orphaned refs: the confirmation flow" subsection (batch-of-five table,
  key table, decision-log semantics, `--review-file` / `--reset-review` /
  `--interactive` / `--no-interactive` / `--auto-accept`), and §12 has the
  changelog entry.
- **E — .gitignore gaps — RESOLVED 2026-11-30.** Added `.bref-review.json`
  and editor-state patterns (`.sw*`, `.swap/`, `*~`).
- **F — Git state — RESOLVED 2026-11-30.** The new `wrap_brefs.py`
  (confirmation flow) and `scripts/test_wrap_brefs.py` are staged together
  with the earlier batch and committed.

**Verdict (historical): the staged tree was safe to commit as-is** (A/B
clean, old script self-consistent). The open question — whether the
morning's rewrite goes in too — was settled **in favour of adopting it**
on 2026-11-30, with the README/.gitignore follow-through above.

## Done (archive)

- **2026-11-30** — `wrap_brefs.py` rewrite adopted and committed:
  confirmation flow for orphaned refs (batch-of-five review table,
  `a`/`r`/`e`/`A`/`E`/`s`/`q` keys, bare Return = accept, decisions
  persisted in `.bref-review.json` and applied on the run they are made;
  `--review-file`, `--reset-review`, `--interactive`, `--no-interactive`,
  `--auto-accept`; exit 130 on quit). `scripts/test_wrap_brefs.py`: 30
  tests, all green. README §9 + §12 documented; `.gitignore` gained
  `.bref-review.json` + editor-state patterns. (Resolves S7, findings
  D/E/F.)
- **2026-11-29** — Doc audit: 66 books (not 52); one-JSON-file read, no
  merge; `bible.json` keys are full book names; `wrap_brefs.py` documented;
  dead `/tmp` sandbox references removed (README §5/§6/§9/§11/§12).
- **2026-11-29** — Song of Songs tooltip fix: `bibleref-extra.lua`
  ALIASES L131-132, `FULL_ALIASES` L139-141, consulted at L523 and L644.
  Verified live.
- **2026-11-29** — `wrap_brefs.py`: conservative defaults (comments
  protected, orphans untouched, all `\command{…}` args protected except
  `\footnote`); flags now uniformly enabling: `--no-comments` →
  `--wrap-in-comments`, `--protect-all-commands` → `--wrap-in-commands`.
- **2026-11-29** — `test-links.tex` header de-staled; `.gitignore` added;
  `AGENT_INSTRUCTIONS.md` tracked; `.pyc` + compiled PDF untracked;
  `README.md.bak` → `README.md` (renamed + edited).
