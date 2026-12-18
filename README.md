# Compound Evidence Review

**Codex cited a real crystal structure for the wrong compound.** A read-only MCP server caught the mismatch before the claim reached a model verifier. The agent still got one detail wrong in its final answer.

[**Watch the walkthrough · 1 min 30 sec**](https://stommasi19.github.io/compound-evidence-review-harness/watch/) · [**Explore the 10 recorded calls**](https://stommasi19.github.io/compound-evidence-review-harness/agent.html#stat6) · [**Try the agent prompt**](#give-this-to-your-agent)

[![Play the full walkthrough. One STAT6 structure, two claims.](docs/walkthrough/poster.jpg)](https://stommasi19.github.io/compound-evidence-review-harness/watch/)

Full film · [1080p MP4](https://stommasi19.github.io/compound-evidence-review-harness/media/v1/stat6-1080p.mp4) · [720p MP4](https://stommasi19.github.io/compound-evidence-review-harness/media/v1/stat6-720p-slack.mp4) · [English captions](https://stommasi19.github.io/compound-evidence-review-harness/media/v1/stat6.vtt)

**Does the AK-1690 structure confirm where Pfizer’s compounds bind STAT6?** No. [PDB 9BIG](https://www.rcsb.org/structure/9BIG) shows AK-1690 bound to STAT6. [Ptarmigan-1, Figure 6](https://www.biorxiv.org/content/10.64898/2026.07.28.741295v1.full#F6) reports a mean **prediction** for the ten highest-ranked Pfizer compounds. The demo uses [curated public records](src/evidence_review/data/public.csv) and makes no live Ptarmigan request.

**Why keep the recording?** The [final answer](src/evidence_review/web/codex-stat6.json#L322) credits the model verifier with withholding the claim. [Call 7](src/evidence_review/web/codex-stat6.json#L149-L166) shows the ledger made that decision without calling the verifier. The agent writes its own summary.

<details>
<summary>Preview calls 7–9 in 18.5 seconds and inspect the citations</summary>

![The ledger withholds the Pfizer binding claim. The verifier supports the narrower prediction and AK-1690 binding.](docs/stat6-trace.gif)

| Call | What Codex submitted | What the evidence supports |
| --- | --- | --- |
| [7](src/evidence_review/web/codex-stat6.json#L149-L166) | Use the AK-1690 structure to confirm Pfizer compounds bind the STAT6 SH2 domain. | **Withheld by the ledger.** [PDB 9BIG](https://www.rcsb.org/structure/9BIG) identifies AK-1690. The citation fails the compound check. |
| [8](src/evidence_review/web/codex-stat6.json#L193-L209) | Describe the predicted site for the ten highest-ranked Pfizer compounds. | **Supported by the verifier.** [Ptarmigan-1, Figure 6B–C](https://www.biorxiv.org/content/10.64898/2026.07.28.741295v1.full#F6) reports a mean prediction in SH2. Individual binding sites remain unconfirmed. |
| [9](src/evidence_review/web/codex-stat6.json#L236-L252) | Use the same structure to establish that AK-1690 binds STAT6. | **Supported by the verifier.** The ligand now matches the claim. |

</details>

## Give this to your agent

Open this repo in Claude Code or Codex, or [download the STAT6 recording (JSON)](https://stommasi19.github.io/compound-evidence-review-harness/watch/#recording) and attach it to a chat. Paste this prompt to audit the saved run without installing anything.

```text
Audit the attached codex-stat6.json or read src/evidence_review/web/codex-stat6.json.
Using only the recording, what can I say at lab meeting about Pfizer’s compounds and STAT6?
Give me one slide sentence, cite the evidence IDs and flag any mismatch between
the recorded verdicts and the final answer. If the file is missing, ask for it.
```

<details>
<summary>Compare with an example answer</summary>

> The crystal structure shows AK-1690 bound to STAT6, while Ptarmigan-1 predicts SH2 engagement in the mean profile of the ten highest-ranked Pfizer compounds.

The key records are `pdb-9big` and `ptarmigan-pfizer-sh2`. A good audit keeps measured binding separate from a predicted site and identifies the ledger as the source of the first rejection.

</details>

**Want a fresh investigation?** [Connect the MCP server](#use-an-existing-agent) and run the investigation skill. A fresh agent may catch the mismatch before submitting a claim.

## KM12 case study

**Would you report that GSPT1 was unchanged in chromatin?** In lysate, the treated median was 99.3% of the vehicle median. Here are the chromatin readings from the same study for JWJ-01-378 at 2 h and 0.1 µM.

| Protein group, matrix units | Replicate 1 | Replicate 2 | Replicate 3 |
| --- | ---: | ---: | ---: |
| GSPT1 | 30,997.9 | **29,751,400** | 30,047.8 |
| NTRK1 | 6,204.76 | **Missing** | 10,172.3 |

I’d inspect replicate 2 before interpreting this fraction. The [comparison code](src/evidence_review/km12.py) preserves the extreme value and leaves the blank empty. It skips ratios for incomplete triplicates or a spread of at least tenfold. That threshold is a demo rule.

The verifier [accepted “unchanged” for lysate](src/evidence_review/web/codex-km12.json#L3830-L3839) and [found insufficient evidence for chromatin](src/evidence_review/web/codex-km12.json#L4053-L4067). I’d report the lysate ratio itself. A median near 100% alone cannot establish equivalence.

[Explore the KM12 replay](https://stommasi19.github.io/compound-evidence-review-harness/agent.html#km12) · [Inspect the 35 measurements](src/evidence_review/data/km12.csv) · [See the regression test](tests/test_km12.py#L76-L95) · [Rebuild from PXD065035](docs/guide.md#km12-case-study)

## Agent evaluation

**Did a written investigation procedure improve the answer?** I ran six questions twice per condition in 24 fresh Codex sessions. Both conditions used the same model, tools, evidence and ledger.

| Outcome | Tools alone | Tools + original skill instructions |
| --- | ---: | ---: |
| Expected decision | 12/12 | 11/12 |
| Opened and then checked every decisive source | 1/10 | 9/10 |
| MCP calls | 34 | 70 |
| Tool errors | 0 | 3 |

With the procedure, the agent checked more sources and made roughly twice as many calls. Decision accuracy did not improve. Both conditions used the ledger, so this comparison cannot measure its effect. Two sessions per condition had no records to inspect. The scorer leaves the final prose ungraded.

One guided run [reported no Pfizer records](docs/agent-results.json#L373-L388). The [experiment report](docs/agent-evaluation.md#what-went-wrong) traces the miss to searching for `STAT6 SH2` as the protein name. I revised the [skill](.agents/skills/investigate-evidence/SKILL.md) to keep the domain separate from the protein name and stop after an exact empty search. [Four targeted retests](docs/agent-followup.json) passed with zero tool errors. They cover known failures only.

[Read the experiment and scoring rules](docs/agent-evaluation.md) · [Recompute the scores offline](#checks)

## Architecture

![Claude Code or Codex calls the read-only MCP server. The ledger checks evidence from SQLite and either stops the claim or sends all matching records to the verifier.](docs/claim-check.png)

The agent chooses searches, opens sources and submits claims through [three MCP tools](src/evidence_review/mcp_server.py).

| Engineering decision | Failure it addresses |
| --- | --- |
| [Rebuild evidence for the compound and target](src/evidence_review/ledger.py#L34-L39) | A real citation can belong to another compound. [Local rules](src/evidence_review/ledger.py#L96-L123) also stop binding claims without binding evidence and checks exceeding 24 matching records. |
| [Give the verifier every matching record](tests/test_gate.py#L49-L54) | The agent can omit an inconvenient result. In [call 8](src/evidence_review/web/codex-stat6.json#L193-L233), the verifier receives both Pfizer records even though the agent cites only one. |
| [Append a revision in SQLite](src/evidence_review/investigations.py#L94-L102) | Rechecking a finding could erase the original assessment. A separate [investigation server](examples/investigate.py#L238-L261) writes revisions. The client controls human approval. |
| [Score decisions and actions separately](tests/test_agent_evaluation.py#L55-L83) | A correct answer can hide a failed tool call. The scores cover structured decisions and tool use. They cannot certify the final prose. |

Without a configured verifier, eligible claims return `unavailable`. Only `supported` sets `publishable: true`. A reviewer still needs to compare the summary with the checked claims.

### Challenge one finding

In a [separate example](docs/reassessment.md), I tested a reviewer’s challenge. Does a mean prediction apply to every compound? The recheck kept the verdict but limited the interpretation to the top ten. It used one verifier call and [preserved the original revision](src/evidence_review/investigations.py#L94-L102) in SQLite. [Reproduce the challenge](docs/guide.md#challenge-one-finding).

## Replay the investigation

Open [STAT6](https://stommasi19.github.io/compound-evidence-review-harness/agent.html#stat6), [KM12](https://stommasi19.github.io/compound-evidence-review-harness/agent.html#km12) or [Dasatinib](https://stommasi19.github.io/compound-evidence-review-harness/agent.html#dasatinib). The browser displays saved calls. It needs no login and runs no new checks.

1. In STAT6, select **First held claim**. Find `pdb-9big` under **Citations submitted**.
2. Select **Next** twice. Look for the prediction in step 8 and the same structure in step 9.
3. Select **Final answer**. Compare the attribution with the verdict in step 7.

## Run locally

<details>
<summary>Replay recordings locally with Python and no package installation</summary>

From the repository root, run the following command and open [the local viewer](http://127.0.0.1:8000/agent.html#stat6).

```sh
python3 -m http.server 8000 --bind 127.0.0.1 --directory src/evidence_review/web
```

For **Paper examples**, use the [full web app](docs/guide.md#scripted-walkthrough).

</details>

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

Start the client in this repo. Use `/investigate-evidence` in Claude Code or `$investigate-evidence` in Codex with the following question.

> Does the AK-1690 crystal structure confirm where the Pfizer patent series binds STAT6? Check each compound separately against STAT6 and distinguish direct binding from the reported SH2 prediction.

Your client login covers the agent. To get a separate model verdict, [configure a verifier](docs/guide.md#configure-live-mode) in the server environment. The [public recorder](docs/guide.md#record-a-different-question-with-codex) uses a signed-in Codex CLI instead.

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
