"""The owner's drafts chat is a numeric supergroup id in config.json ("drafts_chat": -1004296540422), while the
database and the commands read from it carry chat ids as text. `chat == self.me` was therefore always false there:
`.send` raised KeyError('send') (job 4980, 2026-11-16) and every command was handled as a group command."""

from unittest import mock

from tgsolver.modules.storage.domain import stats_text
from tgsolver.modules.storage.infrastructure import stats
from wiring import Base, GROUP, ME

DRAFTS = -1004296540422
ROW_CHAT = str(DRAFTS)  # what the database hands back


class NumericDraftsChatTest(Base):
    cfg_over = {"drafts_chat": DRAFTS}

    def draft(self):
        self.add(11)  # the asker's message in the group
        sent = self.svc.send(self.svc.me, "Javob matni")
        self.svc.store.record_sent(self.svc.me, sent, "draft", GROUP, 11, [11], "Javob matni", "")
        return sent[0]

    def cmd(self, text, reply_to=None, i=99):
        return {
            "chat": ROW_CHAT,
            "id": i,
            "text": text,
            "reply_to": reply_to,
            "sender_id": ME,
            "status": "cmd",
        }

    def test_is_me_compares_text_and_number(self):
        self.assertTrue(self.svc.is_me(DRAFTS))
        self.assertTrue(self.svc.is_me(ROW_CHAT))
        self.assertFalse(self.svc.is_me(GROUP))
        self.assertFalse(self.svc.is_me("-1004296540423"))

    def test_send_in_the_drafts_chat_posts_the_draft_in_the_group(self):
        draft_id = self.draft()
        self.svc.command(self.cmd(".send", reply_to=draft_id))
        self.assertEqual(len(self.tg.texts(GROUP)), 1)
        self.assertIn("Javob matni", self.tg.texts(GROUP)[0])
        self.assertTrue(
            any("Guruhga yuborildi" in t for t in self.tg.texts(DRAFTS))
        )  # the answer goes to the int id
        self.assertEqual(self.job()[0], "replied")

    def test_a_group_command_is_not_taken_for_a_drafts_chat_command(self):
        self.add(12)
        with mock.patch.object(self.svc, "cmd_solve") as solve:
            self.svc.command(
                {
                    "chat": GROUP,
                    "id": 13,
                    "text": ".solve",
                    "reply_to": 12,
                    "sender_id": ME,
                    "status": "cmd",
                }
            )
        solve.assert_called_once()

    def test_stat_in_the_drafts_chat_answers_there_and_keeps_the_command(self):
        with (
            mock.patch.object(stats, "compute", return_value={}),
            mock.patch.object(stats, "render", return_value=[]),
            mock.patch.object(stats_text, "text", return_value="Statistika"),
        ):
            self.svc.command(self.cmd(".stat", i=5))
        self.assertEqual(
            self.tg.texts(DRAFTS) and len(self.tg.texts(DRAFTS)), 1
        )  # sent to the int id
        self.assertNotIn(
            "delete_message", [t for t, _ in self.tg.calls]
        )  # the command is not removed
        self.assertEqual(self.tg.calls[-1][1].get("reply_to"), 5)  # as a reply to it


class DefaultDraftsChatTest(Base):
    def test_me_keeps_working(self):
        self.assertTrue(self.svc.is_me("me"))
        self.assertFalse(self.svc.is_me(GROUP))
