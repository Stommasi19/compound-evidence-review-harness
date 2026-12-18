"""Save a public Codex recording, inspect revisions and request selective reassessment."""

import argparse
import json
from pathlib import Path
import sqlite3

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from evidence_review.config import public_repository
from evidence_review.contracts import Claim, Verdict
from evidence_review.investigations import Challenge, Finding, Investigations, Revision, comparison
from evidence_review.repository import Evidence
from examples.capture_codex import CodexVerifier, capture


def initial_revision(run: dict, assumptions: list[str]) -> Revision:
    """Import the observed calls without replaying model requests or trusting a summary as evidence."""
    if run.get("format") != "codex-mcp-v1" or not run.get("calls") or not run.get("answer"):
        raise ValueError("Expected a Codex MCP transcript.")
    repo = public_repository()
    initial = Revision(question=run["question"], assumptions=assumptions, dataset_revision=repo.revision,
                       evidence={}, findings={})
    for call in run["calls"]:
        tool, args, result = call["tool"], call["arguments"], call["result"]
        if result.get("error"):
            initial.gaps.append(f"{tool} failed. Check the arguments and retry the lookup.")
            continue
        if result.get("revision", repo.revision) != repo.revision:
            raise ValueError("This recording uses a different dataset revision.")
        if tool == "get_source":
            rows = [result["record"]]
        elif tool == "search_evidence":
            rows = result["records"]
            pair = f"{args['compound']} / {args['protein']}"
            if not rows:
                initial.gaps.append(f"No records for {pair}. Check the names or provide a source.")
            elif result["matched"] > len(rows):
                initial.gaps.append(f"Incomplete retrieval for {pair}. Review the remaining records.")
        elif tool == "verify_claim":
            rows = result["evidence"]
            claim = Claim(kind=args["claim_kind"], compound=args["compound"], protein=args["protein"],
                          statement=args["statement"], evidence_ids=args["evidence_ids"])
            verdict = Verdict.model_validate(result)
            if verdict.verifier not in {"ledger", "Codex"} or result["publishable"] != verdict.publishable:
                raise ValueError("Inconsistent recorded verdict.")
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
    # One original Codex run per transcript. Reassessment never starts another drafting session.
    agent_runs = 1 if revision.number == 1 else 0
    lines.append(f"\nRevision {revision.number} · agent runs {agent_runs} · verifier calls {revision.verifier_calls}")
    return "\n".join(lines)


def recheck(store: Investigations, investigation_id: str, base: int, challenge: Challenge) -> str:
    previous = store.read(investigation_id, base)
    verifier = CodexVerifier(review_note=challenge.reasoning)
    current = store.reassess(investigation_id, base, challenge, public_repository(), verifier)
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
            run = json.loads(args.recording.read_text()) if args.recording else capture(args.question)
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
