# Compound Evidence Review

**Does the AK-1690 crystal structure confirm where Pfizer’s compounds bind STAT6?** No. In this recorded investigation, Codex cites a real structure for the wrong compound. A Python rule catches the mistake before a second model sees the claim.

I built this read-only MCP server so scientists can ask questions in Claude Code or Codex, inspect the evidence behind each claim and revisit a finding later.

[Give this to your agent](#give-this-to-your-agent) · [Replay the investigation](#replay-the-investigation) · [See the evaluation](#agent-evaluation) · [Inspect the architecture](#architecture)

![Three recorded Codex checks. The ledger withholds the Pfizer binding claim. The verifier supports the narrower prediction and confirms AK-1690 binding.](docs/stat6-trace.gif)

[PDB 9BIG](https://www.rcsb.org/structure/9BIG) shows AK-1690 bound to STAT6. [Ptarmigan-1, Figure 6](https://www.biorxiv.org/content/10.64898/2026.07.28.741295v1.full#F6) reports a **prediction** for the Pfizer series. These three annotated excerpts come from [10 recorded MCP calls](src/evidence_review/web/codex-stat6.json) using [curated public records](src/evidence_review/data/public.csv). No live Ptarmigan request or paid screen was involved.

<details>
<summary><strong>Inspect the three calls and the mistake in the final answer</strong></summary>

| Call | What Codex submitted | What the evidence supports |
| --- | --- | --- |
| [7](src/evidence_review/web/codex-stat6.json#L149-L166) | Use the AK-1690 structure to confirm Pfizer compounds bind the STAT6 SH2 domain. | **Withheld by the ledger.** [PDB 9BIG](https://www.rcsb.org/structure/9BIG) identifies AK-1690. The citation fails the compound check. |
| [8](src/evidence_review/web/codex-stat6.json#L193-L209) | Describe the predicted site for the ten highest-ranked Pfizer compounds. | **Supported by the verifier.** [Ptarmigan-1, Figure 6B–C](https://www.biorxiv.org/content/10.64898/2026.07.28.741295v1.full#F6) reports a mean prediction in SH2. Individual binding sites remain unconfirmed. |
| [9](src/evidence_review/web/codex-stat6.json#L236-L252) | Use the same structure to establish that AK-1690 binds STAT6. | **Supported by the verifier.** The ligand now matches the claim. |

The [final answer](src/evidence_review/web/codex-stat6.json#L322) says “The verifier withheld” the first claim. [Call 7](src/evidence_review/web/codex-stat6.json#L161-L166) names the ledger. No model made that decision. The agent writes the summary freely, so the reviewer can compare it with the underlying calls.

</details>

## Give this to your agent

Paste this into Claude Code or Codex with the repo open. For a chat client, attach [the public recording](src/evidence_review/web/codex-stat6.json) and paste the same prompt. No installation is needed to audit the recording.

```text
I'm preparing for lab meeting. Can I say the Pfizer patent compounds
bind the STAT6 SH2 domain? What does the AK-1690 structure establish?

Use only public evidence from this demo. If the compound-evidence MCP
server is connected to the bundled dataset, follow the repo's
.agents/skills/investigate-evidence/SKILL.md. Search for AK-1690 and
Pfizer patent series separately against STAT6. Open the sources and
check each claim separately.

Otherwise, audit the attached codex-stat6.json or read it from
src/evidence_review/web/. Label the verdicts as recorded. If you can't
access either source, ask for the file. Don't install anything or
start a screen.

Give me one sentence I can put on a slide. Then list each claim, its
source ID, the verdict and who made it. Distinguish predictions from
measurements. Flag anything unverified or overstated in the final answer.
```

[Connect the MCP server](#use-an-existing-agent) for fresh checks. Compare the answer with [calls 7–9](src/evidence_review/web/codex-stat6.json#L149-L252). A fresh run can identify the mismatch before submitting a claim. Without a verifier, the server can still reject a bad citation but cannot reproduce a recorded model approval.

## KM12 case study

**Would you report that GSPT1 was unchanged in chromatin?** In lysate, the treated median was 99.3% of the vehicle median. Here are the chromatin readings from the same study for JWJ-01-378 at 2 h and 0.1 µM.

| Protein group, matrix units | Replicate 1 | Replicate 2 | Replicate 3 |
| --- | ---: | ---: | ---: |
| GSPT1 | 30,997.9 | **29,751,400** | 30,047.8 |
| NTRK1 | 6,204.76 | **Missing** | 10,172.3 |

I’d inspect replicate 2 before interpreting this fraction. The [comparison code](src/evidence_review/km12.py) preserves the extreme value and leaves the blank empty. It skips ratios for incomplete triplicates or a spread of at least tenfold. That threshold is a demo rule.

The verifier [accepted “unchanged” for lysate](src/evidence_review/web/codex-km12.json#L3830-L3839) and [found insufficient evidence for chromatin](src/evidence_review/web/codex-km12.json#L4053-L4067). I’d report the lysate ratio itself. A median near 100% alone cannot establish equivalence.

[Inspect the 35 measurements](src/evidence_review/data/km12.csv) · [See the regression test](tests/test_km12.py#L76-L95) · [Rebuild from PXD065035](docs/guide.md#km12-case-study)

## Agent evaluation

**Did a written investigation procedure improve the answer?** I ran six questions twice per condition in 24 fresh Codex sessions. Both conditions used the same model, tools, evidence and ledger.

| Outcome | Tools alone | Tools + original skill instructions |
| --- | ---: | ---: |
| Expected decision | 12/12 | 11/12 |
| Opened and then checked every decisive source | 1/10 | 9/10 |
| MCP calls | 34 | 70 |
| Tool errors | 0 | 3 |

With the procedure, the agent checked more sources and made roughly twice as many calls. Decision accuracy did not improve. Both conditions used the ledger, so this comparison cannot measure its effect. Two sessions per condition had no records to inspect. The scorer leaves the final prose ungraded.

One guided run [missed the Pfizer evidence](docs/agent-results.json#L373-L388) after searching for `STAT6 SH2`. I revised the [skill](.agents/skills/investigate-evidence/SKILL.md) to keep the domain separate from the protein name and stop after an exact empty search. [Four targeted retests](docs/agent-followup.json) passed with zero tool errors. They cover known failures only.

[Read the experiment and scoring rules](docs/agent-evaluation.md) · [Recompute the scores offline](#checks)

## Architecture

![Claude Code or Codex calls the read-only MCP server. The ledger checks evidence from SQLite and either stops the claim or sends all matching records to the verifier.](docs/claim-check.png)

- **Agent.** Chooses searches, opens sources and submits claims through [three MCP tools](src/evidence_review/mcp_server.py). It can skip a check or misstate a verdict.
- **Ledger.** [Rebuilds the evidence for each claim](src/evidence_review/ledger.py#L34-L39) from the compound and target. [Local rules](src/evidence_review/ledger.py#L96-L123) stop mismatched citations, direct binding claims without binding evidence and checks with more than 24 matching records.
- **Verifier.** Assesses eligible claims against all matching records, [including ones the agent omitted](tests/test_gate.py#L49-L54). Without a configured verifier, eligible claims return `unavailable`. Only `supported` sets `publishable: true`.
- **Scientist.** Compares the agent’s wording with the sources and decides which findings to challenge. A separate [investigation server](examples/investigate.py#L238-L261) can append a revision. The client controls approval.

### Challenge one finding

In a [separate example](docs/reassessment.md), I tested a reviewer’s challenge. Does a mean prediction apply to every compound? The recheck kept the verdict but limited the interpretation to the top ten. It used one verifier call and [preserved the original revision](src/evidence_review/investigations.py#L94-L102) in SQLite. [Reproduce the challenge](docs/guide.md#challenge-one-finding).

## Replay the investigation

From the repository root, serve just the recorded sessions with Python. This path needs no package installation, login or model.

```sh
python3 -m http.server 8000 --bind 127.0.0.1 --directory src/evidence_review/web
```

1. Open [STAT6](http://127.0.0.1:8000/agent.html#stat6) and select **First held claim**. Find `pdb-9big` under **Citations submitted**.
2. Select **Next** twice. Look for the prediction in step 8 and the same structure in step 9.
3. Select **Final answer**. Compare the first sentence about the verifier with the verdict in step 7.

Try [KM12](http://127.0.0.1:8000/agent.html#km12) or [Dasatinib](http://127.0.0.1:8000/agent.html#dasatinib). The browser displays saved calls. It runs no new checks. For **Paper examples**, use the [full web app](docs/guide.md#scripted-walkthrough).

## Run locally

For the MCP server, tests and full app, install from the repository root with Python 3.11 or newer.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
```

### Use an existing agent

Register the server in your preferred client from the repository root. The client launches it over stdio. You can skip the web server.

**Claude Code**

```sh
claude mcp add --transport stdio compound-evidence -- "$PWD/.venv/bin/evidence-mcp"
claude mcp get compound-evidence
```

**Codex**

```sh
codex mcp add compound-evidence -- "$PWD/.venv/bin/evidence-mcp"
```

Start the client in this repo. Paste the [lab meeting prompt](#give-this-to-your-agent). For a new question, use `/investigate-evidence` in Claude Code or `$investigate-evidence` in Codex followed by your question.

A fresh agent may catch the mismatch on its own. Your client login covers the agent. To get a separate model verdict, [configure a verifier](docs/guide.md#configure-live-mode) in the server environment. The [public recorder](docs/guide.md#record-a-different-question-with-codex) uses a signed-in Codex CLI instead.

### Check citations without a model

```sh
python examples/verify_stat6.py
```

The [stdio client](examples/verify_stat6.py) changes the test. Both citations now belong to Pfizer, but they describe a ranking and a prediction. The ledger returns `insufficient` with `publishable: false`. [The regression test](tests/test_gate.py#L55-L70) covers both this case and the wrong compound in call 7.

### Checks

```sh
python -m unittest discover -s tests -v
python -m examples.evaluate_agent results
```

The tests exercise a real MCP connection and use controlled provider responses. The evaluation command recomputes the table from [published observations](docs/agent-results.json) without calling a model.

## More examples

<a id="work-with-local-assay-data"></a>
<a id="scripted-walkthrough"></a>
<a id="configure-live-mode"></a>

[Import assays](docs/guide.md#work-with-local-assay-data) · [Search Europe PMC](docs/guide.md#look-up-a-paper-outside-the-local-dataset) · [Configure live reviews](docs/guide.md#configure-live-mode) · [Run scripted paper examples](docs/guide.md#scripted-walkthrough)

<a id="control-what-leaves-the-machine"></a>

Keep private files under `.review/`. A connected MCP client can read the configured dataset even when remote verification is disabled. [Review what leaves the machine](docs/guide.md#control-what-leaves-the-machine).
