"""DECISION-019 (2026-11-26): a reply chain is followed up to five messages to a photo or to our answer; a debate with no
condition anywhere is stopped at triage."""

import unittest
from unittest import mock

from test_clarify import GROUP, Base
from rawsql import raw
from tgsolver import service
from tgsolver.service import SOLVE_SCHEMA, TRIAGE_SCHEMA, is_image


class UpstreamTest(Base):
    def up(self, *replied, depth=5):
        return self.svc.store.upstream(GROUP, list(replied), is_image, depth)

    def test_a_photo_above_a_members_text_is_found(self):
        self.add(1, media="photo")
        self.add(2, reply_to=1)
        self.assertEqual(self.up(2), [1])

    def test_our_answer_above_a_members_text_is_found(self):
        self.svc.store.record_sent(GROUP, [3], "reply", GROUP, 1, [1], "javob")
        self.add(4, reply_to=3)
        self.assertEqual(self.up(4), [3])

    def test_the_first_hit_ends_the_chain(self):
        self.add(1, media="photo")
        self.add(2, media="photo", reply_to=1)
        self.add(3, reply_to=2)
        self.assertEqual(self.up(3), [2])

    def test_a_direct_photo_or_answer_is_left_to_the_old_rule(self):
        self.add(1, media="photo")
        self.add(2, media="photo", reply_to=1)
        self.svc.store.record_sent(GROUP, [5], "reply", GROUP, 1, [1], "javob")
        self.assertEqual(self.up(2, 5), [])

    def test_the_depth_is_limited_to_five_messages(self):
        self.add(1, media="photo")
        for i in range(2, 7):
            self.add(i, reply_to=i - 1)
        self.assertEqual(self.up(5), [1])  # 5 4 3 2 1
        self.assertEqual(self.up(6), [])  # the photo is the sixth

    def test_unknown_messages_loops_and_documents_end_quietly(self):
        self.add(1, reply_to=2)
        self.add(2, reply_to=1)
        self.add(3, media="document: test.pdf")  # owner decision 4: PDFs are not read
        self.add(4, reply_to=3)
        self.assertEqual(self.up(1, 4, 99, None), [])


class ProcessTest(Base):
    reason = ""

    def fake_run(self, model, system, user, schema, images=(), timeout=0, **kw):
        if schema is TRIAGE_SCHEMA:
            self.triage_user, self.triage_images = user, list(images)
            return {"kind": self.kind, "reason": self.reason, "reply_to_id": 11, "summary": "s"}
        self.assertIs(schema, SOLVE_SCHEMA)
        self.solved = True
        return super().fake_run(model, system, user, schema, images, timeout, **kw)

    def run_reply(self, reply_to):
        self.solved = False
        self.add(11, reply_to=reply_to)
        first = {"kind": "needs_image", "reason": "", "reply_to_id": 11, "summary": "s"}

        def run(model, system, user, schema, images=(), timeout=0, **kw):
            if schema is service.FIRST_LOOK_SCHEMA:
                return first
            return self.fake_run(model, system, user, schema, images, timeout, **kw)

        with (
            mock.patch.object(service.llm, "run", run),
            mock.patch.object(self.svc, "download", lambda chat, i: f"photo{i}.jpg"),
            mock.patch.object(self.svc, "group_task_context", lambda *a, **k: ("", [])),
        ):
            self.svc.process(self.svc.store.rows(GROUP, [11]))

    def outcome(self):
        return raw(self.svc.store, "SELECT outcome FROM jobs").fetchone()[0]

    def test_the_photo_up_the_chain_reaches_the_models(self):
        self.add(1, media="photo")
        self.add(2, reply_to=1)
        self.run_reply(2)
        self.assertEqual(self.triage_images, ["photo1.jpg"])
        self.assertIn("1 photo(s), 0 earlier answer(s)", self.triage_user)

    def test_our_answer_up_the_chain_is_counted_for_triage(self):
        self.add(1)
        self.svc.store.record_sent(GROUP, [3], "reply", GROUP, 1, [1], "eski javob")
        self.add(4, reply_to=3)
        self.run_reply(4)
        self.assertIn("0 photo(s), 1 earlier answer(s)", self.triage_user)

    def test_a_debate_without_a_condition_is_stopped_and_counted(self):
        self.kind, self.reason = "none", "no condition: only a result is argued"
        self.add(2)
        with mock.patch.object(self.svc, "count") as count:
            self.run_reply(2)
        self.assertEqual(self.outcome(), "ignored")
        self.assertFalse(self.solved)
        self.assertEqual(self.svc.tg.tools(), [])
        count.assert_any_call("stopped_no_condition")

    def test_an_ordinary_none_is_not_counted(self):
        self.kind, self.reason = "none", "chatter"
        self.add(2)
        with mock.patch.object(self.svc, "count") as count:
            self.run_reply(2)
        self.assertNotIn(mock.call("stopped_no_condition"), count.mock_calls)

    def test_a_task_is_still_solved(self):
        self.add(2)
        self.run_reply(2)
        self.assertTrue(self.solved)


if __name__ == "__main__":
    unittest.main()
