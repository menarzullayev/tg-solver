"""DECISION-006 T8: when solve says need_clarification, one extra call assumes a reading and the answer, headed by a
visible `**Taxmin.**` line, is posted to the group (outcome replied_assumed). Guard rails fall back to today's behaviour."""
import time
import unittest

from tgsolver import llm
from wiring import GOOD_UZ, QUESTION, Base

TAXMIN_MSG = "**Taxmin.** Savolning ikkinchi variantini nazarda tutdim.\n\n" + GOOD_UZ


class AssumeBase(Base):
    def unclear(self, question=QUESTION):
        self.llm.solve = [self.llm.solved("uzun izoh", status="need_clarification", question=question)]

    def group_texts(self):
        return self.tg.texts("grp")


class PostedTest(AssumeBase):
    def test_the_assumed_answer_is_posted_with_its_visible_taxmin_line(self):
        self.unclear()
        self.llm.solve_assumed = [self.llm.solved(TAXMIN_MSG)]
        self.process()
        self.assertEqual(self.job()["outcome"], "replied_assumed")
        self.assertEqual(self.tg.tools("grp"), ["send_rich_message"])
        self.assertNotIn("reply_to_message", self.tg.tools())          # nobody was interrogated
        self.assertTrue(self.group_texts()[0].lstrip().startswith("**Taxmin.**"))
        self.assertEqual(self.svc.counters["assumed_posted"], 1)

    def test_the_extra_call_is_one_solve_with_the_directive_and_the_solve_guards(self):
        self.unclear()
        self.llm.solve_assumed = [self.llm.solved(TAXMIN_MSG)]
        self.process()
        self.assertEqual(self.llm.names().count("solve"), 1)
        self.assertEqual(self.llm.names().count("solve_assumed"), 1)
        call = next(c for c in self.llm.calls if c["name"] == "solve_assumed")
        self.assertIn("**Taxmin.**", call["user"])
        self.assertEqual(call["kw"], {"effort": "medium", "max_budget_usd": 1.0})
        self.assertEqual(call["model"], "opus")

    def test_the_assumed_answer_still_goes_through_verify_and_the_checker_is_told(self):
        self.unclear()
        self.llm.solve_assumed = [self.llm.solved(TAXMIN_MSG)]
        self.process()
        verify = next(c for c in self.llm.calls if c["name"] == "verify")
        self.assertIn("**Taxmin.**", verify["user"])
        self.assertIn("deliberately opens with", verify["user"])

    def test_a_normal_answer_has_no_assumed_note(self):
        self.process()
        verify = next(c for c in self.llm.calls if c["name"] == "verify")
        self.assertNotIn("deliberately opens with", verify["user"])
        self.assertEqual(self.job()["outcome"], "replied")


