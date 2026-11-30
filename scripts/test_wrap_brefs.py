#!/usr/bin/env python3
"""Tests for wrap_brefs.py's confirmation flow (orphaned candidates).

Run:  python3 scripts/test_wrap_brefs.py
"""

import importlib.util
import json
import os
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
_SPEC = importlib.util.spec_from_file_location(
    "wrap_brefs", os.path.join(HERE, "wrap_brefs.py"))
wb = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(wb)

# Paragraphs (blank line = paragraph break):
#   p1: anchored "2 Pet 3:3"
#   p2: orphan "3:10"  -> inherits "2 Pet" (earlier paragraph)
#   p3: "WCF 3:1"      -> acronym guard, must NOT be a candidate
#   p4: anchored "Matt. 5:3-5" + orphan "5:16" (same paragraph)
#   p5: "1:18-21" inside \footnote -> footnote text is typeset body copy,
#       so (per the script's design) it IS a candidate, inheriting "Matt".
SAMPLE = (
    "Paul quotes 2 Pet 3:3 on the scoffers.\n"
    "\n"
    "And the day will come as in 3:10, as it says.\n"
    "\n"
    "WCF 3:1 is a different kind of citation.\n"
    "\n"
    "Compare Matt. 5:3-5, and see also 5:16 here.\n"
    "\n"
    "\\footnote{cf. 1:18-21 in the margin.}\n"
)

N_ORPHANS = 3   # 3:10, 5:16, 1:18-21


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.anchored, self.orphans = wb.discover(SAMPLE, wrap_orphaned=True)

    def test_anchored_strings(self):
        self.assertEqual([w["text"] for w in self.anchored],
                         ["2 Pet 3:3", "Matt. 5:3-5"])

    def test_orphan_candidates(self):
        self.assertEqual([o["text"] for o in self.orphans],
                         ["3:10", "5:16", "1:18-21"])

    def test_orphan_inheritance(self):
        self.assertEqual([o["book"] for o in self.orphans],
                         ["2 Pet", "Matt", "Matt"])
        self.assertEqual(self.orphans[0]["inherited_where"],
                         "an earlier paragraph")
        self.assertEqual(self.orphans[1]["inherited_where"], "this paragraph")

    def test_acronym_guard(self):
        self.assertNotIn("3:1", [o["text"] for o in self.orphans])

    def test_footnote_text_is_a_candidate(self):
        self.assertIn("1:18-21", [o["text"] for o in self.orphans])

    def test_id_stable_across_wrapping(self):
        """Wrapping a NEARBY anchored ref must not change an orphan's id."""
        cand = self.orphans[0]
        orig_id = wb._candidate_id("f.tex", SAMPLE, cand["start"], cand["end"])
        wrapped = wb.apply_wraps(SAMPLE, self.anchored)
        _a2, o2 = wb.discover(wrapped, wrap_orphaned=True)
        self.assertEqual([o["text"] for o in o2],
                         ["3:10", "5:16", "1:18-21"])
        c2 = o2[0]
        self.assertEqual(wb._candidate_id("f.tex", wrapped, c2["start"],
                                          c2["end"]), orig_id)

    def test_id_changes_with_context(self):
        cand = self.orphans[0]
        orig_id = wb._candidate_id("f.tex", SAMPLE, cand["start"], cand["end"])
        edited = SAMPLE.replace("as in 3:10, as it says", "as in 3:10 exactly")
        _a, o = wb.discover(edited, wrap_orphaned=True)
        c = [x for x in o if x["text"] == "3:10"][0]
        self.assertNotEqual(wb._candidate_id("f.tex", edited, c["start"],
                                             c["end"]), orig_id)


class ConservativeDefaultTests(unittest.TestCase):
    """Note 1: conservative defaults -- comments and command args are
    protected unless the matching --wrap-in-* flag is passed."""

    def setUp(self):
        # A book, then a ref inside \emph (a command arg), and a ref in a
        # trailing line comment.  All inherit the book "2 Pet".
        self.text = ("See 2 Pet 3:3, and \\emph{3:10} too."
                     " % a note about 4:5\n")

    def _orphans(self, **kw):
        _a, o = wb.discover(self.text, wrap_orphaned=True, **kw)
        return [x["text"] for x in o]

    def test_command_arg_protected_by_default(self):
        # \emph{3:10} is a command arg -> protected by default.
        self.assertNotIn("3:10", self._orphans())

    def test_wrap_in_commands_opens_command_args(self):
        self.assertIn("3:10",
                      self._orphans(protect_all_commands=False))

    def test_comment_protected_by_default(self):
        # 4:5 in a '%' comment -> protected by default.
        self.assertNotIn("4:5", self._orphans())

    def test_wrap_in_comments_opens_comments(self):
        self.assertIn("4:5", self._orphans(protect_comments=False))

    def test_footnote_always_wrappable(self):
        # \footnote is body copy: wrappable even under the conservative
        # default (it is excluded from command-arg protection).
        text = "See 2 Pet 3:3, plus \\footnote{cf. 5:16}.\n"
        _a, o = wb.discover(text, wrap_orphaned=True)
        self.assertIn("5:16", [x["text"] for x in o])


