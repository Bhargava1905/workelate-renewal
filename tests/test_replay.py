"""Regression checks for clock boundaries, access, and duplicate replays."""

from contextlib import contextmanager
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from renewal.__main__ import DEFAULT_INPUT
from renewal.engine import RenewalEngine
from renewal.replay import ReplayService
from renewal.storage import Snapshot, parse_time


def moment(time):
    return f"2026-12-14T{time}+05:30"


@contextmanager
def changed_folder(*updates):
    with tempfile.TemporaryDirectory() as work:
        folder = Path(work)
        for path in DEFAULT_INPUT.glob("*.jsonl"):
            if path.name != "checks.jsonl":
                shutil.copyfile(path, folder / path.name)
        for name, record_id, fields in updates:
            path = folder / f"{name}.jsonl"
            data = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
            next(row for row in data if row["id"] == record_id).update(fields)
            path.write_text("".join(json.dumps(row) + "\n" for row in data), encoding="utf-8")
        yield folder


class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snapshot = Snapshot.from_folder(DEFAULT_INPUT)
        cls.addClassCleanup(cls.snapshot.close)
        cls.replay = ReplayService(cls.snapshot, DEFAULT_INPUT)

    def test_presets_and_custom_clock_recompute_the_case(self):
        states = [self.replay.state(at=step["at"]) for step in self.replay.checkpoints]
        self.assertEqual([s["at"][11:16] for s in states], ["16:12", "16:24", "16:36", "16:43", "16:48", "17:01"])
        self.assertEqual([s["answer"]["next"]["action"] for s in states],
                         ["request_hold", "request_hold", "request_hold", "review_price", "closed", "closed"])
        before_mail = self.replay.state(at=moment("16:28"))
        at_mail = self.replay.state(at=moment("16:31"))
        self.assertEqual(before_mail["answer"]["price"]["quote"], states[0]["answer"]["price"]["quote"])
        self.assertNotEqual(at_mail["answer"]["price"]["quote"], before_mail["answer"]["price"]["quote"])
        finance_only = self.replay.state(at=moment("16:39"))
        self.assertFalse(finance_only["answer"]["approval"]["cleared"])
        self.assertEqual(next(change for change in finance_only["changes"] if change["field"] == "Finance vote")["after"], "Cleared")
        self.assertIsNone(self.replay.state(at=moment("16:46:59"))["answer"]["followup"]["receipt"])
        self.assertIsNotNone(self.replay.state(at=moment("16:47"))["answer"]["followup"]["receipt"])
        self.assertEqual(self.replay.state(at=moment("16:12")), states[0])
        for state in [*states, before_mail, at_mail, finance_only]:
            for item in [*state["timeline"], *state["evidence"]]:
                self.assertLessEqual(parse_time(item["at"]), parse_time(state["at"]))
        self.assertNotIn("x1621e74b446a", json.dumps(states[0]))

    def test_briefing_calculates_money_and_safe_previews(self):
        state = self.replay.state()
        figures = state["financials"]
        self.assertEqual((figures["original"], figures["current"]), (4_800_000, 5_280_000))
        self.assertEqual((figures["fleet_bps"], figures["recurring_bps"]), (800, 1000))
        self.assertEqual((figures["mandatory_dispatch"], figures["one_time"], figures["year_one"]),
                         (105_600, 120_000, 5_928_000))
        self.assertEqual(state["deadline"]["remaining_seconds"], 48 * 60)
        self.assertIn("Arjun Mehta", state["reminder"]["message"])
        self.assertIn("5:00 PM IST", state["reminder"]["message"])
        self.assertIn("does not constitute acceptance", state["draft"]["body"])
        self.assertNotIn("58,08,000", json.dumps(state["draft"]))
        self.assertEqual(self.replay.state(at=moment("16:48"))["reminder"]["action"], "cancel")
        self.assertIsNone(self.replay.state(at=moment("16:48"))["draft"])

    def test_financial_breakdown_follows_amended_source_values(self):
        rows = self.snapshot.rows("documents", id="xd45d4a1e193d", org="TW")
        text = rows[0]["text"].replace("INR 8,800", "INR 10,000")
        self.assertNotEqual(text, rows[0]["text"])
        with changed_folder(("documents", "xd45d4a1e193d", {"text": text})) as folder:
            with Snapshot.from_folder(folder) as snapshot:
                figures = ReplayService(snapshot, folder).state()["financials"]
                self.assertEqual(figures["fleet_bps"], 800)
                self.assertEqual(figures["mandatory_dispatch"], 120_000)
                self.assertEqual(figures["recurring"], 5_822_400)

    def test_duplicate_replay_requires_a_visible_handoff(self):
        with self.assertRaises(ValueError):
            self.replay.duplicate_check(at=moment("16:12"))
        proof = self.replay.duplicate_check(at=moment("16:24"))
        self.assertTrue(proof["same_decision"])
        self.assertEqual(proof["identical_events"], 2)
        self.assertEqual(proof["stored_events"], 1)
        self.assertEqual(proof["previous_visible_reminders"], 1)
        self.assertEqual(proof["visible_reminders"], 1)
        self.assertTrue(proof["ledger_unchanged"])
        self.assertEqual(proof["reminder_action"], "replace")

    def test_denied_viewer_gets_no_task_details(self):
        state = ReplayService(self.snapshot, DEFAULT_INPUT, "x1c2d4486a21a").state()
        self.assertTrue(state["denied"])
        self.assertTrue(all(value is None for key, value in state["answer"].items() if key != "q"))
        for key in ("timeline", "evidence", "checkpoints", "changes"):
            self.assertEqual(state[key], [])
        for key in ("title", "org", "viewer", "task_id"):
            self.assertIsNone(state["case"][key])
        self.assertIsNone(state["draft"])

    def test_access_revocation_applies_at_its_exact_instant(self):
        revoke = {"id": "test-revoke", "org": "TW", "room": "room0d8cfacf8903", "viewer": "xaa10b75e30fd",
                  "state": "revoke", "at": moment("16:30")}
        with Snapshot.from_folder(DEFAULT_INPUT, extra_rows={"access": [revoke]}) as snapshot:
            replay = ReplayService(snapshot, DEFAULT_INPUT)
            self.assertFalse(replay.state(at=moment("16:29:59"))["denied"])
            denied = replay.state(at=moment("16:30"))
            self.assertTrue(denied["denied"])
            self.assertEqual(denied["timeline"], [])
            self.assertEqual(denied["evidence"], [])
            self.assertIsNone(denied["financials"])
            self.assertIsNone(denied["deadline"])
            self.assertIsNone(denied["reminder"])

    def test_cross_organisation_mail_cannot_prove_the_hold(self):
        state = self.replay.state()
        self.assertIsNone(state["answer"]["followup"]["receipt"])
        self.assertNotIn("x987d3c8e69cb", json.dumps(state))

    def test_invalid_mail_and_comparison_task_are_explained(self):
        rejected = {row["source_id"]: row for row in self.replay.state()["evidence"] if row["kind"] == "rejected"}
        self.assertIn("different address", rejected["x5b4e22c39057"]["detail"])
        self.assertIn("sender was neither", rejected["x4c1a9cfbfebc"]["detail"])
        self.assertIn("bounced", rejected["xae6c6cc6e6b2"]["detail"])
        self.assertIn("comparison task", rejected["x325ac0a4d6ce"]["detail"])
        self.assertIn("Cost comparison", rejected["x325ac0a4d6ce"]["excerpt"])

    def test_on_time_delivery_still_requires_correct_address_and_sender(self):
        for changes, reason in (
            ({"to": "desk@copperleaf.example"}, "different address"),
            ({"sender": "arjun.mehta.cceb75b3@tamarind.example"}, "sender was neither"),
        ):
            with self.subTest(changes=changes), changed_folder(("mail", "x1621e74b446a", changes)) as folder:
                with Snapshot.from_folder(folder) as snapshot:
                    state = ReplayService(snapshot, folder).state(at=moment("16:47"))
                    self.assertIsNone(state["answer"]["followup"]["receipt"])
                    item = next(row for row in state["evidence"] if row["source_id"] == "x1621e74b446a")
                    self.assertIn(reason, item["detail"])

    def test_accepted_and_proposed_handoffs_differ(self):
        before = self.replay.state(at=moment("16:19:59"))
        accepted = self.replay.state(at=moment("16:20"))
        self.assertEqual(before["owner_name"], "Arjun Mehta")
        self.assertIsNone(before["answer"]["followup"]["handoff"])
        self.assertEqual(accepted["owner_name"], "Nisha Paul")
        self.assertEqual(accepted["answer"]["next"]["reminder"], "replace")

    def test_approvals_do_not_carry_forward_to_another_quote(self):
        before = self.replay.state(at=moment("16:30"))["answer"]
        new_quote = self.replay.state(at=moment("16:31"))["answer"]
        finance_only = self.replay.state(at=moment("16:41:59"))["answer"]
        cleared = self.replay.state(at=moment("16:42"))["answer"]
        self.assertIsNotNone(before["approval"]["finance"])
        self.assertIsNone(new_quote["approval"]["finance"])
        self.assertIsNone(new_quote["approval"]["vp"])
        self.assertIsNotNone(finance_only["approval"]["finance"])
        self.assertFalse(finance_only["approval"]["cleared"])
        self.assertTrue(cleared["approval"]["cleared"])
        self.assertIsNone(cleared["followup"]["receipt"])

    def test_withdrawn_quote_disappears_from_visible_evidence(self):
        with changed_folder(("documents", "x35ec18e5b3f6", {"access_ends": moment("16:44")})) as folder:
            with Snapshot.from_folder(folder) as fresh:
                replay = ReplayService(fresh, folder)
                before = replay.state(at=moment("16:43"))
                self.assertEqual(before["answer"]["price"]["quote"], "x35ec18e5b3f6")
                withdrawn = replay.state(at=moment("16:44"), compare_to=moment("16:43"))
                self.assertNotIn("x35ec18e5b3f6", json.dumps(withdrawn))
                self.assertNotIn("x0ad7447ef945", json.dumps(withdrawn))
                clearance = next(row for row in withdrawn["changes"] if row["field"] == "Price clearance")
                self.assertEqual(clearance["before"], "Previous quote unavailable")
                self.assertIsNotNone(replay.state(at=moment("16:47"))["answer"]["followup"]["receipt"])

    def test_draft_without_effective_time_does_not_enter_the_briefing(self):
        with changed_folder(("documents", "xcea795a80f20", {"effective": None})) as folder:
            with Snapshot.from_folder(folder) as snapshot:
                state = ReplayService(snapshot, folder).state()
                self.assertEqual(state["answer"]["price"]["quote"], "xd45d4a1e193d")
                self.assertNotIn("xcea795a80f20", json.dumps(state))

    def test_delivery_at_the_exact_cutoff_expires(self):
        with changed_folder(("mail", "x1621e74b446a", {"at": moment("17:00")})) as folder:
            with Snapshot.from_folder(folder) as fresh:
                replay = ReplayService(fresh, folder)
                before = replay.state(at=moment("16:59:59"))
                self.assertEqual(before["deadline"]["remaining_seconds"], 1)
                self.assertEqual(before["answer"]["followup"]["state"], "overdue")
                expired = replay.state(at=moment("17:00"))
                self.assertEqual(expired["deadline"]["remaining_seconds"], 0)
                self.assertIsNone(expired["answer"]["followup"]["receipt"])
                self.assertEqual(expired["answer"]["followup"]["state"], "expired")
                self.assertEqual(expired["answer"]["next"]["action"], "escalate")

    def test_incremental_cutoff_matches_reload_and_restores_snapshot(self):
        with changed_folder(("documents", "x35ec18e5b3f6", {"access_ends": moment("16:43")})) as folder:
            with Snapshot.from_folder(folder) as updated:
                expected = ReplayService(updated, folder).state(at=moment("16:43"))["answer"]
        question = self.replay.question_at(parse_time(moment("16:43")))
        engine = RenewalEngine(self.snapshot)
        original = engine.evaluate(question).answer
        with self.assertRaisesRegex(RuntimeError, "abort trial"):
            with self.snapshot.temporary_quote_cutoff("TW", "room0d8cfacf8903", "x35ec18e5b3f6", question["at"]):
                self.assertEqual(engine.evaluate(question).answer, expected)
                raise RuntimeError("abort trial")
        self.assertEqual(engine.evaluate(question).answer, original)
