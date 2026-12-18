# Compound Evidence Review

I built Compound Evidence Review so a scientist can challenge one claim in an agent’s report without rerunning the entire investigation.

In the demo, Codex cited the same [crystal structure](https://www.rcsb.org/structure/9BIG) for two claims. The structure shows AK-1690 bound to STAT6. Codex also used it to confirm where Pfizer’s compounds bind, even though none of them appear in the structure.

The Python MCP server caught the compound mismatch before calling a model. The browser replay shows the cited records alongside evidence Codex left out. In chat, a scientist can select a finding, explain an objection and compare the revised assessment with the original.

[**Watch the 90-second walkthrough**](https://stommasi19.github.io/compound-evidence-review-harness/watch/) · [**Inspect all 10 calls**](https://stommasi19.github.io/compound-evidence-review-harness/agent.html#stat6) · [**Run an investigation**](#run-an-investigation)

<a href="https://stommasi19.github.io/compound-evidence-review-harness/watch/"><img src="docs/walkthrough/poster.jpg" width="520" alt="Play the STAT6 walkthrough showing two claims about the same crystal structure"></a>

The demo uses [public records](src/evidence_review/data/public.csv) from PDB and the [Ptarmigan-1 preprint](https://www.biorxiv.org/content/10.64898/2026.07.28.741295v1.full#F6). It requires no login or live Ptarmigan screen.

<a id="give-this-to-your-agent"></a>

## Run an investigation

Paste this into Claude Code or Codex with terminal access and Python 3.11 or newer. The local citation checks need no API key.

```text
Do the THP-1 experiments establish that M-1121 or VTP50469 binds Menin
directly? What did the researchers measure for each compound?

Clone https://github.com/Stommasi19/compound-evidence-review-harness
if needed. Run `pip install -e .` in a fresh virtual environment.
Launch evidence-mcp over stdio using a temporary Python MCP client.

Use only fresh tool results from the bundled public dataset.
For each compound, call search_evidence with protein "Menin", then
get_source on each hit. Compare the cell fractions. Call verify_claim
for direct_binding with that compound’s evidence IDs.

Report the observations, figure, evidence IDs and verdict for each
compound. Explain what the experiment leaves unresolved.
```

## Architecture and tradeoffs

![The evidence server retrieves records from SQLite, checks the citations and sends eligible claims to a verifier.](docs/claim-check.png)

1. **Check citations in Python.** The [ledger](src/evidence_review/ledger.py#L96-L123) matches each citation to the compound and protein. It requires binding evidence when the agent labels a claim as direct binding.
2. **Retrieve evidence independently.** The verifier sees matching records even when the agent omits them. [Codex cited one Pfizer record](src/evidence_review/web/codex-stat6.json#L193-L233). The verifier received both.
3. **Keep the evidence server read-only.** A [separate investigation server](examples/investigate.py#L238-L261) appends revisions in SQLite. The client controls approval for those writes.

[Read the architecture review](docs/architecture-review.md) for the request flow, storage decisions and failure cases.

<a id="challenge-one-finding"></a>

### Rechecking one of four claims

In a [separate STAT6 example](docs/reassessment.md), the first assessment described a predicted binding site for the ten highest-ranked Pfizer compounds. The reviewer asked whether that prediction applied to each compound individually.

**One additional verifier call** clarified that the prediction described the group average. The verdict stayed `supported`. The other three findings kept their verdicts, with one flagged for later review. [A regression test](tests/test_investigations.py#L52-L82) checks that both revisions survive reopening SQLite.

### Scope and scale

I designed this for one scientist working locally. The server limits verification to 24 records per compound and protein. In the [30-record test](tests/test_assays.py#L230-L250), the scientist can inspect every record, but the server returns `insufficient`. The [next step](docs/architecture-review.md#roadmap) is to test whether a review in batches catches conflicting evidence on the last page.

## Agent evaluation

The [evaluation](docs/agent-evaluation.md) compared 24 Codex sessions on six questions. Both groups used the same model, evidence and ledger.

| Result | Tools alone | Tools + instructions |
| --- | ---: | ---: |
| Opened and checked every required source | 1/10 | 9/10 |
| Reached the expected decision | 12/12 | 11/12 |
| MCP calls | 34 | 70 |

Two sessions per group had no sources to inspect. The instructions improved source coverage without improving decision accuracy.

One run [missed both Pfizer records](docs/agent-evaluation.md#what-went-wrong) by searching for `STAT6 SH2` as the protein. I updated the [skill](.agents/skills/investigate-evidence/SKILL.md) to separate protein names from domains. [Four targeted retests](docs/agent-followup.json) passed.

<a id="check-citations-without-a-model"></a>

## Run locally

From the repository root, use Python 3.11 or newer.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python examples/verify_stat6.py
```

The [offline example](examples/verify_stat6.py) cites two records for the correct compound. Neither measures binding, so the server returns `insufficient`. The [recorded mismatch](src/evidence_review/web/codex-stat6.json#L149-L166) returns `withheld`. Claims that pass the local checks return `unavailable` until you [configure a verifier](docs/guide.md#configure-live-mode).

### Checks

```sh
python -m unittest discover -s tests
```

[Recompute the evaluation scores offline](docs/agent-evaluation.md#reproduce) using the published observations.

<a id="use-an-existing-agent"></a>
<a id="configure-live-mode"></a>
<a id="work-with-local-assay-data"></a>
<a id="control-what-leaves-the-machine"></a>
<a id="scripted-walkthrough"></a>
<a id="km12-case-study"></a>

[Connect Claude Code or Codex](docs/guide.md#connect-an-agent) · [Recheck a finding](docs/guide.md#challenge-one-finding) · [Run the web app](docs/guide.md#scripted-walkthrough) · [Import assays](docs/guide.md#work-with-local-assay-data) · [KM12 data](docs/guide.md#km12-case-study)
