import json
import os
import subprocess
import unittest
from unittest.mock import patch

from evidence_review.config import PACKAGE, public_repository
from evidence_review.mcp_server import create_server
from evidence_review.providers import UnavailableVerifier
from evidence_review.contracts import Claim
from examples.capture_codex import CodexVerifier, codex_env, collect


class CaptureTests(unittest.TestCase):
    def test_login_is_passed_without_provider_settings(self):
        with patch.dict(os.environ, {"CODEX_HOME": "/test", "OPENAI_API_KEY": "test",
                                    "EVIDENCE_FILE": "/private", "REVIEW_MODEL": "other"}, clear=True):
            self.assertEqual(codex_env(), {"CODEX_HOME": "/test"})

    def test_capture_keeps_only_completed_calls_and_final_text(self):
        def item(**values):
            return {"type": "item.completed", "item": values}

        call = item(type="mcp_tool_call", status="completed", server="compound_evidence", tool="search_evidence",
                    arguments={"compound": "Example", "protein": "Target"},
                    result={"structured_content": {"records": [], "matched": 0}})
        final = item(type="agent_message", phase="final_answer", text="No observations.")
        done = {"type": "turn.completed"}
        with patch("builtins.print"):
            result = collect("Question?", [item(type="agent_message", phase="commentary", text="private"),
                                           call, final, done])
            self.assertEqual(result["answer"], "No observations.")
            self.assertNotIn("private", json.dumps(result))
            self.assertEqual(result["calls"][0]["result"]["matched"], 0)
            for events in ([call, final], [call, done], [final, done]):
                with self.assertRaises(RuntimeError):
                    collect("Question?", events)
            call["item"]["status"] = "failed"
            with self.assertRaises(RuntimeError):
                collect("Question?", [call, final, done])

    def test_verification_is_isolated_and_fails_closed(self):
        repo = public_repository()
        records = repo.search("M-1121", "Menin")
        claim = Claim(statement="Menin decreases on chromatin.", compound="M-1121", protein="Menin",
                      kind="cellular_response", evidence_ids=[records[0].evidence_id])
        verifier = CodexVerifier()
        with patch("examples.capture_codex.subprocess.run") as run:
            run.return_value.stdout = '{"status":"supported","reason":"Reported in the chromatin fraction."}'
            self.assertTrue(verifier.assess(claim, records[:1], records).publishable)
            args, options = run.call_args
            self.assertNotIn("compound_evidence", " ".join(args[0]))
            supplied = json.loads(options["input"].split("\n\n")[-1])
            self.assertEqual(len(supplied["cited_evidence"]), 1)
            self.assertEqual(len(supplied["retrieved_context"]), 2)
            self.assertNotIn("answer", supplied)
            run.return_value.stdout = "yes"
            self.assertEqual(verifier.assess(claim, records, records).status, "unavailable")
            run.side_effect = subprocess.TimeoutExpired("codex", 90)
            self.assertEqual(verifier.assess(claim, records, records).status, "unavailable")


class RecordedSessions(unittest.IsolatedAsyncioTestCase):
    async def test_recorded_calls_match_the_public_server_and_ledger(self):
        server = create_server(repository=public_repository(), verifier=UnavailableVerifier())
        for key in ("stat6", "dasatinib"):
            run = json.loads((PACKAGE / "web" / f"codex-{key}.json").read_text())
            seen = set()
            verdicts = set()
            for call in run["calls"]:
                tool, args, result = call["tool"], call["arguments"], call["result"]
                _, offline = await server.call_tool(tool, args)
                if tool == "search_evidence":
                    seen.update(row["evidence_id"] for row in offline["records"])
                if tool == "get_source":
                    self.assertIn(args["evidence_id"], seen)
                if tool == "verify_claim":
                    self.assertTrue(set(args["evidence_ids"]) <= seen)
                    self.assertEqual(result["publishable"], result["status"] == "supported")
                    verdicts.add(result["status"])
                    if offline["status"] == "unavailable":
                        # Recompute the context without pretending to reproduce a model's judgment.
                        self.assertEqual(result["verifier"], "Codex")
                        self.assertEqual(result["revision"], offline["revision"])
                        self.assertEqual(result["evidence"], offline["evidence"])
                        continue
                self.assertEqual(result, offline)
            self.assertTrue({"supported", "withheld"} <= verdicts)
