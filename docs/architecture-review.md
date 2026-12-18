# Architecture review

Each claim has its own citations, verdict and explanation. A scientist can challenge a conclusion about a binding site without asking the model to reassess every other finding.

## Check citation identity before asking a model

In the [STAT6 recording](../src/evidence_review/web/codex-stat6.json#L149-L166), Codex cited the crystal structure `pdb-9big` and the prediction `ptarmigan-pfizer-sh2` as evidence that Pfizer’s compounds bind STAT6 directly.

1. The [FastMCP tool `verify_claim`](../src/evidence_review/mcp_server.py#L45-L61) validates the compound, protein, statement, claim type and evidence IDs.
2. [`Ledger.for_claim`](../src/evidence_review/ledger.py#L33-L39) starts a fresh [SQLite lookup](../src/evidence_review/repository.py#L139-L146) for `Pfizer patent series` and `STAT6`. It finds a ranking and a prediction. The structure belongs to AK-1690.
3. [`evaluate`](../src/evidence_review/ledger.py#L96-L123) checks every cited ID against those matches. One mismatch returns `withheld` without a model call.

The [offline example](../examples/verify_stat6.py) cites the two matching Pfizer records for direct binding. Both IDs pass, but neither record reports binding. The server returns `insufficient`. A [regression test](../tests/test_gate.py#L55-L70) covers both decisions.

The binding rule depends on the claim type the agent supplies. If the agent labels a binding claim as a prediction, the rule never runs. The verifier must catch the discrepancy in the wording.

## Include evidence the agent omitted

An agent could cite a favorable observation and omit a conflicting result. The extra lookup lets the server send [every matching record](../tests/test_gate.py#L49-L54) to the verifier. For the [narrower STAT6 prediction](../src/evidence_review/web/codex-stat6.json#L193-L233), Codex cited one record. The verifier saw both and returned `supported`. Without a [configured verifier](../src/evidence_review/config.py#L83-L91), the same request returns `unavailable`.

Only [`supported`](../src/evidence_review/contracts.py#L48-L57) makes the submitted statement publishable. The agent writes its final summary separately, and the [evaluation](../examples/evaluate_agent.py#L145-L163) leaves that prose ungraded.

The server limits verification to **24 matches**. It [loads all matches before paging](../src/evidence_review/ledger.py#L54-L61), so memory use still grows with the result set. The [30-record test](../tests/test_assays.py#L230-L250) shows the distinction. A client can read all 30 records across two pages. Citing record 25 returns `insufficient` because the full set exceeds the limit. An unknown ID still returns `withheld`.

## Keep evidence reads separate from revision writes

| Entry point | What it reads or writes |
| --- | --- |
| [Evidence MCP server](../src/evidence_review/mcp_server.py#L31-L61) | Reads the configured dataset. A connected client can read custom records even when [remote verification is disabled](guide.md#control-what-leaves-the-machine). |
| [Browser replay](../src/evidence_review/web/agent.js#L167-L184) | Displays a saved transcript without running checks or creating a revision. |
| [Live FastAPI review](../src/evidence_review/app.py#L74-L92) | Saves a completed report in the [`reviews` table](../src/evidence_review/audit.py). |
| [Investigation MCP server](../examples/investigate.py#L238-L260) | Opens one investigation. The client controls approval for `reassess_findings`, which appends a snapshot to `investigation_revisions`. |

In a [separate four-claim investigation](reassessment.md), a reviewer challenged whether an average prediction for ten compounds applied to each one. **One additional verifier call** kept the verdict and narrowed the explanation to the group average. The other three findings kept their verdicts. One flagged finding displayed “New evidence not reviewed.”

The [reopen test](../tests/test_investigations.py#L52-L82) checks that revision 1 survives and that an already stale request fails before verification. Two simultaneous requests can still [check the same revision](../src/evidence_review/investigations.py#L122-L169) and both call the model. The [SQLite primary key](../src/evidence_review/investigations.py#L85-L102) allows only one to save the next revision.

## Limits of the local demo

- **Replay.** The viewer accepts [up to 100 calls](../src/evidence_review/web/agent.js#L86-L88) and local files up to 2 MB. Its [citation label](../src/evidence_review/web/agent.js#L65-L70) can flag a valid second-page ID as outside the evidence. Check the server’s reason when results exceed 24 records.
- **Recording.** The recorder limits each [verifier process](../examples/capture_codex.py#L65-L75) to 90 seconds. The [agent process](../examples/capture_codex.py#L167-L182) has no overall deadline, so one stalled run can block later trials.
- **Live streaming.** Each [review stream](../src/evidence_review/app.py#L95-L116) starts a worker with an unbounded queue. A disconnect can leave model work running.

## Roadmap

The current tests cover individual decisions and revision history. Throughput and accuracy on larger evidence sets remain unmeasured.

1. **Larger datasets.** Measure lookup time and peak memory as the number of matches grows. Move paging into SQLite if loading every row becomes expensive. Keep a separate check for cited IDs across all pages.
2. **More than 24 matches per claim.** Test a review in batches against cases where the only contradictory result appears in the last batch. Repeat with the records shuffled. Keep the current limit until the review consistently catches that result and declines to decide when a batch fails.
3. **Multiple reviewers.** Before hosting live reviews, bound concurrent model calls and cancel abandoned work. Test two simultaneous challenges to the same revision. The goal is one verifier call for the disputed claim and one saved revision.
