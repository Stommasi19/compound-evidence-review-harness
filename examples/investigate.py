"""Save a public Codex recording, inspect revisions and request selective reassessment."""

import argparse
import json
from pathlib import Path
import sqlite3

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from evidence_review.config import public_repository
from evidence_review.contracts import Claim, Verdict
from evidence_review.europe_pmc import Paper, Passage
from evidence_review.investigations import Challenge, Finding, Investigations, Revision, comparison
from evidence_review.literature import TOOLS as LITERATURE_TOOLS, LiteratureRepository, extract
from evidence_review.repository import Evidence
from examples.capture_codex import CodexVerifier, approved_queries, capture, literature_options


class RecordedLiterature:
    """Reconstruct citations in call order without trusting a supplied quote or fetching it again."""

    def __init__(self):
        self.papers: dict[str, Paper] = {}
        self.passages: dict[str, Passage] = {}
        self.totals: dict[str, int] = {}

    def replay(self, call: dict, gaps: list[str]) -> Evidence | None:
        tool, args, result = call["tool"], call["arguments"], call["result"]
        if tool == "search_literature":
            if result.get("gap"):
                gaps.append(result["gap"])
            elif not result["papers"]:
                gaps.append(f"No papers for {args['query']}. Ask the scientist for another public query.")
            elif result["limited"]:
                gaps.append(f"Only {len(result['papers'])} of {result['matched']} hits shown. Narrow the query.")
            for item in result["papers"]:
                paper = Paper.model_validate(item)
                self.papers.setdefault(paper.paper_id, paper)
            return None
        if tool == "get_paper":
            paper_id = args["paper_id"]
            if paper_id not in self.papers or result["paper_id"] != paper_id:
                raise ValueError("Paper was not returned by the recorded search.")
            self.totals[paper_id] = result["total_passages"]
            if result.get("gap") and f"{paper_id} · {result['gap']}" not in gaps:
                gaps.append(f"{paper_id} · {result['gap']}")
            for item in result["passages"]:
                passage = Passage.model_validate(item)
                if passage.paper_id != paper_id or passage.passage_id != item["passage_id"]:
                    raise ValueError("Passage differs from its recorded location or text.")
                self.passages[passage.passage_id] = passage
            return None
        if tool == "extract_evidence":
            passage = self.passages.get(args["passage_id"])
            if not passage or result["passage_id"] != passage.passage_id:
                raise ValueError("Open the recorded passage before citing it.")
            row = extract(self.papers[passage.paper_id], passage, args["compound"], args["protein"])
            if row.evidence_id != result["record"]["evidence_id"]:
                raise ValueError("Citation differs from the recorded passage.")
            return row
        raise ValueError("Unexpected literature tool.")