class ReviewFileTests(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "review.json")
            rec = {"id": "abc123", "path": os.path.join(tmp, "x.tex"),
                   "decision": "accept"}
            wb._save_review(p, {(os.path.join(tmp, "x.tex"), "abc123"): rec})
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
            self.assertEqual(data["version"], wb.REVIEW_VERSION)
            self.assertEqual(len(data["candidates"]), 1)
            by_key = wb._load_review(p)
            self.assertIn((os.path.join(tmp, "x.tex"), "abc123"), by_key)
            self.assertEqual(by_key[
                (os.path.join(tmp, "x.tex"), "abc123")]["decision"], "accept")

    def test_load_missing(self):
        self.assertEqual(wb._load_review("/nonexistent/x.json"), {})
        self.assertEqual(wb._load_review(None), {})

    def test_load_garbage(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "review.json")
            with open(p, "w", encoding="utf-8") as f:
                f.write("this is not json {")
            self.assertEqual(wb._load_review(p), {})


class _FlowTests(unittest.TestCase):
    """Full _process_file runs against a temp .tex file."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = self._tmp.name
        self.tex = os.path.join(self.tmp, "doc.tex")
        self.review = os.path.join(self.tmp, ".bref-review.json")
        with open(self.tex, "w", encoding="utf-8") as f:
            f.write(SAMPLE)

    def process(self, *answers, **kw):
        defaults = dict(inplace=True, dry_run=False, verbose=False,
                        review_file=self.review, interactive=True,
                        wrap_orphaned=True)
        defaults.update(kw)
        if answers:
            with mock.patch("builtins.input", side_effect=list(answers)):
                return wb._process_file(self.tex, **defaults)
        return wb._process_file(self.tex, **defaults)

    def content(self):
        with open(self.tex, encoding="utf-8") as f:
            return f.read()

    def log(self):
        with open(self.review, encoding="utf-8") as f:
            return json.load(f)


class InteractiveTests(_FlowTests):
    def test_accept_all(self):
        n, quit_ = self.process("a", "a", "a")
        self.assertFalse(quit_)
        c = self.content()
        self.assertIn(r"\bref{2 Pet 3:3}", c)
        self.assertIn(r"\bref*{2 Pet 3:10}", c)
        self.assertIn(r"\bref*{Matt 5:16}", c)
        self.assertIn(r"\bref*{Matt 1:18-21}", c)
        self.assertEqual(sorted(r["decision"] for r in self.log()["candidates"]),
                         ["accept", "accept", "accept"])

    def test_accept_all_shortcut(self):
        """'A' on the first item accepts the whole batch in one keystroke."""
        n, quit_ = self.process("A")        # accept-all on item 1
        self.assertFalse(quit_)
        c = self.content()
        self.assertIn(r"\bref*{2 Pet 3:10}", c)
        self.assertIn(r"\bref*{Matt 5:16}", c)
        self.assertIn(r"\bref*{Matt 1:18-21}", c)
        self.assertEqual(sorted(r["decision"] for r in self.log()["candidates"]),
                         ["accept", "accept", "accept"])
        # Only ONE prompt was consumed (not one per item).

    def test_default_is_accept_on_empty_answer(self):
        self.process("", "", "")  # bare Enter three times
        c = self.content()
        self.assertIn(r"\bref*{2 Pet 3:10}", c)
        self.assertIn(r"\bref*{Matt 5:16}", c)
        self.assertIn(r"\bref*{Matt 1:18-21}", c)

    def test_reject_persisted(self):
        self.process("r", "r", "r")
        c = self.content()
        self.assertIn(r"\bref{2 Pet 3:3}", c)      # anchored still wrapped
        self.assertNotIn(r"\bref*", c)             # orphans left bare
        # Second run: nothing new to ask, and input must NOT be touched.
        with mock.patch("builtins.input",
                        side_effect=AssertionError("prompted again")):
            self.process(interactive=True)
        self.assertNotIn(r"\bref*", self.content())

    def test_edit_book(self):
        self.process("e", "2 Peter", "a", "a")
        c = self.content()
        self.assertIn(r"\bref*{2 Peter 3:10}", c)   # corrected book used
        self.assertIn(r"\bref*{Matt 5:16}", c)
        self.assertIn(r"\bref*{Matt 1:18-21}", c)
        recs = self.log()["candidates"]
        corrected = [r for r in recs if r["refText"] == "3:10"][0]
        self.assertEqual(corrected["decision"], "correct")
        self.assertEqual(corrected["correctedBook"], "2 Peter")

    def test_edit_book_all_shortcut(self):
        """'E' on the first item corrects the whole batch in one keystroke."""
        self.process("E", "Exo")
        c = self.content()
        self.assertIn(r"\bref*{Exo 3:10}", c)
        self.assertIn(r"\bref*{Exo 5:16}", c)
        self.assertIn(r"\bref*{Exo 1:18-21}", c)
        recs = self.log()["candidates"]
        self.assertEqual(sorted(r["decision"] for r in recs),
                         ["correct", "correct", "correct"])
        self.assertTrue(all(r["correctedBook"] == "Exo" for r in recs))

    def test_edit_book_all_cancel(self):
        """'cancel' in the 'E' prompt falls back to the main question."""
        self.process("E", "cancel", "r", "a", "a")
        c = self.content()
        self.assertIn("3:10", c)                             # still bare
        self.assertNotIn(r"\bref*{2 Pet 3:10}", c)           # rejected
        self.assertIn(r"\bref*{Matt 5:16}", c)

    def test_edit_book_invalid_then_cancel(self):
        self.process("e", "Narnia", "cancel", "r", "a", "a")
        c = self.content()
        self.assertIn("3:10", c)                             # still bare
        self.assertNotIn(r"\bref*{2 Pet 3:10}", c)           # rejected
        self.assertIn(r"\bref*{Matt 5:16}", c)

    def test_skip_rest(self):
        self.process("a", "s")
        c = self.content()
        self.assertIn(r"\bref*{2 Pet 3:10}", c)              # accepted
        self.assertNotIn(r"\bref*{Matt 5:16}", c)            # skipped
        self.assertNotIn(r"\bref*{Matt 1:18-21}", c)         # skipped
        decisions = sorted(r["decision"] for r in self.log()["candidates"])
        self.assertEqual(decisions, ["accept", "pending", "pending"])

    def test_quit_writes_nothing(self):
        n, quit_ = self.process("q")
        self.assertTrue(quit_)
        self.assertEqual(self.content(), SAMPLE)       # file untouched
        # ...but the pending records survived
        self.assertEqual(
            sorted(r["decision"] for r in self.log()["candidates"]),
            ["pending", "pending", "pending"])

    def test_second_run_never_prompts(self):
        """Idempotency: after an accept run, the refs are wrapped, so the
        second run finds nothing new and never touches input."""
        self.process("a", "a", "a")
        with mock.patch("builtins.input",
                        side_effect=AssertionError("prompted again")):
            n, quit_ = self.process(interactive=True)
        self.assertEqual(n, 0)
        self.assertFalse(quit_)


class ModeTests(_FlowTests):
    def test_auto_accept_legacy(self):
        n, quit_ = self.process(auto_accept=True)
        c = self.content()
        self.assertIn(r"\bref*{2 Pet 3:10}", c)
        self.assertIn(r"\bref*{Matt 5:16}", c)
        self.assertIn(r"\bref*{Matt 1:18-21}", c)
        self.assertFalse(os.path.exists(self.review))   # log untouched

    def test_no_interactive_records_pending(self):
        n, quit_ = self.process(interactive=False)
        c = self.content()
        self.assertIn(r"\bref{2 Pet 3:3}", c)           # anchored still goes in
        self.assertNotIn(r"\bref*", c)                  # orphans pending
        self.assertEqual(
            sorted(r["decision"] for r in self.log()["candidates"]),
            ["pending", "pending", "pending"])

    def test_pending_then_accept_via_log(self):
        """Non-interactive pending -> user edits the log -> re-run applies."""
        self.process(interactive=False)
        data = self.log()
        self.assertEqual(len(data["candidates"]), N_ORPHANS)
        for r in data["candidates"]:
            r["decision"] = "accept"
            r["decidedBy"] = "user"
            r["updatedAt"] = "2026-11-29T00:00:00+00:00"
        with open(self.review, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        with mock.patch("builtins.input",
                        side_effect=AssertionError("prompted")):
            self.process(interactive=False)
        c = self.content()
        self.assertIn(r"\bref*{2 Pet 3:10}", c)
        self.assertIn(r"\bref*{Matt 5:16}", c)
        self.assertIn(r"\bref*{Matt 1:18-21}", c)

    def test_dry_run_changes_nothing(self):
        n, quit_ = self.process(interactive=False, dry_run=True)
        self.assertEqual(self.content(), SAMPLE)
        self.assertFalse(os.path.exists(self.review))


if __name__ == "__main__":
    unittest.main(verbosity=2)
