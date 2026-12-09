"""Posts by group bots stay in the context but never reach the model (2026-11-04: a bot greeted
every new member, and each greeting cost a triage call)."""

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from tgsolver.modules.telegram.domain.messages import BOT_SENDER
from tgsolver.service import Service

ROOT = Path(__file__).resolve().parent.parent


class FakeTg:
    def __init__(self):
        self.msgs = []

    def call(self, tool, args, timeout=120):
        return (
            {"results": list(reversed(self.msgs))} if args["chat_id"] == "grp" else {"results": []}
        )

    def close(self):
        pass


def msg(i, sender, text="salom"):
    return {"id": i, "sender": sender, "text": text, "date": datetime.now(timezone.utc).isoformat()}


class BotFilterTest(unittest.TestCase):
    def test_names(self):
        self.assertTrue(BOT_SENDER.search("HISOBLOVCHI 👥 (@Hisoblovchi_Bot) [id=5072141919]"))
        self.assertTrue(BOT_SENDER.search("Rose (@MissRose_bot) [id=609]"))
        self.assertFalse(BOT_SENDER.search("Botir (@botir_95) [id=1]"))  # a person called Botir
        self.assertFalse(BOT_SENDER.search("Bot haqida [id=2]"))  # no username at all

    def test_a_bot_post_is_stored_but_never_batched(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        cfg.update(data_dir=tmp.name, chats=["grp"], mirror=[])
        svc = Service(cfg)
        self.addCleanup(svc.store.db.close)
        svc.tg = FakeTg()
        svc.tg.msgs = [msg(1, "Old [id=5]")]
        svc.poll()  # the first look only remembers history
        svc.tg.msgs += [
            msg(2, "HISOBLOVCHI (@Hisoblovchi_Bot) [id=7]", "Salom! N_6019"),
            msg(3, "Zebo [id=8]", "misol bor"),
        ]
        svc.poll()
        batches = svc.store.ready_batches(0, now=datetime.now().timestamp() + 60)
        self.assertEqual([[r["id"] for r in b] for b in batches], [[3]])
        self.assertEqual(len(svc.store.rows("grp", [2])), 1)  # still there as context

    def test_a_channel_post_in_its_group_is_never_answered(self):
        # owner decision of 2026-11-08: the admin's quiz posted as the channel (Ozodbek_ximik11 155862)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        cfg.update(data_dir=tmp.name, chats=["grp"], mirror=[])
        svc = Service(cfg)
        self.addCleanup(svc.store.db.close)
        svc.tg = FakeTg()
        svc.tg.msgs = [msg(1, "Old [id=5]")]
        svc.poll()
        svc.tg.msgs += [
            msg(
                2,
                "KIMYO MASALA YECHISH (@Ozodbekximik11) [id=-1002484898187]",
                "Milliy sertifikat testlari · 9-kun. Javobingizni izohga yozing!",
            ),
            msg(3, "Zebo [id=8]", "shu testni ishlab bering"),
        ]
        svc.poll()
        batches = svc.store.ready_batches(0, now=datetime.now().timestamp() + 60)
        self.assertEqual([[r["id"] for r in b] for b in batches], [[3]])
        self.assertEqual(len(svc.store.rows("grp", [2])), 1)  # still there as context


if __name__ == "__main__":
    unittest.main()
