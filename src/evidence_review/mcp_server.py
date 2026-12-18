"""Read-only MCP entry point. The calling agent supplies its own model."""

import argparse
from typing import Any

from mcp.server.fastmcp import FastMCP

from .config import configured_repository, configured_verifier
from .contracts import Claim, ReviewInput, Verifier
from .europe_pmc import EuropePMC, LiteratureProvider
from .ledger import Ledger, evaluate
from .literature import LiteratureRepository, register_literature
from .repository import EvidenceRepository


def create_server(
    *, repository: EvidenceRepository | None = None, verifier: Verifier | None = None,
    public_queries: tuple[str, ...] = (), provider: LiteratureProvider | None = None,
) -> FastMCP:
    """Use explicit dependencies for isolated clients, or the operator's configuration."""
    if repository is None:
        repository = configured_repository()
    if verifier is None:
        verifier = configured_verifier()
    server = FastMCP("compound-evidence-review")

    if public_queries:
        repository = LiteratureRepository(repository)
        register_literature(server, repository, provider or EuropePMC(), public_queries)

    @server.tool(structured_output=True)
    def search_evidence(compound: str, protein: str, offset: int = 0) -> dict[str, Any]:
        """Find observations and predictions. Use next_offset to inspect more results for this pair."""
        if offset < 0:
            return {"error": "Choose a nonnegative offset."}
        ledger = Ledger(repository, ReviewInput(compounds=[compound], protein=protein, question="Find evidence."))
        return {"dataset": repository.name, "revision": repository.revision, **ledger.search(compound, protein, offset=offset)}

    @server.tool(structured_output=True)
    def get_source(evidence_id: str) -> dict[str, Any]:
        """Retrieve a source. For processed measurements, follow measurement.derived_from IDs to raw readings."""
        record = repository.get(evidence_id)
        return {"record": record.model_dump()} if record else {"error": "Unknown evidence ID."}

    @server.tool(structured_output=True)
    def verify_claim(
        compound: str, protein: str, statement: str, claim_kind: str, evidence_ids: list[str],
    ) -> dict[str, Any]:
        """Verify an exact claim against retrieved evidence.

        Kinds: direct_binding, cellular_response, reported_assay_observation, reported_prediction.
        """
        claim = Claim(
            kind=claim_kind, compound=compound, protein=protein, statement=statement, evidence_ids=evidence_ids
        )
        ledger = Ledger(repository, ReviewInput(compounds=[compound], protein=protein, question=statement[:500]))
        ledger.search(compound, protein)
        verdict = evaluate(claim, ledger, verifier)
        return {
            **verdict.model_dump(), "publishable": verdict.publishable, "revision": repository.revision,
            "evidence": [row.model_dump() for row in ledger.records.values()],
        }

    return server


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public-query", action="append", default=[], help="Exact approved Europe PMC query")
    args = parser.parse_args()
    create_server(public_queries=tuple(args.public_query)).run(transport="stdio")


if __name__ == "__main__":
    main()
