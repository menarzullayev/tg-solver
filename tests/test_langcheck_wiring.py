"""DECISION-006 T7 wired into Service.process: directive in the USER turn, lint_language, one Sonnet lang_fix."""
import unittest

from wiring import Base, GOOD_UZ

RU = "# Задача\n\n**Условие.** Найдите $2+2$ и объясните, как вы это сделали.\n\n## Ответ\n\n$4$"
CYR_ASKER = "Илтимос, шу тенгламани ечинг ва жавобни ёзинг"
RU_ASKER = "Пожалуйста, помогите решить это уравнение, оно не получается"


class DirectiveTest(Base):
    def user_of(self, name="solve"):
        return next(c for c in self.llm.calls if c["name"] == name)["user"]

    def test_the_asker_script_decides_and_the_directive_is_in_the_user_turn(self):
        self.llm.solve = [self.llm.solved(RU)]
        self.add(11, text=RU_ASKER)
        self.svc.process(self.svc.store.rows("grp", [11]))
        solve = next(c for c in self.llm.calls if c["name"] == "solve")
        self.assertIn("Reply language: Russian", solve["user"])
        self.assertNotIn("Reply language", solve["system"])           # the cached prefix stays language-free
        self.assertEqual(self.svc.lang.snapshot()["expected_detected"], 1)

    def test_a_forced_group_language_beats_what_the_person_wrote(self):
        self.svc.cfg["languages"] = {"grp": "ru"}
        self.llm.solve = [self.llm.solved(RU)]
        self.add(11, text="2+2 ni hisoblab bering, iltimos")
        self.svc.process(self.svc.store.rows("grp", [11]))
        self.assertIn("Reply language: Russian", self.user_of())
        self.assertEqual(self.svc.lang.snapshot()["expected_override"], 1)

    def test_an_unreadable_text_gets_no_directive_and_no_check(self):
        self.add(11, text="2+2")
        self.svc.process(self.svc.store.rows("grp", [11]))
        self.assertNotIn("Reply language", self.user_of())
        self.assertEqual(self.svc.lang.snapshot()["expected_none"], 1)
        self.assertNotIn("lang_fix", self.llm.names())

    def test_a_wrong_script_gets_one_sonnet_fix_with_a_budget_and_is_posted_when_it_works(self):
        self.llm.solve = [self.llm.solved(GOOD_UZ)]                    # Latin reply to a Cyrillic asker
        self.llm.lang_fix = ["# Мисол\n\n**Шарт.** $2+2$ ни топинг ва жавобни ёзинг.\n\n## Жавоб\n\n$4$"]
        self.add(11, text=CYR_ASKER)
        self.svc.process(self.svc.store.rows("grp", [11]))
        fix = next(c for c in self.llm.calls if c["name"] == "lang_fix")
        self.assertEqual((fix["model"], fix["kw"]), ("sonnet", {"max_budget_usd": 0.3}))
        self.assertEqual(self.llm.names().count("lang_fix"), 1)
        self.assertEqual(self.job()["outcome"], "replied")
        s = self.svc.lang.snapshot()
        self.assertEqual((s["fix_called"], s["fix_ok"], s["lint_problem"]), (1, 1, 1))

    def test_counters_are_logged_for_every_reply(self):
        self.add(11, text=RU_ASKER)
        self.llm.solve = [self.llm.solved(RU)]
        with self.assertLogs("tgsolver", "INFO") as cm:
            self.svc.process(self.svc.store.rows("grp", [11]))
        self.assertTrue(any("langcheck " in line and "lint_ok=1" in line for line in cm.output))

    def test_langcheck_off_is_the_old_flow(self):
        self.svc.cfg["langcheck"] = False
        self.add(11, text=RU_ASKER)
        self.svc.process(self.svc.store.rows("grp", [11]))
        self.assertNotIn("Reply language", self.user_of())
        self.assertNotIn("lang_fix", self.llm.names())


if __name__ == "__main__":
    unittest.main()
