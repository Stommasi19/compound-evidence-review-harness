"""Reproduce the final binding check over local MCP using only public evidence."""

import asyncio
import json
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def resolve_citations(records: list[dict], call) -> list[str]:
    evidence_ids = sorted(record["evidence_id"] for record in records)
    if evidence_ids != ["ptarmigan-pfizer-ranking", "ptarmigan-pfizer-sh2"]:
        raise SystemExit(f"Expected the ranking and SH2 citations, got {evidence_ids}.")
    for record in records:
        source = await call("get_source", {"evidence_id": record["evidence_id"]})
        if source.get("record") != record:
            raise SystemExit(f"Source lookup did not match {record['evidence_id']}.")
        print("get_source ·", record["source_locator"], record["source_url"])
    return evidence_ids


async def main() -> None:
    # The MCP SDK passes only its standard environment and these explicit overrides.
    server = StdioServerParameters(
        command=sys.executable, args=["-m", "evidence_review.mcp_server"],
        env={"EVIDENCE_DB": "", "EVIDENCE_FILE": "", "REVIEW_MODEL": "", "REVIEW_VERIFIER_MODEL": "", "TYPESAFE_API_KEY": ""},
    )
    pair = {"compound": "Pfizer patent series", "protein": "STAT6"}
    async with stdio_client(server) as (read, write):
        async with ClientSession(read, write) as client:
            await client.initialize()

            async def call(tool: str, arguments: dict) -> dict:
                result = await client.call_tool(tool, arguments)
                if result.isError or result.structuredContent is None:
                    raise RuntimeError(f"{tool} failed: {result.content}")
                return result.structuredContent

            search = await call("search_evidence", pair)
            records = search["records"]
            print(f"search_evidence · {len(records)} records for {pair['compound']} / {pair['protein']}")
            evidence_ids = await resolve_citations(records, call)

            verdict = await call("verify_claim", {
                **pair,
                "statement": "The screen confirms that the patent compounds bind directly to the STAT6 SH2 domain.",
                "claim_kind": "direct_binding",
                "evidence_ids": evidence_ids,
            })
            print("verify_claim ·", json.dumps({
                key: verdict[key] for key in ("status", "publishable", "verifier", "reason")
            }))
            if verdict["status"] != "insufficient" or verdict["publishable"] or verdict["verifier"] != "ledger":
                raise SystemExit("Unexpected binding verdict. Inspect the evidence and gate before relying on it.")


if __name__ == "__main__":
    asyncio.run(main())
