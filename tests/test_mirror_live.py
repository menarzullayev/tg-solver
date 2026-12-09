"""2026-11-20: the mirror list can change without a restart (mirror_users.json, `.mirror` command, tools/mirror.py)."""

import tempfile
import unittest
from pathlib import Path

from test_mirror import FakeTg, msg
from tgsolver.modules.storage.infrastructure import mirror


class ParseWhoTest(unittest.TestCase):
    def test_forms(self):
        p = mirror.parse_who
        self.assertEqual(p("@Strawberry_girl"), ("name", "strawberry_girl"))
        self.assertEqual(p("https://t.me/abcde"), ("name", "abcde"))
        self.assertEqual(p("9286777306"), ("id", 9286777306))
        for bad in ("", "ab", "@a b", "12", "http://x.com/abcd", None):
            self.assertIsNone(p(bad), bad)


class LiveListTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.tg = FakeTg(tmp.name)
        self.tg.resolve = {"data": {"id": 555000111, "first_name": "Ali"}}
        orig = self.tg.call

        def call(tool, args, timeout=120):
            if tool == "resolve_username":
                self.tg.calls.append((tool, args))
                return self.tg.resolve
            return orig(tool, args, timeout)

        self.tg.call = call
        self.m = mirror.Mirror(
            [], tmp.name, Path(tmp.name) / "s.db", client=lambda s: self.tg, default_server="srv"
        )
        self.addCleanup(self.m.close)

    def test_an_added_name_is_watched_without_a_restart(self):
        self.m.tick()
        self.assertEqual(self.m.entries, [])
        self.assertIn("qo'shildi", mirror.add_user(self.dir, "@Ali_x1", "Ali"))
        self.tg.msgs = [msg(1, "Ali [id=555000111]", media="photo")]
        self.m.tick()  # first look: history only
        self.assertEqual([(e["chat"], e["label"]) for e in self.m.entries], [(555000111, "Ali")])
        self.tg.msgs.append(msg(2, "Ali [id=555000111]", media="photo"))
        self.m.tick()
        self.assertEqual(len(self.tg.sends()), 1)

    def test_a_removed_name_stops_being_watched(self):
        mirror.add_user(self.dir, "@Ali_x1")
        self.m.tick()
        self.assertEqual(len(self.m.entries), 1)
        mirror.remove_user(self.dir, "@Ali_x1")
        self.m.tick()
        self.assertEqual(self.m.entries, [])

    def test_an_unknown_name_is_retried_and_does_not_stop_the_tick(self):
        self.tg.resolve = {"ok": False}
        mirror.add_user(self.dir, "@nobody1")
        self.m.tick()
        self.assertEqual(self.m.entries, [])
        self.tg.resolve = {"data": {"id": 777000222}}
        self.m.tick()
        self.assertEqual([e["chat"] for e in self.m.entries], [777000222])

    def test_a_numeric_id_needs_no_lookup(self):
        mirror.add_user(self.dir, "9286777306", "w.n")
        self.m.tick()
        self.assertEqual([(e["chat"], e["label"]) for e in self.m.entries], [(9286777306, "w.n")])
        self.assertNotIn("resolve_username", [t for t, _ in self.tg.calls])

    def test_duplicates_bad_input_and_unknown_removal(self):
        mirror.add_user(self.dir, "@Ali_x1")
        self.assertIn("allaqachon", mirror.add_user(self.dir, "ali_x1"))
        self.assertIn("Yozilishi", mirror.add_user(self.dir, "???"))
        self.assertIn("yo'q", mirror.remove_user(self.dir, "@nobody1"))
        self.assertIn("ali_x1", mirror.describe(self.dir))


if __name__ == "__main__":
    unittest.main()


from test_control import ControlTest  # noqa: E402


class MirrorCommandTest(ControlTest):
    def test_add_list_and_del_from_saved_messages(self):
        answer, _ = self.say(".mirror add @Ali_x1 Ali")
        self.assertIn("qo'shildi", answer)
        answer, _ = self.say(".mirror list")
        self.assertIn("Ali", answer)
        answer, _ = self.say(".mirror del @Ali_x1")
        self.assertIn("olib tashlandi", answer)
        answer, _ = self.say(".mirror add")
        self.assertIn("Yozilishi", answer)
