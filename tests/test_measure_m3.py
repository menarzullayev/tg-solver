"""tools/measure_m3.py (M3): the copied triage constants must equal the service's, the input must be
rebuilt like the service builds it, the budget cap must stop the run, and the tool must not reach Telegram."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from rawsql import raw

from tgsolver import service
from tgsolver.modules.storage.infrastructure.store import Store
from tools import measure_m3 as m3

SRC = Path(m3.__file__).read_text(encoding="utf-8")


def case(n=1, prod="ignored", images=(), first_look=False, stratum="ignored"):
    return {
        "case": n,
        "chat": "g",
        "ids": [n],
        "prod": prod,
        "stratum": stratum,
        "n_images": len(images),
        "images": list(images),
        "first_look": first_look,
        "text_with_images": "<chat>\nNEW id=1: x\n</chat>",
        "text_no_images": "<chat>\nNEW id=1: x\n</chat>",
        "has_text": True,
        "has_digit_or_q": False,
        "own_image": False,
    }


def rec(gold, haiku, sonnet, prod="replied", n_images=0, stratum="replied", cost=0.01):
    one = lambda k: {"kind": k, "cost": cost, "seconds": 1.0, "calls": [{}], "error": None}
    return {
        "case": 1,
        "stratum": stratum,
        "prod": prod,
        "n_images": n_images,
        "first_look": False,
        "has_digit_or_q": True,
        "has_text": True,
        "gold": {"label": gold, "cost": 0.05, "seconds": 1, "error": None},
        "haiku": one(haiku),
        "sonnet": one(sonnet),
    }


class SameAsService(unittest.TestCase):
    def test_schemas_and_note_are_the_services_own(self):
        self.assertEqual(m3.TRIAGE_SCHEMA, service.TRIAGE_SCHEMA)
        self.assertEqual(m3.FIRST_LOOK_SCHEMA, service.FIRST_LOOK_SCHEMA)
        self.assertEqual(m3.FIRST_LOOK_NOTE, service.FIRST_LOOK_NOTE)

    def test_is_image_matches_the_service(self):
        for media in ("photo", "document:a.png", "document:a.pdf", "video", None, ""):
            self.assertEqual(m3.is_image(media), service.is_image(media))

    def test_chat_text_equals_service_chat_text(self):
        with tempfile.TemporaryDirectory() as d:
            store = Store(Path(d) / "s.db")
            rows = [
                ("g", 1, 7, "A (@a) [id=7]", 1000.0, "salom", None, None, "done"),
                ("g", 2, 8, "Own", 1010.0, "javob", None, 1, "me"),
                ("g", 3, 9, "Boss", 1020.0, "x", "photo", None, "done"),
                ("g", 4, 7, "A (@a) [id=7]", 1100.0, "2x+3=7 ?", "photo", 3, "new"),
            ]
            for row in rows:
                raw(store, "INSERT INTO messages VALUES (?,?,?,?,?,?,?,?,?)", row)
            context, batch = store.context("g", 4, 15), store.rows("g", [4])
            owners = {8, 9}
            images = [(3, "p"), (4, "q")]
            fake = SimpleNamespace(store=store, owners=owners)
            self.assertEqual(
                m3.chat_text(store, owners, context, batch, images),
                service.Service.chat_text(fake, context, batch, images),
            )
            self.assertIn(
                "[ANSWERED by group owner]", m3.chat_text(store, owners, context, batch, images)
            )
            self.assertIn(
                "GROUP OWNER (second account)", m3.chat_text(store, owners, context, batch, [])
            )
            store.db.close()


class Cascade(unittest.TestCase):
    def test_first_look_without_photos_then_full_call_with_photos(self):
        seen = []

        def call(model, effort, budget, system, text, schema, images=(), timeout=0):
            seen.append((model, effort, budget, schema is m3.FIRST_LOOK_SCHEMA, list(images)))
            out = {
                "kind": "needs_image" if schema is m3.FIRST_LOOK_SCHEMA else "task",
                "reason": "",
                "reply_to_id": 1,
                "summary": "",
            }
            return {"out": out, "cost": 0.01, "seconds": 1.0, "error": None}

        r = m3.candidate(case(images=["a.jpg"], first_look=True), "haiku", "low", 0.05, call)
        self.assertEqual(r["kind"], "task")
        self.assertTrue(r["escalated"])
        self.assertEqual(seen[0][4], [])  # first look: no photos
        self.assertTrue(seen[0][3])
        self.assertEqual(seen[1][4], ["a.jpg"])  # then the photos
        self.assertEqual(seen[0][1:3], ("low", 0.05))

    def test_first_look_answer_is_final_when_it_does_not_need_the_image(self):
        def call(model, effort, budget, system, text, schema, images=(), timeout=0):
            return {
                "out": {"kind": "none", "reason": "", "reply_to_id": 1, "summary": ""},
                "cost": 0.01,
                "seconds": 1.0,
                "error": None,
            }

        r = m3.candidate(case(images=["a.jpg"], first_look=True), "haiku", "low", 0.05, call)
        self.assertEqual((r["kind"], r["escalated"], len(r["calls"])), ("none", False, 1))

    def test_a_failed_call_is_a_failure_not_a_none(self):
        def call(*a, **k):
            return {"out": None, "cost": 0.02, "seconds": 1.0, "error": "error_max_budget_usd"}

        r = m3.candidate(case(), "haiku", "low", 0.05, call)
        self.assertIsNone(r["kind"])
        self.assertEqual(r["error"], "error_max_budget_usd")
        self.assertEqual(r["cost"], 0.02)


class RunnerSafety(unittest.TestCase):
    def test_child_env_has_no_anthropic_or_claude_vars(self):
        import os

        os.environ["ANTHROPIC_API_KEY"], os.environ["CLAUDE_CONFIG_DIR"] = "x", "y"
        try:
            env = m3.clean_env()
        finally:
            del os.environ["ANTHROPIC_API_KEY"], os.environ["CLAUDE_CONFIG_DIR"]
        self.assertFalse([k for k in env if k.startswith(("ANTHROPIC_", "CLAUDE_"))])

    def test_command_has_no_tools_no_mcp_effort_and_budget(self):
        cmd = m3.build_cmd("haiku", {"type": "object"}, "low", 0.05, "p.md")
        self.assertEqual(cmd[cmd.index("--tools") + 1], "")
        self.assertEqual(cmd[cmd.index("--effort") + 1], "low")
        self.assertEqual(cmd[cmd.index("--max-budget-usd") + 1], "0.05")
        self.assertIn("--strict-mcp-config", cmd)
        self.assertEqual(cmd[cmd.index("--setting-sources") + 1], "")

    def test_the_tool_cannot_reach_telegram_or_write_the_live_db(self):
        body = SRC[SRC.index("FORBIDDEN = (") :]
        body = body[body.index(")\n") + 2 :]
        self.assertEqual([t for t in m3.FORBIDDEN if t in body], [])
        self.assertIn("?mode=ro", SRC)  # the live db is opened read-only, and only to copy it


class Budget(unittest.TestCase):
    def test_run_stops_at_the_cap_and_resumes_without_repeating(self):
        calls = []

        def call(model, effort, budget, system, text, schema, images=(), timeout=0):
            calls.append(model)
            out = (
                {"label": "task", "reason": "", "reply_to_id": 1, "summary": ""}
                if schema is m3.GOLD_SCHEMA
                else {"kind": "task", "reason": "", "reply_to_id": 1, "summary": ""}
            )
            return {"out": out, "cost": 0.5, "seconds": 0.1, "error": None}

        with tempfile.TemporaryDirectory() as d:
            res = Path(d) / "results.jsonl"
            cases = [case(n) for n in range(1, 7)]
            spent, aborted = m3.run(cases, res, cap=3.0, workers=1, call=call, reserve=0.5)
            ran = [json.loads(l)["case"] for l in res.read_text().splitlines()]
            self.assertLessEqual(spent, 3.0)  # 1.5 per case: two cases fit under the cap
            self.assertEqual(ran, [1, 2])
            self.assertEqual(aborted, [3, 4, 5, 6])
            n_calls = len(calls)
            m3.run(cases, res, cap=100.0, workers=1, call=call, limit=1)
            self.assertEqual(
                [json.loads(l)["case"] for l in res.read_text().splitlines()], [1, 2, 3]
            )
            self.assertEqual(len(calls) - n_calls, 3)  # only case 3 ran: gold + haiku + sonnet

    def test_an_exception_is_recorded_not_hidden(self):
        def call(*a, **k):
            raise RuntimeError("boom")

        with tempfile.TemporaryDirectory() as d:
            res = Path(d) / "r.jsonl"
            m3.run([case(1)], res, cap=5.0, workers=1, call=call)
            r = json.loads(res.read_text())
            self.assertIn("boom", r["gold"]["error"])
            self.assertIsNone(r["haiku"]["kind"])


class Analysis(unittest.TestCase):
    def test_a_missed_task_and_a_false_job_are_counted_against_gold(self):
        rows = [
            rec("task", "none", "task"),
            rec("check", "check", "check"),
            rec("chatter", "task", "none"),
            rec("ad", "none", "none"),
            rec("needs_image", "none", "none"),
        ]
        for i, r in enumerate(rows):
            r["case"] = i + 1
        s = m3.summarize(rows)
        self.assertEqual((s["gold_actionable"], s["gold_none"]), (2, 3))
        self.assertEqual((s["haiku"]["missed"], s["haiku"]["false"]), (1, 1))
        self.assertEqual((s["sonnet"]["missed"], s["sonnet"]["false"]), (0, 0))
        self.assertEqual(s["haiku"]["missed_ids"], [1])
        self.assertEqual(s["haiku_miss_sonnet_catch"], [1])
        self.assertEqual(s["haiku"]["kind_agree"], 3)

    def test_failed_calls_are_left_out_of_the_comparison(self):
        bad = rec("task", None, "task")
        s = m3.summarize([bad, rec("task", "task", "task")])
        self.assertEqual((s["n_total"], s["n_usable"], s["failed"]["haiku"]), (2, 1, 1))

    def test_production_ignored_is_none_everything_else_is_actionable(self):
        rows = [
            rec("task", "task", "task", prod="ignored"),
            rec("chatter", "none", "none", prod="replied"),
            rec("task", "task", "task", prod="skipped_answered"),
        ]
        p = m3.summarize(rows)["prod_all"]
        self.assertEqual((p["missed"], p["false"], p["agree"]), (1, 1, 1))
        self.assertEqual(m3.summarize(rows)["prod_triaged"]["n"], 2)

    def test_cascade_policy_never_looks_at_gold_and_costs_more_than_haiku_only(self):
        rows = [rec("task", "none", "task"), rec("chatter", "none", "none")]
        pol = m3.summarize(rows)["policies"]
        self.assertEqual(pol["Haiku only"]["missed"], 1)
        self.assertEqual(pol["Haiku, Sonnet when Haiku says none"]["missed"], 0)
        self.assertGreater(
            pol["Haiku, Sonnet when Haiku says none"]["cost_mean"], pol["Haiku only"]["cost_mean"]
        )

    def test_report_holds_no_message_text(self):
        rows = [rec("task", "none", "task")]
        md = m3.render_md(
            m3.summarize(rows, {"ignored": 10, "replied": 5}),
            {"date": "2026-11-17", "quota": {"ignored": 1}, "eligible": {"ignored": 10}},
        )
        self.assertIn("unverified model label", md)
        self.assertNotIn("<chat>", md)

    def test_wilson_interval_contains_the_estimate(self):
        lo, hi = m3.wilson(3, 20)
        self.assertLess(lo, 0.15)
        self.assertGreater(hi, 0.15)
        self.assertEqual(m3.wilson(0, 0), (0.0, 0.0))


if __name__ == "__main__":
    unittest.main()