def initial_revision(run: dict, assumptions: list[str]) -> Revision:
    """Import the observed calls without replaying model requests or trusting a summary as evidence."""
    if run.get("format") != "codex-mcp-v1" or not run.get("calls") or not run.get("answer"):
        raise ValueError("Expected a Codex MCP transcript.")
    repo = LiteratureRepository(public_repository())
    literature = RecordedLiterature()
    initial = Revision(question=run["question"], assumptions=assumptions, dataset_revision=repo.revision,
                       evidence={}, findings={})
    for call in run["calls"]:
        tool, args, result = call["tool"], call["arguments"], call["result"]
        if tool in LITERATURE_TOOLS:
            initial.literature_calls.append(call)
        if result.get("error"):
            initial.gaps.append(f"{tool} failed. Check the arguments and retry the lookup.")
            continue
        if result.get("revision", repo.revision) != repo.revision:
            raise ValueError("This recording uses a different dataset revision.")
        if tool in LITERATURE_TOOLS:
            row = literature.replay(call, initial.gaps)
            if row is None:
                continue
            repo.extracted.setdefault(row.evidence_id, row)
            rows = [result["record"]]
        elif tool == "get_source":
            rows = [result["record"]]
        elif tool == "search_evidence":
            rows = result["records"]
            pair = f"{args['compound']} / {args['protein']}"
            if not rows:
                initial.gaps.append(f"No records for {pair} at lookup time. Check the names or provide a source.")
            elif result["matched"] > len(rows):
                initial.gaps.append(f"Incomplete retrieval for {pair}. Review the remaining records.")
        elif tool == "verify_claim":
            rows = result["evidence"]
            claim = Claim(kind=args["claim_kind"], compound=args["compound"], protein=args["protein"],
                          statement=args["statement"], evidence_ids=args["evidence_ids"])
            verdict = Verdict.model_validate(result)
            if verdict.verifier not in {"ledger", "Codex"} or result["publishable"] != verdict.publishable:
                raise ValueError("Inconsistent recorded verdict.")
            if verdict.publishable and not set(claim.evidence_ids) <= {row["evidence_id"] for row in rows}:
                raise ValueError("Supported claim lacks its recorded citations.")
            if verdict.verifier == "Codex":
                initial.verifier_calls += 1
            initial.findings[f"C{len(initial.findings) + 1}"] = Finding(
                claim=claim, verdict=verdict, context_ids=[row["evidence_id"] for row in rows],
            )
        else:
            raise ValueError(f"Unexpected tool {tool}.")
        for item in rows:
            record = Evidence.model_validate(item)
            if repo.get(record.evidence_id) != record:
                raise ValueError("Evidence differs from the public dataset.")
            initial.evidence[record.evidence_id] = record
    for paper_id, total in literature.totals.items():
        seen = sum(p.paper_id == paper_id for p in literature.passages.values())
        if seen < total:
            initial.gaps.append(f"{paper_id} · Read {seen} of {total} passages. Inspect the remaining passages.")
    for finding in initial.findings.values():
        claim = finding.claim
        if any(r.evidence_id in repo.extracted and r.evidence_id not in finding.context_ids
               for r in repo.search(claim.compound, claim.protein)):
            finding.pending = True
    if not initial.findings:
        initial.gaps.append("No claims assessed. Clarify the question or supply more evidence.")
    return initial


def describe(revision: Revision) -> str:
    """Include all retrieved records, including those left out of the agent's citations."""
    lines = [f"{revision.investigation_id} · revision {revision.number}", revision.question]
    lines.extend(f"Assumption · {value}" for value in revision.assumptions)
    for key, finding in revision.findings.items():
        verdict = finding.verdict
        claim = finding.claim
        lines.extend([
            f"\n{key} · {claim.statement}",
            f"{verdict.status} · {verdict.verifier} · checked in revision {finding.checked_in}",
            verdict.reason, f"Cited · {', '.join(claim.evidence_ids)}",
        ])
        lines.append(f"Context at last check · {', '.join(finding.context_ids) or 'none'}")
        if finding.next_step:
            lines.append(f"Next · {finding.next_step}")
    if revision.challenge:
        note = revision.challenge
        lines.append(f"\nScientist on {', '.join(note.selected)} · {note.judgment}\n{note.reasoning}")
    lines.extend(f"Gap · {value}" for value in revision.gaps)
    for row in revision.evidence.values():
        lines.extend([f"\n{row.evidence_id} · {row.compound} / {row.protein} · {row.assay_context}",
                      row.observation, f"{row.source_locator} · {row.source_url}"])
    for call in revision.literature_calls:
        result = call["result"]
        if result.get("error"):
            continue
        if call["tool"] == "search_literature":
            lines.append(f"\nEurope PMC · {call['arguments']['query']}")
            for item in result["papers"]:
                paper = Paper.model_validate(item)
                lines.append(f"{paper.title} · {paper.url} · {paper.doi or 'No DOI'} · {paper.retrieved_at}")
        elif call["tool"] == "get_paper":
            for item in result["passages"]:
                lines.append(f"{item['paper_id']} · {item['scope']} · {item['section']} · {item['passage_id']} "
                             f"· {item['retrieved_at']}\n{item['text']}")
    # One original Codex run per transcript. Reassessment never starts another drafting session.
    agent_runs = 1 if revision.number == 1 else 0
    lines.append(f"\nRevision {revision.number} · agent runs {agent_runs} · verifier calls {revision.verifier_calls}")
    return "\n".join(lines)