class GuardRailsTest(AssumeBase):
    def test_cap_reached_keeps_todays_behaviour_the_question(self):
        for i in range(3):
            self.svc.store.finish("grp", HER, [100 + i], "replied_assumed")
        self.unclear()
        self.process()
        self.assertEqual(self.job()["outcome"], "asked")
        self.assertIn("reply_to_message", self.tg.tools())
        self.assertNotIn("solve_assumed", self.llm.names())
        self.assertEqual(self.svc.counters["assumed_capped"], 1)

    def test_the_cap_comes_from_max_assumed_per_hour(self):
        self.svc.cfg["max_assumed_per_hour"] = 1
        self.svc.store.finish("grp", HER, [100], "replied_assumed")
        self.unclear()
        self.process()
        self.assertEqual(self.job()["outcome"], "asked")

    def test_old_assumed_posts_do_not_count(self):
        self.svc.store.db.execute("INSERT INTO jobs (chat, sender_id, msg_ids, created, outcome) VALUES (?,?,?,?,?)",
                                  ("grp", HER, "100", time.time() - 7200, "replied_assumed"))
        self.svc.cfg["max_assumed_per_hour"] = 1
        self.unclear()
        self.llm.solve_assumed = [self.llm.solved(TAXMIN_MSG)]
        self.process()
        self.assertEqual(self.job()["outcome"], "replied_assumed")

    def test_another_chat_has_its_own_cap(self):
        self.svc.store.finish("other", HER, [100], "replied_assumed")
        self.assertEqual(self.svc.store.outcomes_since("grp", "replied_assumed", 0), 0)

    def test_verify_rejects_the_assumed_answer_so_it_is_a_draft(self):
        self.unclear()
        self.llm.solve_assumed = [self.llm.solved(TAXMIN_MSG)]
        self.llm.verify = {**self.llm.verify, "verdict": "incorrect", "issues": "javob xato", "issue_kind": "answer"}
        self.process()
        out = self.job()
        self.assertEqual(out["outcome"], "draft")
        self.assertIn("taxmin bilan yechildi", out["detail"])
        self.assertEqual(self.tg.tools("grp"), [])                      # nothing reached the group
        self.assertEqual(self.tg.tools("me"), ["send_rich_message"])
        self.assertEqual(self.svc.counters["assumed_posted"], 0)

    def test_a_failed_assumption_call_falls_back_to_the_question(self):
        self.unclear()
        self.llm.solve_assumed = [llm.LLMError("opus: timeout after 300s")]
        self.process()
        self.assertEqual(self.job()["outcome"], "asked")
        self.assertEqual(self.svc.counters["assumed_failed"], 1)

    def test_an_assumed_answer_without_the_taxmin_line_is_not_used(self):
        self.unclear()
        self.llm.solve_assumed = [self.llm.solved(GOOD_UZ)]
        self.process()
        self.assertEqual(self.job()["outcome"], "asked")

    def test_an_assumption_that_is_still_unclear_falls_back_to_a_draft_when_no_clean_question(self):
        self.unclear(question="")
        self.llm.solve_assumed = [self.llm.solved("x", status="need_clarification")]
        self.process()
        self.assertEqual(self.job()["outcome"], "draft_need_clarification")

    def test_a_repair_that_drops_the_taxmin_line_makes_a_draft(self):
        table = ("**Taxmin.** Birinchi o'qish.\n\n**Shart.** Hisoblang.\n\n<table compact><tr><th>aaaaaaaaaa</th><th>bbbbbbbbbb</th>"
                 "<th>cccccccccc</th><th>dddddddddd</th></tr></table>\n\n## Javob\n\n$4$ ")
        self.unclear()
        self.llm.solve_assumed = [self.llm.solved(table)]
        self.llm.repair = [GOOD_UZ]                                     # a repair that loses the Taxmin line
        self.process()
        self.assertEqual(self.job()["outcome"], "draft")
        self.assertIn("taxmin qatori yo'qolgan", self.job()["detail"])

    def test_switched_off_by_config(self):
        self.svc.cfg["assume_and_state"] = False
        self.unclear()
        self.process()
        self.assertEqual(self.job()["outcome"], "asked")
        self.assertNotIn("solve_assumed", self.llm.names())

    def test_not_for_a_group_that_is_not_live_a_check_or_a_replay(self):
        self.svc.rt.is_live = lambda chat: False
        self.unclear()
        self.process()
        self.assertNotIn("solve_assumed", self.llm.names())
        self.svc.rt.is_live = lambda chat: True
        self.llm.kind = "check"
        self.unclear()
        self.process(12)
        self.assertNotIn("solve_assumed", self.llm.names())
        self.llm.kind = "task"
        self.unclear()
        self.process(13, to_saved=True)
        self.assertNotIn("solve_assumed", self.llm.names())

    def test_not_when_the_request_already_has_an_answer_of_ours(self):
        self.svc.store.record_sent("grp", [400], "reply", "grp", 11, [11], "eski javob")
        self.unclear()
        self.process(forced=True)
        self.assertNotIn("solve_assumed", self.llm.names())

    def test_the_default_cap_follows_max_questions_per_hour(self):
        self.svc.cfg["max_questions_per_hour"] = 2
        for i in range(2):
            self.svc.store.finish("grp", HER, [100 + i], "replied_assumed")
        self.unclear()
        self.process()
        self.assertNotIn("solve_assumed", self.llm.names())


HER = 7

if __name__ == "__main__":
    unittest.main()
