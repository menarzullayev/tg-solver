"""Every answer carries its handwritten pages at the top of the rich message (decision of 2026-11-04)."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tgsolver import service
from tgsolver.mcp_client import McpError
from tgsolver.service import MAX_RICH_PHOTOS, Service

ROOT = Path(__file__).resolve().parent.parent
SHORT = "# 1-misol\n\n**Shart.** $2+2$.\n\n## Javob\n\n$4$"
LONG = "# Uzun\n\n" + "\n\n".join(f"$$x_{{{i}}}=\\dfrac{{{i}}}{{2}}$$" for i in range(150))


class FakeTg:
    """Rich messages answer with JSON, files and albums with plain text, like the real server."""

    def __init__(self, fail_rich_with_photos=False, text_answer=None):
        self.calls, self.fail, self.text_answer = [], fail_rich_with_photos, text_answer

    def call(self, tool, args, timeout=120):
        self.calls.append((tool, args))
        if tool == "send_rich_message":
            if self.fail and args["photos"]:
                raise McpError("send_rich_message: upload failed")
            return {"sent": True, "message_id": 500 + len(self.calls), "photos": len(args["photos"]), "blocks": []}
        if self.text_answer:
            return self.text_answer
        if tool == "send_album":
            return f"Album sent to chat {args['chat_id']} with {len(args['file_paths'])} files."
        return f"File sent to chat {args['chat_id']} from {args.get('file_path')}."

    def close(self):
        pass

    def of(self, tool):
        return [a for t, a in self.calls if t == tool]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        cfg.update(data_dir=self.tmp.name, mirror=[], handwrite=True)
        self.svc = Service(cfg)
        self.addCleanup(self.svc.store.db.close)
        self.svc.tg = FakeTg()

    def drawing(self, n, broken=False):
        p = Path(self.tmp.name) / f"fig{n}.png"
        if broken:
            p.write_bytes(b"not a png")
        else:
            service.handwrite.plt.imsave(p, [[0.1, 0.9], [0.9, 0.1]])
        return str(p)


class SendAnswerTest(Base):
    def test_pages_come_first_in_the_same_message(self):
        self.svc.send_answer("grp", SHORT, reply_to=77)
        (rich,) = self.svc.tg.of("send_rich_message")
        self.assertEqual(rich["reply_to"], 77)
        self.assertEqual(len(rich["photos"]), 1)
        self.assertTrue(rich["text"].startswith("![Daftar ko'rinishida, 1-bet](tg://photo?id=p1)"))
        self.assertIn("# 1-misol", rich["text"])
        self.assertEqual(self.svc.tg.of("send_album") + self.svc.tg.of("send_file"), [])   # no separate album

    def test_drawings_keep_their_place_and_pages_get_the_next_numbers(self):
        text = "# T\n\n**Shart.** x.\n\n![chizma](tg://photo?id=f1)\n\n## Javob\n\n$1$"
        self.svc.send_answer("grp", text, reply_to=1, photos={1: self.drawing(1)})
        (rich,) = self.svc.tg.of("send_rich_message")
        self.assertEqual(rich["photos"][-1], self.drawing(1))      # the drawing comes after the page
        self.assertEqual(len(rich["photos"]), 2)

    def test_pages_beyond_the_photo_limit_go_out_as_an_album_replying_to_the_answer(self):
        figs = {n: self.drawing(n) for n in range(1, 5)}
        text = LONG + "\n\n" + "\n\n".join(f"![c{n}](tg://photo?id=f{n})" for n in figs)
        self.svc.send_answer("grp", text, reply_to=1, photos=figs)
        rich = self.svc.tg.of("send_rich_message")
        self.assertLessEqual(sum(len(r["photos"]) for r in rich), MAX_RICH_PHOTOS)
        later = self.svc.tg.of("send_album") + self.svc.tg.of("send_file")
        self.assertTrue(later)
        self.assertEqual({a["topic_id"] for a in later}, {501})    # a reply to the rich answer itself

    def test_if_the_message_with_pages_fails_the_answer_still_goes_out(self):
        self.svc.tg = FakeTg(fail_rich_with_photos=True)
        sent = self.svc.send_answer("grp", SHORT, reply_to=9)
        rich = self.svc.tg.of("send_rich_message")
        self.assertEqual(len(rich), 2)
        self.assertEqual(rich[1]["photos"], [])
        self.assertTrue(rich[1]["text"].startswith("# 1-misol"))
        self.assertTrue(sent)
        self.assertEqual(len(self.svc.tg.of("send_file")), 1)      # the page follows as a file

    def test_switched_off_or_broken_drawing_means_the_plain_answer(self):
        self.svc.cfg["handwrite"] = False
        self.svc.send_answer("grp", SHORT, reply_to=1)
        with mock.patch.object(service.handwrite, "render", side_effect=RuntimeError("font missing")):
            self.svc.cfg["handwrite"] = True
            self.svc.send_answer("grp", SHORT, reply_to=1)
        rich = self.svc.tg.of("send_rich_message")
        self.assertEqual([r["photos"] for r in rich], [[], []])
        self.assertEqual([r["text"] for r in rich], [SHORT, SHORT])

    def test_a_draft_keeps_its_header_on_top_and_stores_the_answer_without_pages(self):
        self.svc.draft("grp", 42, "sinov", SHORT, batch_ids=[42])
        (rich,) = self.svc.tg.of("send_rich_message")
        self.assertTrue(rich["text"].startswith("**Qoralama**"))
        self.assertLess(rich["text"].index("Daftar ko'rinishida"), rich["text"].index("# 1-misol"))
        row = self.svc.store.db.execute("SELECT text, figure FROM sent WHERE kind='draft'").fetchone()
        self.assertEqual((row["text"], row["figure"]), (SHORT, None))   # `.send` draws the pages again


class BrokenDrawingTest(Base):
    def test_a_broken_drawing_does_not_cost_the_pages(self):
        text = "# T\n\n**Shart.** x.\n\n![chizma](tg://photo?id=f1)\n\n## Javob\n\n$1$"
        self.svc.send_answer("grp", text, reply_to=1, photos={1: self.drawing(1, broken=True)})
        (rich,) = self.svc.tg.of("send_rich_message")
        self.assertEqual(len(rich["photos"]), 2)                   # the page is there, next to the drawing


class SendPagesTest(Base):
    def test_a_failure_reported_as_text_is_not_counted_as_sent(self):
        self.svc.tg = FakeTg(text_answer="An error occurred (code: SEND-ERR-1).")
        page = self.drawing(1)
        self.assertEqual(self.svc.send_pages("grp", [page], reply_to=1), 0)

    def test_albums_hold_at_most_ten(self):
        pages = [self.drawing(n) for n in range(23)]
        self.assertEqual(self.svc.send_pages("grp", pages, reply_to=1), 23)
        sizes = [len(a.get("file_paths", [1])) for _, a in self.svc.tg.calls]
        self.assertEqual(sizes, [10, 10, 3])


if __name__ == "__main__":
    unittest.main()
