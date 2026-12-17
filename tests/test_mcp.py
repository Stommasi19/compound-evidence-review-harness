import os
import sys
import unittest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class McpTests(unittest.IsolatedAsyncioTestCase):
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
