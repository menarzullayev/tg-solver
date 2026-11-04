"""Every answer also goes out as handwritten pages, under the request (decision of 2026-11-04)."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tgsolver import service
from tgsolver.service import Service

ROOT = Path(__file__).resolve().parent.parent
SHORT = "# 1-misol\n\n**Shart.** $2+2$.\n\n## Javob\n\n$4$"
LONG = "# Uzun\n\n" + "\n\n".join(f"$$x_{{{i}}}=\\dfrac{{{i}}}{{2}}$$" for i in range(150))


class FakeTg:
    def __init__(self, answer=None):
        self.calls, self.answer = [], answer

    def call(self, tool, args, timeout=120):
        self.calls.append((tool, args))
        if self.answer:
            return self.answer
        if tool == "send_album":
            return f"Album sent to chat {args['chat_id']} with {len(args['file_paths'])} files."
        return f"File sent to chat {args['chat_id']} from {args.get('file_path')}."

    def close(self):
        pass


class HandwrittenTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        cfg.update(data_dir=tmp.name, mirror=[], handwrite=True)
        self.svc = Service(cfg)
        self.addCleanup(self.svc.store.db.close)
        self.svc.tg = FakeTg()

    def test_a_short_answer_is_one_page_replying_to_the_request(self):
        self.assertEqual(self.svc.send_handwritten("grp", SHORT, reply_to=77), 1)
        (tool, args), = self.svc.tg.calls
        self.assertEqual(tool, "send_file")
        self.assertEqual(args["topic_id"], 77)                  # posted as a reply to the request
        self.assertTrue(Path(args["file_path"]).is_file())
        self.assertIn("1 bet", args["caption"])

    def test_a_long_answer_is_split_into_albums_of_ten(self):
        n = self.svc.send_handwritten("grp", LONG, reply_to=5)
        tools = [t for t, _ in self.svc.tg.calls]
        self.assertGreater(n, 10)
        self.assertTrue(all(len(a.get("file_paths", [1])) <= 10 for _, a in self.svc.tg.calls))
        self.assertEqual(sum(len(a.get("file_paths", [1])) for _, a in self.svc.tg.calls), n)
        self.assertEqual(tools[0], "send_album")
        self.assertEqual([bool(a["caption"]) for _, a in self.svc.tg.calls][1:], [False] * (len(tools) - 1))

    def test_switched_off_means_nothing_is_drawn_or_sent(self):
        self.svc.cfg["handwrite"] = False
        self.assertEqual(self.svc.send_handwritten("grp", SHORT, reply_to=1), 0)
        self.assertEqual(self.svc.tg.calls, [])

    def test_a_failure_reported_as_text_is_not_counted_as_sent(self):
        self.svc.tg = FakeTg(answer="An error occurred (code: SEND-ERR-1).")
        self.assertEqual(self.svc.send_handwritten("grp", SHORT, reply_to=1), 0)

    def test_a_drawing_error_never_blocks_the_answer(self):
        with mock.patch.object(service.handwrite, "render", side_effect=RuntimeError("font missing")):
            self.assertEqual(self.svc.send_handwritten("grp", SHORT, reply_to=1), 0)
        self.assertEqual(self.svc.tg.calls, [])


if __name__ == "__main__":
    unittest.main()
