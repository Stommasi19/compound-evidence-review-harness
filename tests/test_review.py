import json
import unittest

import httpx

from evidence_review.providers import JevVerifier, OpenAICompatibleDrafter
from evidence_review.review import review
from test_evidence import public_repository
from test_gate import REQUEST, CapturingVerifier, FixedDrafter, binding_claim


class ProviderTests(unittest.TestCase):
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
