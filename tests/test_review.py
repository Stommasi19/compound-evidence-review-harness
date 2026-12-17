import json
import os
import unittest
from unittest.mock import patch

import httpx

from evidence_review.config import configured_drafter, configured_verifier
from evidence_review.providers import (
    FallbackVerifier,
    JevVerifier,
    OpenAICompatibleDrafter,
    OpenAICompatibleVerifier,
    UnavailableVerifier,
)
from evidence_review.review import review
from test_evidence import public_repository
from test_gate import REQUEST, CapturingVerifier, FixedDrafter, binding_claim


class ProviderTests(unittest.TestCase):
    def test_model_verifier_uses_selected_tier_and_resolved_evidence(self):
        requests = []
        rows = public_repository().search("Afatinib", "ERK")
        claim = binding_claim("decryptm-afatinib-erk-binding")

        def endpoint(request):
            requests.append(json.loads(request.content))
            answer = {"status": "withheld", "reason": "The binding assay reported no interaction."}
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(answer)}}]})

        with httpx.Client(transport=httpx.MockTransport(endpoint)) as client:
            verifier = OpenAICompatibleVerifier("https://example.com/v1", "claude-haiku-4-5", client=client)
            verdict = verifier.assess(claim, rows[:1], rows)
        state = json.loads(requests[0]["messages"][1]["content"])
        self.assertEqual(requests[0]["model"], "claude-haiku-4-5")
        self.assertEqual(requests[0]["max_completion_tokens"], 512)
        self.assertEqual(state["claim"]["statement"], claim.statement)
        self.assertEqual(len(state["retrieved_context"]), 2)
        self.assertEqual(verdict.verifier, "Model (claude-haiku-4-5)")
        self.assertFalse(verdict.publishable)

    def test_model_verifier_rejects_an_invalid_status(self):
        response = {"choices": [{"message": {"content": '{"status":"approve","reason":"Confirmed."}'}}]}
        with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=response))) as client:
            verifier = OpenAICompatibleVerifier("https://example.com/v1", "small", client=client)
            verdict = verifier.assess(binding_claim("known"), [], [])
        self.assertEqual(verdict.status, "unavailable")
        self.assertFalse(verdict.publishable)

    def test_fallback_runs_for_unavailable_jev_but_preserves_negative_decision(self):
        fallback = CapturingVerifier()
        claim = binding_claim("known")
        available = FallbackVerifier(CapturingVerifier(), fallback)
        rows = public_repository().search("Afatinib", "ERK")
        self.assertEqual(available.assess(claim, [], rows).status, "withheld")
        self.assertEqual(fallback.context, [])

        with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(503))) as client:
            unavailable = FallbackVerifier(JevVerifier("fake", client=client), fallback)
            verdict = unavailable.assess(claim, [], rows)
        self.assertEqual(verdict.fallback_from, "Jev")
        self.assertEqual(fallback.context, rows)

    def test_verifier_selection_and_private_data_boundary(self):
        with patch.dict(os.environ, {"REVIEW_MODEL": "draft", "REVIEW_VERIFIER_MODEL": "small"}, clear=True):
            verifier = configured_verifier()
            self.assertIsInstance(verifier, OpenAICompatibleVerifier)
            self.assertEqual(verifier.model, "small")
            with patch.dict(os.environ, {"TYPESAFE_API_KEY": "fake"}):
                self.assertIsInstance(configured_verifier(), FallbackVerifier)
            with patch.dict(os.environ, {"EVIDENCE_FILE": "lab.csv", "TYPESAFE_API_KEY": "fake"}):
                self.assertIsInstance(configured_verifier(), UnavailableVerifier)
                with patch.dict(os.environ, {"REVIEW_BASE_URL": "http://127.0.0.1:8080/v1"}):
                    self.assertIsInstance(configured_verifier(), OpenAICompatibleVerifier)
        with patch.dict(os.environ, {"REVIEW_MODEL": "draft"}, clear=True):
            self.assertEqual(configured_verifier().model, "draft")
        with patch.dict(os.environ, {
            "REVIEW_MODEL": "claude-draft", "REVIEW_BASE_URL": "https://api.anthropic.com/v1",
            "ANTHROPIC_API_KEY": "claude-test", "OPENAI_API_KEY": "other-test",
        }, clear=True):
            self.assertEqual(configured_drafter().api_key, "claude-test")
            self.assertEqual(configured_verifier().api_key, "claude-test")

    def test_jev_invalid_answer_does_not_pass(self):
        with httpx.Client(transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"answers": {"supported": {"noul": True}}})
        )) as client:
            verifier = JevVerifier("fake", client=client)
            verdict = verifier.assess(binding_claim("known"), [], [])
        self.assertEqual(verdict.status, "unavailable")
        self.assertFalse(verdict.publishable)

    def test_compatible_model_tool_call_and_response(self):
        requests = []
        call = {"id": "t1", "type": "function", "function": {
            "name": "search_evidence", "arguments": json.dumps({"compound": "Afatinib", "protein": "ERK"})
        }}

        def endpoint(request):
            requests.append(json.loads(request.content))
            message = {"content": None, "tool_calls": [call]} if len(requests) == 1 else {
                "content": FixedDrafter().draft(REQUEST, lambda *_: {}).model_dump_json()
            }
            return httpx.Response(200, json={"choices": [{"message": message}]})

        with httpx.Client(transport=httpx.MockTransport(endpoint)) as client:
            drafter = OpenAICompatibleDrafter("https://example.com/v1", "local-compatible", client=client)
            report = review(REQUEST, public_repository(), drafter, CapturingVerifier(), mode="test")
        self.assertEqual(requests[0]["model"], "local-compatible")
        self.assertIn("decryptm-afatinib-erk-binding", requests[1]["messages"][-1]["content"])
        self.assertFalse(report.decisions[0]["publishable"])
