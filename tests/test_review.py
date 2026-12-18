from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from threading import Thread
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
from evidence_review.review import DraftError, review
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

    def test_model_credentials_are_scoped_to_provider_origins(self):
        def respond(request):
            headers.append(request.headers.get("Authorization"))
            answer = {"claims": []} if "tools" in json.loads(request.content) else {
                "status": "withheld", "reason": "No interaction."
            }
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(answer)}}]})

        client = self.enterContext(httpx.Client(transport=httpx.MockTransport(respond)))
        self.enterContext(patch("httpx.Client", return_value=client))
        keys = {"OPENAI_API_KEY": "openai", "ANTHROPIC_API_KEY": "anthropic", "REVIEW_MODEL": "small"}
        for base, expected in (
            ("https://api.openai.com/v1", "Bearer openai"),
            ("https://api.anthropic.com/v1", "Bearer anthropic"),
            ("https://other.example/v1", None),
            ("http://127.0.0.1:9191/v1", None),
            ("http://api.openai.com/v1", None),
            ("https://api.anthropic.com:8443/v1", None),
        ):
            with self.subTest(base=base), patch.dict(os.environ, {**keys, "REVIEW_BASE_URL": base}, clear=True):
                headers = []
                configured_drafter().draft(REQUEST, lambda *_: {})
                configured_verifier().assess(binding_claim("known"), [], [])
                self.assertEqual(headers, [expected, expected])

    def test_loopback_models_bypass_environment_proxy(self):
        requests = []

        class Endpoint(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                requests.append((self.server.server_port, body["model"], self.headers.get("Authorization")))
                output = {"claims": []} if "tools" in body else {"status": "withheld", "reason": "No interaction."}
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"choices": [{"message": {"content": json.dumps(output)}}]}).encode())

        def start_server():
            server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), Endpoint))
            thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
            thread.start()
            self.addCleanup(thread.join)
            self.addCleanup(server.shutdown)
            return server.server_port

        model, proxy = start_server(), start_server()
        env = {
            "EVIDENCE_FILE": "lab.csv", "REVIEW_API_KEY": "local", "OPENAI_API_KEY": "other",
            "REVIEW_MODEL": "draft", "REVIEW_VERIFIER_MODEL": "small",
            "REVIEW_BASE_URL": f"http://127.0.0.1:{model}/v1", "HTTP_PROXY": f"http://127.0.0.1:{proxy}",
        }
        with patch.dict(os.environ, env, clear=True):
            with httpx.Client() as control:
                control.post(env["REVIEW_BASE_URL"], json={"model": "control"})
            self.assertEqual(requests.pop(), (proxy, "control", None))
            drafter, verifier = configured_drafter(), configured_verifier()
            self.addCleanup(drafter.client.close)
            self.addCleanup(verifier.client.close)
            drafter.draft(REQUEST, lambda *_: {})
            verifier.assess(binding_claim("known"), [], [])
        self.assertEqual(requests, [(model, "draft", "Bearer local"), (model, "small", "Bearer local")])

    def test_malformed_model_endpoints_disable_drafting_and_verification(self):
        for base in ("http://localhost:bad/v1", "http://localhost:65536/v1", "http://[::1", "file:///v1"):
            env = {"REVIEW_BASE_URL": base, "REVIEW_MODEL": "small"}
            with self.subTest(base=base), patch.dict(os.environ, env, clear=True):
                self.assertIsNone(configured_drafter())
                self.assertEqual(configured_verifier().assess(binding_claim("known"), [], []).status, "unavailable")

    def test_jev_invalid_answer_does_not_pass(self):
        with httpx.Client(transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"answers": {"supported": {"noul": True}}})
        )) as client:
            verifier = JevVerifier("fake", client=client)
            verdict = verifier.assess(binding_claim("known"), [], [])
        self.assertEqual(verdict.status, "unavailable")
        self.assertFalse(verdict.publishable)

    def test_invalid_message_shapes_fail_as_draft_errors(self):
        for message in (None, [], "unstructured"):
            with self.subTest(message=message), httpx.Client(transport=httpx.MockTransport(
                lambda request: httpx.Response(200, json={"choices": [{"message": message}]})
            )) as client:
                drafter = OpenAICompatibleDrafter("http://localhost/v1", "test", client=client)
                with self.assertRaises(DraftError):
                    drafter.draft(REQUEST, self.fail)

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
