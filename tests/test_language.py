"""Groups are answered in their own language (decision of 2026-11-05: Alg_Matan writes in Russian)."""
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from matplotlib import font_manager

from tgsolver import handwrite as hw
from tgsolver import service
from tgsolver.lint import lint_reply
from tgsolver.service import REPAIR_SCHEMA, SOLVE_SCHEMA, TRIAGE_SCHEMA, VERIFY_SCHEMA, Service

ROOT = Path(__file__).resolve().parent.parent
RU = "# Задача\n\n**Условие.** Найдите $2+2$.\n\n## Ответ\n\n$4$"
UZ = "# Misol\n\n**Shart.** $2+2$ ni toping.\n\n## Javob\n\n$4$"
ME, HER = 1808327630, 7


class LintTest(unittest.TestCase):
    def test_each_language_has_its_own_statement_section(self):
        self.assertEqual(lint_reply(UZ), [])
        self.assertEqual(lint_reply(RU, "ru"), [])

    def test_the_wrong_language_is_caught_both_ways(self):
        self.assertIn("Условие", lint_reply(UZ, "ru")[0])
        self.assertIn("Shart", lint_reply(RU)[0])


class FakeTg:
    def __init__(self):
        self.posts = []

    def call(self, tool, args, timeout=120):
        self.posts.append(args)
        return {"sent": True, "message_id": 900, "photos": 0, "blocks": []}

    def close(self):
        pass


class ProcessTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        cfg.update(data_dir=tmp.name, mirror=[], handwrite=False, my_user_id=ME, live=True, chats=["ruchat", "uzchat"],
                   languages={"ruchat": "ru"})
        self.svc = Service(cfg)
        self.addCleanup(self.svc.store.db.close)
        self.svc.tg = FakeTg()
        self.svc.rt.is_live = lambda chat: True
        self.systems, self.answers, self.repairs = {}, [], 0

    def fake_run(self, model, system, user, schema, images=(), timeout=0):
        if schema is TRIAGE_SCHEMA:
            return {"kind": "task", "reason": "", "reply_to_id": 11, "summary": "2+2"}
        self.systems[id(schema)] = system
        if schema is SOLVE_SCHEMA:
            return {"status": "solved", "problem_statement": "2+2", "final_answer": "4", "message": self.answers.pop(0),
                    "confidence": 0.99, "figures": [], "reading_changed": False}
        if schema is REPAIR_SCHEMA:
            self.repairs += 1
            return {"message": self.answers.pop(0)}
        return {"verdict": "correct", "independent_answer": "4", "issues": "", "figure_ok": True, "bad_figures": [],
                "statement_matches": True, "contradicts_earlier": False}

    def run_in(self, chat):
        self.svc.store.add(chat, {"id": 11, "sender": f"G [id={HER}]", "date": datetime.now(timezone.utc).isoformat(),
                                  "text": "2+2"}, ME)
        with mock.patch.object(service.llm, "run", self.fake_run):
            self.svc.process(self.svc.store.rows(chat, [11]))

    def test_a_russian_group_is_told_to_write_russian(self):
        self.answers = [RU]
        self.run_in("ruchat")
        self.assertIn("Write the whole message in Russian", self.systems[id(SOLVE_SCHEMA)])
        self.assertIn("answered in Russian by design", self.systems[id(VERIFY_SCHEMA)])
        self.assertEqual(self.repairs, 0)

    def test_other_groups_stay_in_uzbek(self):
        self.answers = [UZ]
        self.run_in("uzchat")
        self.assertNotIn("Write the whole message in Russian", self.systems[id(SOLVE_SCHEMA)])
        self.assertNotIn("in Russian by design", self.systems[id(VERIFY_SCHEMA)])
        self.assertEqual(self.repairs, 0)

    def test_an_uzbek_reply_in_a_russian_group_is_sent_back(self):
        self.answers = [UZ, RU]
        self.run_in("ruchat")
        self.assertEqual(self.repairs, 1)
        self.assertIn("Write the whole message in Russian", self.systems[id(REPAIR_SCHEMA)])


class HandwritingTest(unittest.TestCase):
    def test_cyrillic_is_written_by_hand_not_in_a_print_font(self):
        hw._setup()
        family = hw.plt.rcParams["font.family"]
        path = font_manager.findfont(family[1], fallback_to_default=False)
        self.assertNotIn("DejaVu", path)
        self.assertIn(ord("Ж"), font_manager.get_font(path).get_charmap())

    def test_a_russian_reply_renders_without_raw_formulas(self):
        with tempfile.TemporaryDirectory() as d:
            before = len(hw.FALLBACKS)
            self.assertTrue(hw.render(RU, Path(d) / "r"))
            self.assertEqual(hw.FALLBACKS[before:], [])


if __name__ == "__main__":
    unittest.main()
