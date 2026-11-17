"""Owner decision of 2026-11-10: a private-chat question sees the person's task just answered in a group.

8860264905 (Ifora) asked in private "Amaliy qo'sh kross 20+16/10000 bo'lmaydimi" about 5.1, answered in
icc_kimyo_guruh minutes before; the service had no idea and asked her to send the task again.
"""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tgsolver import service
from tgsolver.service import TRIAGE_SCHEMA, Service

ROOT = Path(__file__).resolve().parent.parent
ME, HER, OTHER = 1808327630, 8860264905, 555
GROUP = "icc_kimyo_guruh"
ANSWER = "5.1-masala: B–D = 16 M, qo'sh krossover 0,02. Javob: a) 675 ta; b) 67 ta."


class FakeTg:
    def call(self, tool, args, timeout=120):
        return {}

    def close(self):
        pass


class DmGroupContext(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        cfg.update(data_dir=tmp.name, mirror=[], handwrite=False, my_user_id=ME, chats=[GROUP])
        self.svc = Service(cfg)
        self.addCleanup(self.svc.store.db.close)
        self.svc.tg = FakeTg()
        self.prompts = []

    def message(self, chat, mid, sender, text, ago=0, media=None):
        raw = {"id": mid, "sender": f"X [id={sender}]", "date": time.strftime("%Y-%m-%dT%H:%M:%S+00:00",
               time.gmtime(time.time() - ago)), "text": text, "media": media}
        self.svc.store.add(chat, raw, ME, status="done")

    def group_answer(self, task_id, sender, ago=60, deleted=False):
        self.message(GROUP, task_id, sender, "5.1 qaravorilar", ago=ago + 60)
        self.svc.store.record_sent(GROUP, [task_id + 1], "reply", GROUP, task_id, [task_id], ANSWER)
        self.svc.store.db.execute("UPDATE sent SET created=?, deleted=? WHERE chat=? AND msg_id=?",
                                  (time.time() - ago, int(deleted), GROUP, task_id + 1))
        self.svc.store.db.commit()

    def fake_run(self, model, system, user, schema, images=(), timeout=0, **kw):
        self.prompts.append(user)
        if schema is TRIAGE_SCHEMA or "kind" in schema.get("properties", {}):
            return {"kind": "none", "reason": "test", "reply_to_id": 0, "summary": "s"}
        return {"kind": "none", "reason": "test", "reply_to_id": 0, "summary": "s"}

    def ask_in_private(self, chat=str(HER), sender=HER, mid=1789022):
        self.message(chat, mid, sender, "Amaliy qosh kross 20+16/10000 bomidimi")
        rows = self.svc.store.rows(chat, [mid])
        with mock.patch.object(service.llm, "run", self.fake_run):
            self.svc.process(rows)
        return "\n".join(self.prompts)

    def test_her_group_answer_is_shown_with_her_private_question(self):
        self.group_answer(2649753, HER)
        seen = self.ask_in_private()
        self.assertIn(ANSWER, seen)
        self.assertIn('<group_task chat="icc_kimyo_guruh" message="2649753"', seen)
        self.assertIn("do not ask the person to send the task again", seen)

    def test_nothing_is_added_for_someone_elses_task(self):
        self.group_answer(2649753, OTHER)                                   # NEGATIVE: not her task
        self.assertNotIn("<group_task", self.ask_in_private())

    def test_an_old_or_deleted_answer_is_not_used(self):
        self.group_answer(2649700, HER, ago=30 * 3600)                     # NEGATIVE: older than 24 h
        self.group_answer(2649753, HER, deleted=True)                      # NEGATIVE: taken back with .undo
        self.assertNotIn("<group_task", self.ask_in_private())

    def test_a_group_request_gets_no_group_task_block(self):
        self.group_answer(2649753, HER)
        self.message(GROUP, 2649760, HER, "yana bitta savol")              # NEGATIVE: in the group itself
        rows = self.svc.store.rows(GROUP, [2649760])
        with mock.patch.object(service.llm, "run", self.fake_run):
            self.svc.process(rows)
        self.assertNotIn("<group_task", "\n".join(self.prompts))

    def test_store_returns_newest_first_and_one_per_task(self):
        self.group_answer(2649753, HER, ago=60)
        self.group_answer(2649740, HER, ago=600)
        got = self.svc.store.group_answers_for(HER, time.time() - 86400)
        self.assertEqual([t for _, t, _, _ in got], [2649753, 2649740])


if __name__ == "__main__":
    unittest.main()
