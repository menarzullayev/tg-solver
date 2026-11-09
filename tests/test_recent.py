"""The 'recent solutions' block under group answers (owner decision of 2026-11-09): message ids as links
where links survive the group's guard bot, the #yechimlar hashtag everywhere."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tgsolver import recent
from tgsolver.disclosure import NOTES
from tgsolver.service import Service
from tgsolver.store import Store

ROOT = Path(__file__).resolve().parent.parent
ANSWER = "# 30-misol\n\n**Shart.** ...\n\n## Javob\n\n$A_1B_1=14$ — **C** javob.\n\n> " + NOTES["uz"]


class PickTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.st = Store(Path(tmp.name) / "s.db")
        self.addCleanup(self.st.db.close)

    def answer(self, first, target, title, reply_to=None):
        self.st.add("g", {"id": target, "sender": "A [id=5]", "date": "2026-11-09T10:00:00+00:00", "text": "?",
                          **({"reply_to": reply_to} if reply_to else {})}, 9, status="done")
        self.st.record_sent("g", [first, first + 1], "reply", "g", target, [target], f"# {title}\n\n## Javob\n\n1")

    def test_one_line_per_problem_newest_first(self):
        self.answer(100, 10, "a+b+c ning eng katta qiymati")
        self.answer(102, 11, "a+b+c ning eng katta qiymati")       # the same problem from its text message
        self.answer(104, 12, "Xato bor", reply_to=101)               # a dispute of our answer 100: a re-check
        self.answer(106, 13, "30-misol")
        self.st.record_sent("g", [108], "reply", "g", 14, [14], "Chizma: 30-misol")
        self.assertEqual(recent.pick(self.st, "g"), [106, 102])

    def test_at_most_five(self):
        for k in range(8):
            self.answer(200 + 2 * k, 20 + k, f"{k}-misol")
        self.assertEqual(len(recent.pick(self.st, "g")), 5)


class TextTest(unittest.TestCase):
    CFG = {"links_ok": ["safe"]}

    def test_the_answer_line_is_plain_text(self):
        self.assertEqual(recent.answer_line(ANSWER), "A₁B₁=14 — C javob.")
        self.assertEqual(recent.plain(r"$x^2=\frac{1}{4}\cdot\sqrt{3}$"), "x²=1/4·√3")
        # TVfizika_group 211275 came out as "_min≈59^° (bunda tg =1/2_s=5/3)"
        self.assertEqual(recent.plain(r"$\theta_{min}\approx59^\circ$ (bunda $\mathrm{tg}\,\theta=\frac{1}{2\mu_s}=\frac{5}{3}$)"),
                         "θmin≈59° (bunda tg θ=1/2μs=5/3)")
        self.assertEqual(recent.plain(r"$\left(1-\frac{1}{2}\right)\le 3$"), "(1-1/2)≤ 3")   # \le is not \left
        self.assertEqual(recent.plain(r"$\int_0^1 x\,dx$, $x\in\mathbb{R}$"), "∫₀¹ x dx, x∈ℝ")
        self.assertEqual(recent.plain(r"$x^{n+1}$"), "x^(n+1)")

    def test_links_only_where_they_survive(self):
        self.assertIn("[2746234](https://t.me/safe/2746234)", recent.rich_block(self.CFG, "safe", [2746234]))
        guarded = recent.rich_block(self.CFG, "guarded", [2746234])
        self.assertNotIn("t.me", guarded)
        self.assertIn("#yechimlar", guarded)

    def test_the_block_goes_before_the_ai_note(self):
        out = recent.with_block(ANSWER, recent.rich_block(self.CFG, "safe", [5]))
        self.assertLess(out.index("<details>"), out.index(NOTES["uz"]))
        self.assertTrue(out.rstrip().endswith(NOTES["uz"]))

    def test_the_caption_has_answer_block_and_note_within_1024(self):
        cap = recent.caption(self.CFG, "safe", ANSWER, [1014643, 1014615], NOTES["uz"])
        self.assertTrue(cap.startswith("30-misol — javob: A₁B₁=14 — C javob."))
        self.assertIn("1014643 — https://t.me/safe/1014643", cap)
        self.assertTrue(cap.endswith(NOTES["uz"]))
        long = recent.caption(self.CFG, "safe", ANSWER.replace("30-misol", "x" * 2000), list(range(5)), NOTES["uz"])
        self.assertLessEqual(len(long), 1024)
        self.assertIn(NOTES["uz"], long)


class SendTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        cfg.update(data_dir=tmp.name, mirror=[], handwrite=False, chats=["safe", "guarded"],
                   links_ok=["safe"], pages_only=["guarded"])
        self.svc = Service(cfg)
        self.addCleanup(self.svc.store.db.close)
        self.calls = []
        self.svc.post = lambda chat, tool, args, **k: self.calls.append((tool, args)) or "Album sent to chat."
        self.svc.send = lambda chat, text, **k: self.calls.append(("rich", {"chat_id": chat, "text": text})) or [1]
        self.svc.rt.chats.update({"safe": {"live": True}, "guarded": {"live": True}})

    def test_a_rich_group_answer_ends_with_the_block_and_the_note(self):
        self.svc.send_answer("safe", ANSWER, reply_to=7)
        text = self.calls[-1][1]["text"]
        self.assertIn("#yechimlar", text)
        self.assertTrue(text.rstrip().endswith(NOTES["uz"]))

    def test_a_page_only_group_gets_the_caption(self):
        with mock.patch.object(self.svc, "handwritten_pages", return_value=[Path("p1.png"), Path("p2.png")]), \
                mock.patch.object(self.svc.tg, "call", return_value={"results": []}, create=True):
            self.svc.send_answer("guarded", ANSWER, reply_to=7)
        album = [a for t, a in self.calls if t == "send_album"][0]
        self.assertTrue(album["caption"].startswith("30-misol — javob:"))
        self.assertIn("#yechimlar", album["caption"])
        self.assertNotIn("t.me", album["caption"])

    def test_drafts_get_no_block(self):
        self.svc.send_answer("me", ANSWER, reply_to=7)
        self.assertNotIn("#yechimlar", self.calls[-1][1]["text"])


if __name__ == "__main__":
    unittest.main()
