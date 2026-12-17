"""Record a public-data MCP session using the signed-in Codex CLI for both roles."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from textwrap import fill

from evidence_review.config import public_repository
from evidence_review.contracts import Claim, Verdict
from evidence_review.mcp_server import create_server
from evidence_review.providers import ModelAssessment, SUPPORT_INSTRUCTIONS
from evidence_review.repository import Evidence

INSTRUCTIONS = (
    "Use only the compound_evidence MCP server. Search each compound, open relevant sources "
    "with get_source, and use verify_claim to check the proposed conclusion and any narrower "
    "alternative separately. Report the tool verdicts accurately. Do not use files, shell, web, "
    "or other tools. Answer in plain text in at most 65 words, citing the sources by name."
)
CHECK = (
    SUPPORT_INSTRUCTIONS + " Use only the supplied JSON. Do not use tools. Give a one-sentence "
    "reason. Use supported for clear support, withheld for contradictory evidence, and "
    "insufficient otherwise."
)
TOOLS = ("search_evidence", "get_source", "verify_claim")
CLI = [
    "codex", "exec", "--ignore-user-config", "--ephemeral", "--skip-git-repo-check",
    "--sandbox", "read-only", "--disable", "apps", "--disable", "shell_tool",
    "--disable", "multi_agent", "-c", 'web_search="disabled"', "-c", 'forced_login_method="chatgpt"',
]


def codex_env():
    # Keep the existing ChatGPT login. Do not propagate API keys or a parent thread.
    keys = ("HOME", "CODEX_HOME", "PATH", "TMPDIR", "LANG", "SYSTEMROOT", "USERPROFILE")
    return {key: os.environ[key] for key in keys if key in os.environ}


class CodexVerifier:
    """A separate, tool-free session sees the claim and evidence, never the agent chat."""

    def assess(self, claim: Claim, cited: list[Evidence], context: list[Evidence]) -> Verdict:
        data = {
            "claim": claim.model_dump(),
            "cited_evidence": [row.model_dump() for row in cited],
            "retrieved_context": [row.model_dump() for row in context],
        }
        try:
            with TemporaryDirectory() as work:
                schema = Path(work) / "assessment.json"
                schema.write_text(json.dumps(ModelAssessment.model_json_schema()))
                result = subprocess.run(
                    [*CLI, "--output-schema", str(schema), "-"], cwd=work, env=codex_env(),
                    input=CHECK + "\n\n" + json.dumps(data), text=True, capture_output=True,
                    timeout=90, check=True,
                )
                assessment = ModelAssessment.model_validate_json(result.stdout)
        except (OSError, ValueError, subprocess.SubprocessError):
            return Verdict(status="unavailable", verifier="Codex", reason="Codex returned no usable assessment.")
        return Verdict(verifier="Codex", **assessment.model_dump())


def capture(question: str) -> dict:
    config = {
        "command": sys.executable, "args": [str(Path(__file__).resolve()), "--serve"],
        "enabled_tools": list(TOOLS), "default_tools_approval_mode": "approve", "tool_timeout_sec": 110,
    }
    options = []
    for key, value in config.items():
        options.extend(["-c", f"mcp_servers.compound_evidence.{key}={json.dumps(value)}"])
    with TemporaryDirectory() as work:
        with subprocess.Popen(
            [*CLI, *options, "--json", "-"], cwd=work, env=codex_env(),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        ) as process:
            process.stdin.write(INSTRUCTIONS + "\n\n" + question)
            process.stdin.close()
            transcript = collect(question, (json.loads(line) for line in process.stdout))
            if process.wait():
                raise RuntimeError("Codex failed. Check your ChatGPT login and CLI version.")
    return transcript


def collect(question, events):
    """Keep the actual tool arguments, structured responses and final answer only."""
    calls = []
    answer = None
    completed = False
    for event in events:
        if event["type"] == "turn.completed":
            completed = True
        if event["type"] != "item.completed":
            continue
        item = event["item"]
        if item["type"] == "agent_message" and item.get("phase") == "final_answer":
            answer = item["text"]
        if item["type"] != "mcp_tool_call":
            continue
        tool = item["tool"]
        if (item["server"] != "compound_evidence" or tool not in TOOLS or item["status"] != "completed"
                or item.get("error") or not (item.get("result") or {}).get("structured_content")):
            raise RuntimeError(f"Unexpected or failed MCP call to {tool}. No capture saved.")
        result = item["result"]["structured_content"]
        args = item["arguments"]
        calls.append({"tool": tool, "arguments": args, "result": result})
        if tool == "verify_claim":
            print("\n" + fill("verify_claim   " + args["statement"], 86, subsequent_indent="    "))
            label = f"{result['status'].upper()} · {result['verifier']}"
            print(fill(f"{label}   {result['reason']}", 86, initial_indent="  ", subsequent_indent="    "), flush=True)
        else:
            print(f"{tool:16} {' / '.join(args.values())}", flush=True)
    if not completed or not answer or not calls:
        raise RuntimeError("No complete MCP session. Check Codex login and tool access.")
    return {
        "format": "codex-mcp-v1", "captured_at": datetime.now(timezone.utc).isoformat(),
        "instructions": INSTRUCTIONS, "verifier_instructions": CHECK,
        "question": question, "calls": calls, "answer": answer,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question", nargs="?")
    parser.add_argument("--output", type=Path, default=Path(".review/codex.json"))
    parser.add_argument("--serve", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.serve:
        create_server(repository=public_repository(), verifier=CodexVerifier()).run(transport="stdio")
        return
    if args.output.exists():
        parser.error("Choose a new output path to preserve the previous recording.")
    question = (args.question or input("Question > ")).strip()
    if not question or len(question) > 500:
        parser.error("Enter a public-data question of 1–500 characters.")
    print("Codex · public evidence · MCP", flush=True)
    transcript = capture(question)
    args.output.parent.mkdir(exist_ok=True, parents=True)
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(transcript, out, indent=2, ensure_ascii=False)
        out.write("\n")
    print("\nCodex answer")
    for paragraph in transcript["answer"].splitlines():
        print(fill(paragraph, 86))
    print("\nSaved", args.output)


if __name__ == "__main__":
    main()
