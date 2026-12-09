"""Groups are answered in their own language (decision of 2026-11-05: Alg_Matan writes in Russian)."""

import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from matplotlib import font_manager
from rawsql import raw

from tgsolver import service
from tgsolver.modules.checks.domain.lint import lint_reply
from tgsolver.modules.drawing.infrastructure import handwrite as hw
from tgsolver.modules.solve.domain.langcheck_rules import LANG_FIX_SCHEMA
from tgsolver.service import REPAIR_SCHEMA, SOLVE_SCHEMA, TRIAGE_SCHEMA, VERIFY_SCHEMA, Service

ROOT = Path(__file__).resolve().parent.parent
RU = "# Задача\n\n**Условие.** Найдите $2+2$.\n\n## Ответ\n\n$4$"
UZ = "# Misol\n\n**Shart.** $2+2$ ni toping.\n\n## Javob\n\n$4$"
UZ_CYR = "# Мисол\n\n**Шарт.** $2+2$ ни топинг. Ҳа, қовун, ғўза.\n\n## Жавоб\n\n$4$"
ME, HER = 1808327630, 7


class LintTest(unittest.TestCase):
    def test_each_language_has_its_own_statement_section(self):
        self.assertEqual(lint_reply(UZ), [])
        self.assertEqual(lint_reply(RU, "ru"), [])

    def test_a_russian_group_still_needs_russian(self):
        self.assertIn("Условие", lint_reply(UZ, "ru")[0])
        self.assertIn("Условие", lint_reply(UZ_CYR, "ru")[0])

    def test_an_uzbek_group_takes_the_persons_language(self):
        # decision of 2026-11-08: the person's language and script, not always Uzbek Latin
        for reply in (UZ, UZ_CYR, RU):
            self.assertEqual(lint_reply(reply), [], reply)
        self.assertIn("Shart", lint_reply("# Misol\n\n$2+2=4$\n\n## Javob\n\n$4$")[0])

    def test_the_prompt_follows_the_persons_language(self):
        fmt = (ROOT / "prompts" / "format.md").read_text(encoding="utf-8")
        self.assertIn("Write in the language and script of the person's request", fmt)
        self.assertNotIn("Always write in Uzbek in Latin script", fmt)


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
        cfg.update(
            data_dir=tmp.name,
            mirror=[],
            handwrite=False,
            my_user_id=ME,
            live=True,
            chats=["ruchat", "uzchat"],
            languages={"ruchat": "ru"},
        )
        self.svc = Service(cfg)
        self.addCleanup(self.svc.store.db.close)
        self.svc.tg = FakeTg()
        self.svc.rt.is_live = lambda chat: True
        self.systems, self.users, self.answers, self.repairs, self.lang_fixes = {}, {}, [], 0, 0

    def fake_run(self, model, system, user, schema, images=(), timeout=0, **kw):
        if schema is TRIAGE_SCHEMA:
            return {"kind": "task", "reason": "", "reply_to_id": 11, "summary": "2+2"}
        self.systems[id(schema)] = system
        self.users[id(schema)] = user
        if schema is LANG_FIX_SCHEMA:
            self.lang_fixes += 1
            return {"message": self.answers.pop(0)}
        if schema is SOLVE_SCHEMA:
            return {
                "status": "solved",
                "problem_statement": "2+2",
                "final_answer": "4",
                "message": self.answers.pop(0),
                "confidence": 0.99,
                "figures": [],
                "reading_changed": False,
            }
        if schema is REPAIR_SCHEMA:
            self.repairs += 1
            return {"message": self.answers.pop(0)}
        return {
            "verdict": "correct",
            "independent_answer": "4",
            "issues": "",
            "figure_ok": True,
            "bad_figures": [],
            "statement_matches": True,
            "contradicts_earlier": False,
        }

    def run_in(self, chat):
        self.svc.store.add(
            chat,
            {
                "id": 11,
                "sender": f"G [id={HER}]",
                "date": datetime.now(timezone.utc).isoformat(),
                "text": "2+2",
            },
            ME,
        )
        with mock.patch.object(service.llm, "run", self.fake_run):
            self.svc.process(self.svc.store.rows(chat, [11]))

    def test_a_russian_group_is_told_to_write_russian_in_the_user_turn(self):
        # DECISION-006 T7: the directive leaves the cached system prompt and rides in the user turn
        self.answers = [RU]
        self.run_in("ruchat")
        self.assertNotIn("Write the whole message in Russian", self.systems[id(SOLVE_SCHEMA)])
        self.assertIn("Reply language: Russian", self.users[id(SOLVE_SCHEMA)])
        self.assertIn("Write the whole message in Russian", self.users[id(SOLVE_SCHEMA)])
        self.assertIn("answered in Russian by design", self.systems[id(VERIFY_SCHEMA)])
        self.assertEqual((self.repairs, self.lang_fixes), (0, 0))

    def test_the_system_prompt_is_the_same_for_every_language(self):
        self.answers = [RU]
        self.run_in("ruchat")
        ru_system = self.systems[id(SOLVE_SCHEMA)]
        self.answers = [UZ]
        self.svc.store.add(
            "uzchat",
            {
                "id": 11,
                "sender": f"G [id={HER}]",
                "date": datetime.now(timezone.utc).isoformat(),
                "text": "2+2 ni hisoblab bering, iltimos",
            },
            ME,
        )
        with mock.patch.object(service.llm, "run", self.fake_run):
            self.svc.process(self.svc.store.rows("uzchat", [11]))
        self.assertEqual(self.systems[id(SOLVE_SCHEMA)], ru_system)

    def test_other_groups_stay_in_uzbek(self):
        self.answers = [UZ]
        self.run_in("uzchat")
        self.assertNotIn("Write the whole message in Russian", self.users[id(SOLVE_SCHEMA)])
        self.assertNotIn("in Russian by design", self.systems[id(VERIFY_SCHEMA)])
        self.assertEqual((self.repairs, self.lang_fixes), (0, 0))

    def test_an_uzbek_reply_in_a_russian_group_gets_one_language_fix(self):
        self.answers = [UZ, RU]
        self.run_in("ruchat")
        self.assertEqual((self.lang_fixes, self.repairs), (1, 0))
        self.assertIn("Reply language: Russian", self.systems[id(LANG_FIX_SCHEMA)])
        self.assertEqual(raw(self.svc.store, "SELECT outcome FROM jobs").fetchone()[0], "replied")
        self.assertEqual(self.svc.lang.snapshot()["fix_ok"], 1)

    def test_a_language_fix_that_does_not_help_makes_a_draft_not_a_post(self):
        self.answers = [UZ, UZ, UZ]  # solve, the language fix, the layout repair
        self.run_in("ruchat")
        self.assertEqual(self.lang_fixes, 1)  # one call, no second try
        out = raw(self.svc.store, "SELECT outcome, detail FROM jobs").fetchone()
        self.assertEqual(out["outcome"], "draft")
        self.assertIn("tili/yozuvi", out["detail"])
        self.assertEqual(self.svc.lang.snapshot()["unverified"], 1)

    def test_langcheck_off_keeps_the_old_system_prompt_directive_and_repair(self):
        self.svc.cfg["langcheck"] = False
        self.answers = [UZ, RU]
        self.run_in("ruchat")
        self.assertIn("Write the whole message in Russian", self.systems[id(SOLVE_SCHEMA)])
        self.assertEqual((self.repairs, self.lang_fixes), (1, 0))
        self.assertIn("Write the whole message in Russian", self.systems[id(REPAIR_SCHEMA)])