def recheck(store: Investigations, investigation_id: str, base: int, challenge: Challenge) -> str:
    previous = store.read(investigation_id, base)
    verifier = CodexVerifier(review_note=challenge.reasoning)
    # Recheck the saved passages, even if the live publication has changed or disappeared.
    saved = [row for row in previous.evidence.values() if row.evidence_id.startswith("lit-")]
    repository = LiteratureRepository(public_repository(), saved)
    current = store.reassess(investigation_id, base, challenge, repository, verifier)
    return comparison(previous, current)


def investigation_server(store: Investigations, investigation_id: str) -> FastMCP:
    """Expose only the chosen public investigation. Never enable writes on evidence-mcp."""
    store.read(investigation_id)
    server = FastMCP("investigation-review")

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def inspect_revision(number: int | None = None) -> str:
        """Read a revision (default latest). Explain related claims and ask which IDs to recheck."""
        return describe(store.read(investigation_id, number))

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def compare_revisions(before: int, after: int) -> str:
        """Show changes between two versions of this investigation."""
        return comparison(store.read(investigation_id, before), store.read(investigation_id, after))

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False))
    def reassess_findings(base: int, selected: list[str], judgment: str, reasoning: str,
                          flagged: list[str] | None = None) -> str:
        """Only after scientist selection, append a revision. Codex sees reasoning. Flagged IDs stay unchecked."""
        challenge = Challenge(selected=selected, judgment=judgment, reasoning=reasoning, flagged=flagged or [])
        return recheck(store, investigation_id, base, challenge)

    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path(".review/investigations.sqlite3"))
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("start", help="Use a public question or an existing public recording")
    source = start.add_mutually_exclusive_group(required=True)
    source.add_argument("--question")
    source.add_argument("--recording", type=Path)
    literature_options(start)
    start.add_argument("--assume", action="append", default=[])
    show = commands.add_parser("show")
    show.add_argument("--revision", type=int)
    diff = commands.add_parser("compare")
    revise = commands.add_parser("recheck")
    revise.add_argument("--base", required=True, type=int)
    revise.add_argument("--select", required=True, nargs="+")
    revise.add_argument("--flag", nargs="*", default=[])
    revise.add_argument("--judgment", required=True)
    revise.add_argument("--reason", required=True, help="Public reasoning sent to the Codex verifier")
    serve = commands.add_parser("serve", help="Start stdio MCP for one public investigation")
    for subcommand in (show, revise, serve, diff):
        subcommand.add_argument("id")
    diff.add_argument("before", type=int)
    diff.add_argument("after", type=int)
    args = parser.parse_args()
    try:
        store = Investigations(args.db)
        if args.command == "start":
            run = json.loads(args.recording.read_text()) if args.recording else capture(args.question, approved_queries(args))
            saved = store.start(initial_revision(run, args.assume))
            print(describe(saved))
        elif args.command == "show":
            print(describe(store.read(args.id, args.revision)))
        elif args.command == "compare":
            print(comparison(store.read(args.id, args.before), store.read(args.id, args.after)))
        elif args.command == "recheck":
            decision = Challenge(selected=args.select, flagged=args.flag, judgment=args.judgment, reasoning=args.reason)
            print(recheck(store, args.id, args.base, decision))
        else:
            investigation_server(store, args.id).run(transport="stdio")
    except (RuntimeError, OSError, sqlite3.Error, ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.exit(1, f"Investigation failed. {exc}\n")


if __name__ == "__main__":
    main()
