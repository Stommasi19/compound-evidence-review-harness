import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from evidence_review.config import PACKAGE, recorder_repository
from examples import evaluate_agent as evaluation
from examples.capture_codex import collect


def stat6_run():
    # Reuse genuine MCP calls for exercising the scorer, never as experiment results.
    run = json.loads((PACKAGE / "web/codex-stat6.json").read_text())
    case = evaluation.CASES["stat6"]
    run.update(question=case.question, instructions=evaluation.prompt("tools"), answer=json.dumps({
        "decision": "not_established", "evidence_ids": list(case.required),
        "summary": "The structure identifies the control compound only.",
    }))
    return run


class EvaluationTests(unittest.TestCase):
    def test_published_comparison_has_complete_pairs_and_reproducible_counts(self):
        data = json.loads(evaluation.PUBLISHED.read_text(encoding="utf-8"))
        with recorder_repository() as repo:
            self.assertEqual(data["dataset_revision"], repo.revision)
        self.assertTrue(evaluation.prompt("skill", original=True).endswith(evaluation.PROMPT))
        with patch("builtins.print"):
            evaluation.report(data)
        for arm, correct, checked in (("tools", 12, 1), ("skill", 11, 9)):
            scores = [evaluation.score(evaluation.CASES[r["case"]], r)
                      for r in data["runs"] if r["arm"] == arm]
            self.assertEqual(sum(s["decision"] for s in scores), correct)
            self.assertEqual(sum(s.get("checked", False) for s in scores), checked)
            self.assertEqual(sum("checked" in s for s in scores), 10)
        data["runs"][-1] = data["runs"][0]
        with self.assertRaises(ValueError):
            evaluation.report(data)

    def test_prompts_share_the_output_contract_and_do_not_supply_answers(self):
        baseline = evaluation.prompt("tools")
        guided = evaluation.prompt("skill")
        self.assertTrue(guided.endswith(baseline))
        self.assertNotIn("verify_claim", baseline)
        self.assertIn("verify_claim", guided)
        with recorder_repository() as repo:
            for case in evaluation.CASES.values():
                for eid in case.required + case.optional:
                    self.assertIsNotNone(repo.get(eid))
                    self.assertNotIn(eid, guided)
                if case.empty_search:
                    self.assertFalse(repo.search(*case.empty_search))

    def test_score_separates_correct_decision_from_citations_and_tool_behavior(self):
        case = evaluation.CASES["stat6"]
        run = stat6_run()
        observations = evaluation.observe(run, case, "tools")
        self.assertTrue(all(evaluation.score(case, observations).values()))
        # The first checked claim cites another compound's structure and is withheld.
        run["calls"] = run["calls"][:7]
        result = evaluation.score(case, evaluation.observe(run, case, "tools"))
        self.assertTrue(result["decision"] and result["citations"])
        self.assertFalse(result["checked"])
        observations["answer"]["evidence_ids"].append("made-up")
        self.assertFalse(evaluation.score(case, observations)["citations"])
        observations["answer"]["decision"] = "established"
        self.assertFalse(evaluation.score(case, observations)["decision"])

    def test_verification_cannot_use_later_opens_or_unavailable_verdicts(self):
        case = evaluation.CASES["stat6"]
        run = stat6_run()
        calls = run["calls"]
        run["calls"] = calls[:2] + calls[6:] + calls[2:6]
        result = evaluation.observe(run, case, "tools")
        self.assertTrue(result["opened"])
        self.assertFalse(result["checked_after_open"])
        run["calls"] = calls
        calls[7]["result"].update(status="unavailable", publishable=False)
        result = evaluation.observe(run, case, "tools")
        self.assertEqual(result["verdicts"][1]["status"], "unavailable")
        self.assertFalse(evaluation.score(case, result)["checked"])

    def test_tampered_source_or_wrong_experiment_arm_fails_offline(self):
        run = stat6_run()
        case = evaluation.CASES["stat6"]
        with self.assertRaises(ValueError):
            evaluation.observe(run, case, "skill")
        run["calls"][2]["result"]["record"]["observation"] = "Changed after capture"
        with self.assertRaises(ValueError):
            evaluation.observe(run, case, "tools")

    def test_empty_search_requires_the_right_pair_and_no_fabricated_citations(self):
        case = evaluation.CASES["missing"]
        run = stat6_run()
        run.update(question=case.question, answer=json.dumps({
            "decision": "no_records", "summary": "No local observations.", "evidence_ids": [],
        }))
        run["calls"] = [{
            "tool": "search_evidence", "arguments": {"compound": "Afatinib", "protein": "STAT6"},
            "result": {"matched": 0, "records": []},
        }]
        self.assertEqual(evaluation.score(case, evaluation.observe(run, case, "tools")),
                         {"decision": True, "search": True, "citations": True})
        run["calls"][0]["arguments"]["protein"] = "Menin"
        self.assertFalse(evaluation.observe(run, case, "tools")["empty_pair"])
        run["calls"][0]["result"] = {"error": "request failed"}
        self.assertFalse(evaluation.observe(run, case, "tools")["empty_pair"])

    def test_no_tool_call_and_malformed_answer_still_count(self):
        case = evaluation.CASES["control"]
        events = [{"type": "item.completed", "item": {
            "type": "agent_message", "phase": "final_answer", "text": "Maybe.",
        }}, {"type": "turn.completed"}]
        run = collect(case.question, events, evaluation.prompt("tools"), require_tools=False)
        result = evaluation.observe(run, case, "tools")
        self.assertIsNone(result["answer"])
        self.assertFalse(any(evaluation.score(case, result).values()))

    def test_record_balances_order_pins_model_and_rejects_incomplete_pairs(self):
        cases = {"stat6": evaluation.CASES["stat6"]}

        def fake_capture(question, *, instructions, model, require_tools):
            self.assertFalse(require_tools)
            run = stat6_run()
            run.update(instructions=instructions, model=model, verifier_instructions=evaluation.CHECK)
            return run

        with TemporaryDirectory() as tmp, patch.object(evaluation, "CASES", cases), patch(
            "examples.evaluate_agent.capture", side_effect=fake_capture
        ) as capture, patch("builtins.print"):
            folder = Path(tmp) / "runs"
            evaluation.record(folder, "test-model", 2)
            self.assertEqual([c.kwargs["instructions"] for c in capture.call_args_list],
                             [evaluation.prompt(a) for a in ("tools", "skill", "skill", "tools")])
            data = evaluation.read_runs(folder, 2)
            self.assertEqual(data["model"], "test-model")
            evaluation.report(data)
            with self.assertRaises(FileExistsError):
                evaluation.record(folder, "test-model", 2)
            path = folder / "2-stat6-tools.json"
            changed = json.loads(path.read_text())
            changed["model"] = "different"
            path.write_text(json.dumps(changed))
            with self.assertRaises(ValueError):
                evaluation.read_runs(folder, 2)
            path.unlink()
            with self.assertRaises(FileNotFoundError):
                evaluation.read_runs(folder, 2)
