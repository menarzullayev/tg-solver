import tempfile
import unittest
from pathlib import Path

from tgsolver.lint import lint, split_message, visible_len
from tgsolver.store import Store, parse_sender

ROOT = Path(__file__).resolve().parent.parent
APPROVED = (ROOT / "tests" / "approved_mobile.md").read_text(encoding="utf-8")
REJECTED = (ROOT / "tests" / "rejected_wide.md").read_text(encoding="utf-8")


class LintTest(unittest.TestCase):
    def test_approved_phone_message_passes(self):
        self.assertEqual(lint(APPROVED), [])

    def test_message_that_scrolled_on_phone_fails(self):
        problems = " | ".join(lint(REJECTED))
        self.assertIn("table row", problems)
        self.assertIn("more than one matrix", problems)
        self.assertIn("formula wider", problems)

    def test_each_rule_fires_alone(self):
        self.assertTrue(lint("| a | b |\n|---|---|"))
        self.assertTrue(lint(r"$$\begin{vmatrix}1&2\\3&4\end{vmatrix}+\begin{vmatrix}1&2\\3&4\end{vmatrix}$$"))
        self.assertTrue(lint("$$" + "+".join(["12"] * 14) + "$$"))
        self.assertTrue(lint(r"$$\begin{pmatrix}1&2&3&4&5\end{pmatrix}$$"))
        self.assertTrue(lint("$$a=1\n+2$$"))
        self.assertTrue(lint("```\n" + "x" * 60 + "\n```"))
        self.assertTrue(lint(r"$$\Delta=a_{11}A_{11}+a_{12}A_{12}=\begin{vmatrix}1&2\\3&4\end{vmatrix}$$"))

    def test_short_things_pass(self):
        self.assertEqual(lint("Oddiy matn, juda uzun bo'lsa ham o'raladi. " * 10), [])
        self.assertEqual(lint(r"$$M_{41}=\begin{vmatrix}2&4&1\\3&0&6\\2&1&4\end{vmatrix}$$"), [])
        self.assertEqual(lint("$$=0+48+3-0-12-48=-9$$"), [])

    def test_visible_len_ignores_markup(self):
        self.assertEqual(visible_len(r"\Delta=a_{41}A_{41}"), len("x=a41A41"))

    def test_split_keeps_parts_under_limit(self):
        text = "\n\n".join(["p" * 500] * 20)
        parts = split_message(text, 1200)
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(len(p) <= 1200 for p in parts))
        self.assertEqual("\n\n".join(parts), text)


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.s = Store(Path(self.dir.name) / "t.db")

    def tearDown(self):
        self.s.db.close()
        self.dir.cleanup()

    def msg(self, i, sender, ts, **kw):
        from datetime import datetime, timezone
        d = datetime.fromtimestamp(ts, timezone.utc).isoformat()
        return {"id": i, "sender": sender, "date": d, "text": kw.pop("text", "[empty]"), **kw}

    def test_parse_sender(self):
        self.assertEqual(parse_sender("Ali Valiyev (@ali) [id=42]"), (42, "Ali Valiyev (@ali)"))
        self.assertEqual(parse_sender("SAIDABROR"), (0, "SAIDABROR"))

    def test_batch_waits_until_sender_is_quiet(self):
        self.s.add("g", self.msg(1, "A [id=5]", 1000, text="salom"), my_id=9)
        self.s.add("g", self.msg(2, "A [id=5]", 1030, media="photo"), my_id=9)
        self.assertEqual(self.s.ready_batches(45, now=1060), [])          # still typing
        batches = self.s.ready_batches(45, now=1080)
        self.assertEqual([[r["id"] for r in b] for b in batches], [[1, 2]])

    def test_senders_are_batched_separately_and_own_messages_never(self):
        self.s.add("g", self.msg(1, "A [id=5]", 1000), my_id=9)
        self.s.add("g", self.msg(2, "B [id=6]", 1001), my_id=9)
        self.s.add("g", self.msg(3, "Me [id=9]", 1002), my_id=9)
        batches = self.s.ready_batches(10, now=2000)
        self.assertEqual(sorted(b[0]["sender_id"] for b in batches), [5, 6])

    def test_finished_messages_are_not_processed_twice(self):
        self.s.add("g", self.msg(1, "A [id=5]", 1000), my_id=9)
        self.assertFalse(self.s.add("g", self.msg(1, "A [id=5]", 1000), my_id=9))
        self.s.finish("g", 5, [1], "replied")
        self.assertEqual(self.s.ready_batches(10, now=2000), [])

    def test_request_already_answered_by_owner_is_detected(self):
        self.s.add("g", self.msg(1, "A [id=5]", 1000), my_id=9)
        self.assertFalse(self.s.answered_by_me("g", [1]))
        self.s.add("g", self.msg(2, "Me [id=9]", 1005, reply_to=1), my_id=9)
        self.assertTrue(self.s.answered_by_me("g", [1]))


if __name__ == "__main__":
    unittest.main()
