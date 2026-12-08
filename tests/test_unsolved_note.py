"""Owner decision of 2026-11-17: "cannot solve" and "needs clarification" are no drafts but one short notice to the
owner, and `.send` never posts such text (or an empty draft) in a group. 8 of the 12 drafts in the owner's drafts group
were "there is no task here", one of them empty."""

from wiring import Base, GROUP, ME

DRAFTS = -1004296540422
NO_ESCALATION = {"triage": "haiku", "solve": "opus", "verify": "opus"}


class UnsolvedNoteTest(Base):
    cfg_over = {"drafts_chat": DRAFTS, "models": NO_ESCALATION, "retry_queue": False}

    def drafts_in_store(self):
        return self.svc.store.db.execute("SELECT count(*) FROM sent WHERE kind='draft'").fetchone()[
            0
        ]

    def test_cannot_solve_is_a_short_notice_not_a_draft(self):
        self.llm.solve = [
            self.llm.solved("Bu xabarda yechiladigan masala yo'q.", status="cannot_solve")
        ]
        self.process(forced=True)
        self.assertEqual(self.job()[0], "draft_cannot_solve")  # the statistics keep their outcome
        self.assertEqual(self.drafts_in_store(), 0)
        notes = self.tg.texts(DRAFTS)
        self.assertEqual(len(notes), 1)
        self.assertIn("yechib bo'lmadi", notes[0])
        self.assertIn("yechiladigan masala yo'q", notes[0])
        self.assertIn("https://t.me/grp/11", notes[0])
        self.assertNotIn(".send", notes[0])
        self.assertEqual(self.tg.texts(GROUP), [])

    def test_an_empty_explanation_gives_a_notice_without_a_quote(self):
        self.llm.solve = [self.llm.solved("", status="cannot_solve")]
        self.process(forced=True)
        note = self.tg.texts(DRAFTS)[0]
        self.assertIn("yechib bo'lmadi", note)
        self.assertNotIn("> ", note)
        self.assertEqual(self.drafts_in_store(), 0)

    def test_need_clarification_is_a_notice_too(self):
        self.llm.solve = [
            self.llm.solved("Shart to'liq emas.", status="need_clarification", question="")
        ]
        self.llm.solve_assumed = [
            self.llm.solved("Shart to'liq emas.", status="need_clarification", question="")
        ]
        self.process(forced=True)
        self.assertEqual(self.job()[0], "draft_need_clarification")
        self.assertEqual(self.drafts_in_store(), 0)
        self.assertIn("aniqlashtirish kerak", self.tg.texts(DRAFTS)[0])

    def test_a_long_explanation_is_cut(self):
        self.llm.solve = [self.llm.solved("x" * 900, status="cannot_solve")]
        self.process(forced=True)
        self.assertLess(len(self.tg.texts(DRAFTS)[0]), 600)

    def test_a_real_draft_is_still_a_draft(self):
        self.llm.verify = dict(
            self.llm.verify, verdict="incorrect", issues="the answer is wrong", issue_kind="answer"
        )
        self.process()
        self.assertEqual(self.drafts_in_store(), 1)

    # ---- `.send` of drafts that older builds stored ----
    def old_draft(self, text, outcome):
        self.add(11)
        sent = self.svc.send(self.svc.me, text or "kartochka")
        self.svc.store.record_sent(self.svc.me, sent, "draft", GROUP, 11, [11], text, "")
        self.svc.store.finish(GROUP, 0, [11], outcome, "", text)
        return {
            "chat": str(DRAFTS),
            "id": 99,
            "text": ".send",
            "reply_to": sent[0],
            "sender_id": ME,
            "status": "cmd",
        }

    def test_send_refuses_an_old_cannot_solve_draft(self):
        cmd = self.old_draft("Bu xabarda yechiladigan masala yo'q.", "draft_cannot_solve")
        self.svc.command(cmd)
        self.assertEqual(self.tg.texts(GROUP), [])
        self.assertTrue(any("javob emas" in t for t in self.tg.texts(DRAFTS)))

    def test_send_refuses_an_old_need_clarification_draft(self):
        cmd = self.old_draft("Shart to'liq emas.", "draft_need_clarification")
        self.svc.command(cmd)
        self.assertEqual(self.tg.texts(GROUP), [])

    def test_send_refuses_an_empty_draft(self):
        cmd = self.old_draft("", "draft")
        self.svc.command(cmd)
        self.assertEqual(self.tg.texts(GROUP), [])
        self.assertTrue(any("javob emas" in t for t in self.tg.texts(DRAFTS)))

    def test_send_still_posts_a_real_draft(self):
        cmd = self.old_draft("Javob matni", "draft")
        self.svc.command(cmd)
        self.assertEqual(len(self.tg.texts(GROUP)), 1)
