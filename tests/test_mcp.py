from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import sys
from threading import Thread
import unittest
from unittest.mock import AsyncMock, call, patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from evidence_review.config import public_repository
from examples.verify_stat6 import resolve_citations


class McpTests(unittest.IsolatedAsyncioTestCase):
    async def test_stat6_requires_both_citations_and_matching_sources(self):
        repository = public_repository()
        ranking = repository.get("ptarmigan-pfizer-ranking").model_dump()
        sh2 = repository.get("ptarmigan-pfizer-sh2").model_dump()
        lookup = AsyncMock()
        for records in ([ranking], [sh2], [ranking, ranking], [ranking, sh2, sh2]):
            with self.subTest(records=records), self.assertRaisesRegex(SystemExit, "ranking and SH2"):
                await resolve_citations(records, lookup)
        lookup.assert_not_awaited()

        lookup.return_value = {"record": ranking}
        with self.assertRaisesRegex(SystemExit, "ptarmigan-pfizer-sh2"):
            await resolve_citations([sh2, ranking], lookup)

        lookup = AsyncMock(side_effect=[{"record": sh2}, {"record": ranking}])
        with patch("builtins.print"):
            ids = await resolve_citations([sh2, ranking], lookup)
        self.assertEqual(ids, ["ptarmigan-pfizer-ranking", "ptarmigan-pfizer-sh2"])
        self.assertEqual(lookup.await_args_list, [
            call("get_source", {"evidence_id": "ptarmigan-pfizer-sh2"}),
            call("get_source", {"evidence_id": "ptarmigan-pfizer-ranking"}),
        ])

    async def test_independent_client_calls_all_tools(self):
        env = {**os.environ, "EVIDENCE_FILE": "", "TYPESAFE_API_KEY": ""}
        options = StdioServerParameters(command=sys.executable, args=["-m", "evidence_review.mcp_server"], env=env)
        async with stdio_client(options) as (read, write):
            async with ClientSession(read, write) as client:
                await client.initialize()
                response = await client.list_tools()
                self.assertEqual({tool.name for tool in response.tools}, {"search_evidence", "get_source", "verify_claim"})
                found = await client.call_tool("search_evidence", {"compound": "Afatinib", "protein": "ERK"})
                self.assertFalse(found.isError)
                records = found.structuredContent["records"]
                self.assertEqual({row["assay_type"] for row in records}, {"binding", "phosphoproteomics"})
                actual = await client.call_tool("get_source", {"evidence_id": "decryptm-afatinib-erk-binding"})
                self.assertEqual(actual.structuredContent["record"]["source_locator"], records[0]["source_locator"])
                result = await client.call_tool("verify_claim", {
                    "compound": "Afatinib", "protein": "ERK", "statement": "Afatinib binds ERK directly.",
                    "claim_kind": "direct_binding", "evidence_ids": ["decryptm-afatinib-erk-cell"],
                })
                self.assertFalse(result.structuredContent["publishable"])
                self.assertEqual(result.structuredContent["status"], "insufficient")

    async def test_verification_uses_configured_model_without_jev(self):
        requests = []

        class Endpoint(BaseHTTPRequestHandler):
            def do_POST(self):
                requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                output = {"status": "supported", "reason": "The claim is limited to the reported assay."}
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"choices": [{"message": {"content": json.dumps(output)}}]}).encode())

        with ThreadingHTTPServer(("127.0.0.1", 0), Endpoint) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                env = {
                    **os.environ,
                    "EVIDENCE_FILE": "",
                    "TYPESAFE_API_KEY": "",
                    "REVIEW_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1",
                    "REVIEW_VERIFIER_MODEL": "cheaper-test-model",
                    "OPENAI_API_KEY": "",
                    "REVIEW_API_KEY": "",
                }
                options = StdioServerParameters(
                    command=sys.executable, args=["-m", "evidence_review.mcp_server"], env=env
                )
                async with stdio_client(options) as (read, write):
                    async with ClientSession(read, write) as client:
                        await client.initialize()
                        result = await client.call_tool("verify_claim", {
                            "compound": "Afatinib",
                            "protein": "ERK",
                            "statement": "The Kinobeads comparison did not detect an ERK interaction for afatinib.",
                            "claim_kind": "reported_assay_observation",
                            "evidence_ids": ["decryptm-afatinib-erk-binding"],
                        })
                self.assertFalse(result.isError)
                self.assertTrue(result.structuredContent["publishable"])
                self.assertEqual(result.structuredContent["verifier"], "Model (cheaper-test-model)")
                self.assertEqual([call["model"] for call in requests], ["cheaper-test-model"])
            finally:
                server.shutdown()
                thread.join()
