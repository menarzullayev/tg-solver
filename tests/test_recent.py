"""The 'recent solutions' block under group answers (owner decision of 2026-11-09): message ids as links
where links survive the group's guard bot, the #yechimlar hashtag everywhere."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tgsolver.modules.storage.infrastructure.store import Store
from tgsolver.modules.telegram.domain import recent_format
from tgsolver.modules.telegram.domain.disclosure import NOTES, REACTION_ASK
from tgsolver.modules.telegram.infrastructure import recent
from tgsolver.service import Service

ROOT = Path(__file__).resolve().parent.parent
ANSWER = (
    "# 30-misol\n\n**Shart.** ...\n\n## Javob\n\n$A_1B_1=14$ — **C** javob.\n\n> " + NOTES["uz"]
)


class PickTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.st = Store(Path(tmp.name) / "s.db")
        self.addCleanup(self.st.db.close)

    def answer(self, first, target, title, reply_to=None):
        self.st.add(
            "g",
            {
                "id": target,
                "sender": "A [id=5]",
                "date": "2026-11-09T10:00:00+00:00",
                "text": "?",
                **({"reply_to": reply_to} if reply_to else {}),
            },
            9,
            status="done",
        )
        self.st.record_sent(
            "g", [first, first + 1], "reply", "g", target, [target], f"# {title}\n\n## Javob\n\n1"
        )

    def test_one_line_per_problem_newest_first(self):
        self.answer(100, 10, "a+b+c ning eng katta qiymati")
        self.answer(
            102, 11, "a+b+c ning eng katta qiymati"
        )  # the same problem from its text message
        self.answer(104, 12, "Xato bor", reply_to=101)  # a dispute of our answer 100: a re-check
        self.answer(106, 13, "30-misol")
        self.st.record_sent("g", [108], "reply", "g", 14, [14], "Chizma: 30-misol")
        self.assertEqual(
            recent.pick(self.st, "g"), [(106, "30-misol"), (102, "a+b+c ning eng katta qiymati")]
        )

    def test_at_most_five(self):
        for k in range(8):
            self.answer(200 + 2 * k, 20 + k, f"{k}-misol")
        self.assertEqual(len(recent.pick(self.st, "g")), 5)


class TextTest(unittest.TestCase):
    CFG = {"links_ok": ["safe"]}

    def test_the_answer_line_is_plain_text(self):
        self.assertEqual(recent.answer_line(ANSWER), "A₁B₁=14 — C javob.")
        self.assertEqual(recent_format.plain(r"$x^2=\frac{1}{4}\cdot\sqrt{3}$"), "x²=1/4·√3")
        # TVfizika_group 211275 came out as "_min≈59^° (bunda tg =1/2_s=5/3)"
        self.assertEqual(
            recent_format.plain(
                r"$\theta_{min}\approx59^\circ$ (bunda $\mathrm{tg}\,\theta=\frac{1}{2\mu_s}=\frac{5}{3}$)"
            ),
            "θmin≈59° (bunda tg θ=1/2μs=5/3)",
        )
        self.assertEqual(
            recent_format.plain(r"$\left(1-\frac{1}{2}\right)\le 3$"), "(1-1/2)≤ 3"
        )  # \le is not \left
        self.assertEqual(
            recent_format.plain(r"$\int_0^1 x\,dx$, $x\in\mathbb{R}$"), "∫₀¹ x dx, x∈ℝ"
        )
        self.assertEqual(recent_format.plain(r"$x^{n+1}$"), "x^(n+1)")

    ITEMS = [
        (211282, "Devorga tiralgan narvon"),
        (2746234, "A=(1; 15] to'plamning bog'lanishliligi"),
    ]

    def test_the_topic_is_a_hidden_link(self):
        # owner decision of 2026-11-09: no bare URL in sight, the topic itself opens the answer
        block = recent.rich_block(self.CFG, "safe", self.ITEMS)
        self.assertIn("• [Devorga tiralgan narvon](https://t.me/safe/211282)", block)
        self.assertIn(
            "• [A=(1; 15］ to'plamning bog'lanishliligi](https://t.me/safe/2746234)", block
        )  # "]" kept the link whole
        self.assertNotIn("— https://", block)
        cap = recent.caption_block(self.CFG, "safe", self.ITEMS)
        self.assertIn("• [Devorga tiralgan narvon](https://t.me/safe/211282)", cap)

    def test_links_only_where_they_survive(self):
        guarded = recent.rich_block(self.CFG, "guarded", self.ITEMS)
        self.assertNotIn("t.me", guarded)
        self.assertIn("• Devorga tiralgan narvon", guarded)
        self.assertIn("#yechimlar", guarded)

    def test_long_topics_are_shortened(self):
        self.assertLessEqual(len(recent_format.short("x" * 200)), recent_format.TITLE_CHARS)
        self.assertLessEqual(len(recent_format.SUMMARY), 32)

    def test_the_block_goes_before_the_ai_note(self):
        out = recent.with_block(ANSWER, recent.rich_block(self.CFG, "safe", self.ITEMS))
        self.assertLess(out.index("<details>"), out.index(NOTES["uz"]))
        self.assertTrue(out.rstrip().endswith(NOTES["uz"]))

    def test_the_caption_has_answer_block_and_note_within_1024(self):
        cap = recent.caption(self.CFG, "safe", ANSWER, self.ITEMS, NOTES["uz"])
        self.assertTrue(
            cap.startswith("**30-misol**\nJavob: A₁B₁=14 — C javob.")
        )  # bold title, answer below
        self.assertIn("[Devorga tiralgan narvon](https://t.me/safe/211282)", cap)
        self.assertTrue(cap.endswith(NOTES["uz"]))
        long = recent.caption(
            self.CFG,
            "safe",
            ANSWER.replace("30-misol", "x" * 2000),
            [(k, f"{k}-mavzu") for k in range(5)],
            NOTES["uz"],
        )
        self.assertLessEqual(len(long), 1024)
        self.assertIn(NOTES["uz"], long)


class SendTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        cfg.update(
            data_dir=tmp.name,
            mirror=[],
            handwrite=False,
            chats=["safe", "guarded"],
            links_ok=["safe"],
            pages_only=["guarded"],
            reaction_ask=True,
        )  # DECISION-014: off by default
        self.svc = Service(cfg)
        self.addCleanup(self.svc.store.db.close)
        self.calls = []
        self.svc.post = lambda chat, tool, args, **k: (
            self.calls.append((tool, args)) or "Album sent to chat."
        )
        self.svc.send = lambda chat, text, **k: (
            self.calls.append(("rich", {"chat_id": chat, "text": text})) or [1]
        )
        self.svc.rt.chats.update({"safe": {"live": True}, "guarded": {"live": True}})

    def test_a_rich_group_answer_ends_with_the_block_and_the_note(self):
        self.svc.send_answer("safe", ANSWER, reply_to=7)
        text = self.calls[-1][1]["text"]
        self.assertIn("#yechimlar", text)
        # the block sits before the note, the reaction ask (DECISION-010) after it
        self.assertTrue(text.rstrip().endswith(NOTES["uz"] + "\n\n" + REACTION_ASK["uz"]))
        self.assertLess(text.index("#yechimlar"), text.index(NOTES["uz"]))

    def test_a_page_only_group_gets_the_caption(self):
        with (
            mock.patch.object(
                self.svc, "handwritten_pages", return_value=[Path("p1.png"), Path("p2.png")]
            ),
            mock.patch.object(self.svc.tg, "call", return_value={"results": []}, create=True),
        ):
            self.svc.send_answer("guarded", ANSWER, reply_to=7)
        album = [a for t, a in self.calls if t == "send_album"][0]
        self.assertTrue(album["caption"].startswith("**30-misol**\nJavob:"))
        # a group whose guard bot deletes links gets no block at all (owner decision of 2026-11-09)
        self.assertNotIn("yaqinda yechilgan", album["caption"])
        self.assertNotIn("#yechimlar", album["caption"])
        self.assertTrue(album["caption"].endswith(NOTES["uz"] + "\n\n" + REACTION_ASK["uz"]))

    def test_a_rich_answer_in_a_guarded_group_gets_the_hashtag_alone(self):
        self.svc.cfg["pages_only"] = []
        self.svc.send_answer("guarded", ANSWER, reply_to=7)
        text = self.calls[-1][1]["text"]
        self.assertLess(text.index("#yechimlar"), text.index(NOTES["uz"]))  # DECISION-021
        self.assertNotIn("yechilgan masalalar", text)
        self.assertNotIn("t.me/", text)
        # a line-leading "#word" becomes a big heading in rich Markdown (2026-12-08 review): it must be escaped
        self.assertIn(recent_format.RICH_HASHTAG, text)
        self.assertFalse([l for l in text.split(chr(10)) if l.startswith(recent_format.HASHTAG)])

    def test_a_rich_answer_closes_with_the_reaction_ask_after_the_note(self):
        self.svc.cfg["pages_only"] = []
        self.svc.send_answer("guarded", ANSWER, reply_to=7)
        text = self.calls[-1][1]["text"]
        self.assertTrue(text.rstrip().endswith(NOTES["uz"] + chr(10) * 2 + REACTION_ASK["uz"]))

    def test_the_reaction_ask_can_be_switched_off_in_a_rich_answer(self):
        self.svc.cfg["pages_only"] = []
        self.svc.cfg["reaction_ask"] = False
        self.svc.send_answer("guarded", ANSWER, reply_to=7)
        self.assertNotIn(REACTION_ASK["uz"], self.calls[-1][1]["text"])

    def test_a_rich_answer_without_the_note_gets_no_ask(self):
        self.svc.cfg["pages_only"] = []
        self.svc.send_answer("guarded", ANSWER.split("> ")[0], reply_to=7)
        self.assertNotIn(REACTION_ASK["uz"], self.calls[-1][1]["text"])

    def test_drafts_get_no_ask(self):
        self.svc.send_answer("me", ANSWER, reply_to=7)
        self.assertNotIn(REACTION_ASK["uz"], self.calls[-1][1]["text"])

    def test_drafts_get_no_block(self):
        self.svc.send_answer("me", ANSWER, reply_to=7)
        self.assertNotIn("#yechimlar", self.calls[-1][1]["text"])


if __name__ == "__main__":
    unittest.main()