@unittest.skipUnless(
    sys.platform == "win32", "needs the Windows font set: Segoe Print and Segoe UI Symbol"
)
class HandwritingTest(unittest.TestCase):
    def test_cyrillic_is_written_by_hand_not_in_a_print_font(self):
        hw._setup()
        family = hw.plt.rcParams["font.family"]
        path = font_manager.findfont(family[1], fallback_to_default=False)
        self.assertNotIn("DejaVu", path)
        self.assertIn(ord("Ж"), font_manager.get_font(path).get_charmap())

    def test_every_uzbek_cyrillic_letter_has_a_glyph(self):
        # Segoe Print lacks Қ Ғ Ҳ: they must still come from some font of the chain, never as empty boxes
        hw._setup()
        fonts = [
            font_manager.findfont(f, fallback_to_default=False)
            for f in hw.plt.rcParams["font.family"]
            if f != "Segoe UI Symbol"
        ]
        maps = [font_manager.get_font(p).get_charmap() for p in fonts]
        for ch in "ЎўҚқҒғҲҳЁё":
            self.assertTrue(any(ord(ch) in m for m in maps), ch)

    def test_an_uzbek_cyrillic_reply_renders_without_raw_formulas(self):
        with tempfile.TemporaryDirectory() as d:
            before = len(hw.FALLBACKS)
            self.assertTrue(hw.render(UZ_CYR, Path(d) / "c"))
            self.assertEqual(hw.FALLBACKS[before:], [])

    def test_a_russian_reply_renders_without_raw_formulas(self):
        with tempfile.TemporaryDirectory() as d:
            before = len(hw.FALLBACKS)
            self.assertTrue(hw.render(RU, Path(d) / "r"))
            self.assertEqual(hw.FALLBACKS[before:], [])


if __name__ == "__main__":
    unittest.main()
