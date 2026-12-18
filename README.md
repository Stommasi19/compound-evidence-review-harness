# Compound Evidence Review

An MCP server for checking scientific claims against assay results and papers. An agent searches the evidence, opens the sources and submits each claim with its citations. A scientist can inspect the verdicts and challenge individual findings.

**Can a crystal structure for one compound confirm where another binds?** [PDB 9BIG](https://www.rcsb.org/structure/9BIG) shows AK-1690 bound to STAT6. The ledger catches the compound mismatch when the agent cites it for Pfizer’s patent series. [Ptarmigan-1, Figure 6](https://www.biorxiv.org/content/10.64898/2026.07.28.741295v1.full#F6) supports a narrower claim about the **predicted** binding site.

![STAT6 review from question to verdict. The ledger withholds the binding claim and the verifier supports the narrower SH2 prediction.](docs/stat6-trace.gif)

[Inspect all 10 MCP calls](src/evidence_review/web/codex-stat6.json) · [Read the source records](src/evidence_review/data/public.csv) · [Review the KM12 measurements](#km12-case-study)

The animation summarizes a recorded Codex session. It groups related calls and preserves the original question, two main claims and final answer. **You can replay it or connect Claude Code without installing Codex.** [Run locally](#run-locally) · [Connect an agent](#use-an-existing-agent)

## Run locally

From the repository root, install with Python 3.11 or newer.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
```

**Replay without credentials.** Run the following command and open [STAT6](http://127.0.0.1:8000/agent.html#stat6), [Dasatinib](http://127.0.0.1:8000/agent.html#dasatinib) or [KM12](http://127.0.0.1:8000/agent.html#km12). Step through the recorded searches, source records, verdicts and answer. Replays make no model calls.

```sh
uvicorn evidence_review.app:app --host 127.0.0.1 --port 8000
```

## Use an existing agent

**Claude Code** can launch the installed server directly. Skip the web server for this path. From the repository root, run these commands and look for `Connected`.

```sh
claude mcp add --transport stdio compound-evidence -- "$PWD/.venv/bin/evidence-mcp"
claude mcp get compound-evidence
```

Start Claude Code in this directory and try the question from the GIF.

> Use compound-evidence to search for AK-1690 and Pfizer patent series separately against STAT6. Open the sources. Does the AK-1690 crystal structure confirm where the Pfizer patent series binds STAT6? Check that claim as direct_binding with both the structure and the Pfizer prediction as citations. Check the narrower SH2 prediction separately as reported_prediction. Show the source links and each tool verdict.

The server exposes `search_evidence`, `get_source` and `verify_claim` over stdio. Other MCP clients can launch the same executable. See [Claude Code MCP setup](https://code.claude.com/docs/en/mcp).

| What you want to do | What you need |
| --- | --- |
| Search, open sources and run citation checks | Your MCP client. The ledger can withhold the Pfizer claim because the structure belongs to AK-1690. |
| Get a separate model verdict for a claim that passes the ledger | [Configure a verifier](#configure-live-mode) in the server environment. Claude Code’s login stays with the client. Without a verifier, these checks return `unavailable`. |
| Record a new session with the bundled recorder or reassess an investigation | A signed-in Codex CLI. This requirement applies to those example workflows. |

<details>
<summary>Connect Codex instead</summary>

```sh
codex mcp add compound-evidence -- "$PWD/.venv/bin/evidence-mcp"
```

</details>

## KM12 case study

**Can we extend a whole-cell finding to chromatin?** The [KM12 recording](src/evidence_review/web/codex-km12.json) follows a Codex session through the original replicate values, matched vehicle comparisons and an independent verifier session per claim. After [local setup](#run-locally), open [the replay](http://127.0.0.1:8000/agent.html#km12) without a login.

In this run Codex made six searches, opened 11 sources and checked 14 claims. **C13** asked whether GSPT1 was unchanged in chromatin with JWJ-01-378. The verifier marked it insufficient. In **C12**, read “unchanged” as a description of the observed lysate medians. A ratio near 100% does not establish equivalence.

The [published matrices](https://www.ebi.ac.uk/pride/archive/projects/PXD065035) contain protein-group abundance measurements. Each percentage below divides the median of three lysate readings by the matched DMSO median at 2 h. Both compounds were measured at 0.1 µM.

| Protein group | JWJ-01-378 | CG-428 |
| --- | ---: | ---: |
| NTRK1 | 33.0% | 45.4% |
| GSPT1 | 99.3% | 67.1% |

The GSPT1 pattern is consistent with the separate immunoblot findings in [Kumar et al., Figure 4A–B](https://pmc.ncbi.nlm.nih.gov/articles/PMC13019748/#fig4). The recorder includes two curated summaries of that figure. These descriptive ratios alone establish neither a degradation mechanism nor fusion-specific identity.

**Where a scientist comes in.** For JWJ-01-378, chromatin replicate 2 reports GSPT1 at 29,751,400 matrix units. The other replicates report 30,997.9 and 30,047.8. The NTRK1 cell for the same run is blank. The demo retains every reading and skips the ratio for incomplete triplicates or a tenfold or greater spread within a triplicate. This is a demo review rule. A scientist should inspect the source run before drawing a conclusion about this fraction.

To repeat the analysis with a signed-in Codex CLI, use a new output path. The first command sends public evidence to Codex. The second imports the recording offline.

```sh
python examples/capture_codex.py --km12 --local-only --output .review/km12.json \
  'In KM12 at 2 h and 0.1 µM, what percentage of vehicle remains for NTRK1 and GSPT1 in lysate for JWJ-01-378 and CG-428? Is the GSPT1 pattern consistent with Figure 4? Can we extend it to chromatin? Flag any run for scientist review.'
python -m examples.investigate start --recording .review/km12.json
```

Omit `--local-only` to also allow a live Europe PMC search for PMID 41908584. The saved example uses the bundled panel and figure summaries. It works independently of full-text service availability. To challenge the recorded chromatin finding, import the bundled run, then [recheck](#challenge-one-finding) C13. Rechecks send the public claim and your reason to Codex. Claim numbers can differ in a fresh recording.

```sh
python -m examples.investigate start --recording src/evidence_review/web/codex-km12.json
# Replace ID with the identifier printed on the first line.
python -m examples.investigate recheck ID --base 1 --select C13 --flag C12 \
  --judgment 'Keep fractions separate.' \
  --reason 'Do the three JWJ-01-378 chromatin intensities support a claim of stability without resolving replicate 2?'
```

<details>
<summary>Rebuild the 35 measurements from the deposited files</summary>

Download the [lysate matrix](https://ftp.pride.ebi.ac.uk/pride/data/archive/2026/04/PXD065035/diann_report.pg_matrix_lysate.tsv) and [chromatin matrix](https://ftp.pride.ebi.ac.uk/pride/data/archive/2026/04/PXD065035/diann_report.pg_matrix_chromatin.tsv) into `.review/` using the original names. The [preparation script](examples/prepare_km12.py) verifies both SHA-256 fingerprints and selects nine runs per fraction. It keeps the original row, sample column, group identifier and file digest in the [public panel](src/evidence_review/data/km12.csv).

```sh
python -m examples.prepare_km12 .review .review/rebuilt.csv
cmp .review/rebuilt.csv src/evidence_review/data/km12.csv
```

</details>

## Record a different question with Codex

After [local setup](#run-locally), run this with the virtual environment activated and Codex signed in through ChatGPT. Tested with Codex CLI 0.178.0.

```sh
python examples/capture_codex.py --output .review/my-run.json
```

The recorder starts its own MCP server over stdio. No web server or separate MCP process is required to record a question. Codex receives the available compound and protein names and must call the tools for the observations. Name the compounds explicitly when possible, for example “Do the assays support direct ERK binding by Afatinib or Dasatinib?”

Try asking “Does the decrease in chromatin-associated Menin after M-1121 treatment establish whole-cell loss?” Choose a new filename for each run. In the web app select **Replay Codex runs → Open local transcript** and pick the JSON. Your browser reads it locally. You can also replay the three included sessions without a login.

[The recorder](examples/capture_codex.py) gives a fresh, read-only Codex session access to the three local evidence tools and three Europe PMC tools. Add `--local-only` to disable Europe PMC. Codex still receives the public question and evidence. Codex chooses the searches, citations and claims. The ledger checks the compound, target and evidence type. For claims that pass those rules, a separate Codex session receives the claim, citations and matching observations, including any omitted by the agent. It returns a verdict and reason. If that session fails, the verdict is unavailable.

This uses your Codex allowance for the agent and each model check. The question and retrieved public evidence go to Codex. Keep private data out of the prompt. The recorder ignores custom datasets and provider settings, uses no API key and leaves your global MCP configuration unchanged.

The two sessions share a model provider and can make the same mistake. The instructions include evidence rules. A supported verdict applies to a specific statement in context. The final summary is written by the agent. New runs may differ.

## Work with local assay data

SQLite can now store numerical results from several assays in one read-only dataset. Each result retains the run, sample, condition, replicate, original units, source file fingerprint and row. Processed values can cite their raw inputs. Literature lookups and investigation history remain separate.

After [local setup](#run-locally), build a snapshot from the examples. Use a new output name for each version.

```sh
python -m evidence_review.assays .review/demo-assays.sqlite3 \
  src/evidence_review/data/bindingdb.csv examples/assays/plate.csv \
  --diann examples/assays/matrix.tsv examples/assays/samples.csv

EVIDENCE_DB="$PWD/.review/demo-assays.sqlite3" evidence-mcp
```

The second command starts a stdio server for an MCP client. Set the same environment variable when launching the web app to use this database for configured live reviews. Leave `EVIDENCE_FILE` unset. The original curated examples remain available without configuration.

| Source | What the 56-row demo contains | Question to try |
| --- | --- | --- |
| [BindingDB](src/evidence_review/data/bindingdb.md) | 50 published Kd measurements from one study, marked `reference` | What was measured for Dasatinib and EPHA2? Which construct? |
| [Plate export](examples/assays/plate.csv) | Two synthetic raw signals and their reported mean | Which readings contribute to the mean for Example A and Target X? |
| [DIA-NN matrix](examples/assays/matrix.tsv) | Three synthetic protein-group quantities from two runs | What else was measured for Example A and Target X? |

Ask the agent to use `search_evidence`, then `get_source` on a result and each ID under `measurement.derived_from`. The plate mean of 156.35 RFU links to 0 and 312.7 RFU. The database records the supplied mean and its inputs. It does not calculate or validate the analysis. For large pairs, pass `next_offset` as `offset` to inspect the next page. Verification stays incomplete above the 24-record context limit.

For new measurement rows, only a processed `binding` assay with an exact positive `Kd` in recognized molar units qualifies for the direct-binding gate. A verifier still checks the precise claim and conditions. Activity, abundance and raw intensity remain visible alongside it. The database keeps the original values and units without averaging across assays.

### Try the public assay panel with Codex

```sh
python examples/capture_codex.py --assay-demo --local-only --output .review/panel.json \
  'What binding measurement is reported for Dasatinib and the EPHA2 kinase domain? Check the exact claim against the recorded result. What can we conclude about the full-length protein?'
python -m examples.investigate start --recording .review/panel.json
```

The public recorder builds an isolated SQLite copy of the bundled reference panel. It ignores private databases and custom CSV settings. In a live run Codex supported the [0.85 nM domain measurement](https://bindingdb.org/rwd/jsp/dbsearch/Summary_ki.jsp?entryid=50038921&ki_result_id=50897906&reactant_set_id=50897906) and marked both full-length claims insufficient. Open the JSON in **Replay Codex runs** to inspect the result and verdicts. Omit `--local-only` to enable the approved public searches too.

### Import your own results

- Copy the [plate CSV layout](examples/assays/plate.csv) for a tabular export. Supply a unique run per source and assay. Each `result_id` is unique within a run. Use `raw` or `processed` for stage and `local`, `reference` or `synthetic` for origin. Use a finite numeric value, a comparison operator (`=`, `<`, `<=`, `>`, `>=`) and units. A zero in a raw signal is retained. Generic assay labels are accepted.
- The optional `derived_from` column lists raw result IDs separated by `|`, within the same file, run, compound and target. Use an optional HTTP(S) `source_url` for a linked record. A local file needs no public URL. Keep the original files alongside the database to check their hashes.
- Repeat `--diann MATRIX MANIFEST` for additional matrices. Use [this sample manifest](examples/assays/samples.csv), matching each run to a matrix column. Origin defaults to `local`. The importer retains both file hashes. It skips DIA-NN missing and zero quantities and preserves ambiguous protein groups. The legacy CSV exporter below remains available.
- The importer handles tabular exports only. Keep proprietary instrument binaries in their original storage. A new build either publishes a complete snapshot or fails without overwriting the previous one. Open a new server session on the desired snapshot. The separate investigation database stores the records reviewed in each revision.

Keep private exports and databases under the ignored `.review/` directory. An MCP client can read the configured data, so use an approved client. External model verification and drafting with custom data require `EVIDENCE_ALLOW_REMOTE=1`. The standalone MCP server only enables literature tools when you supply approved public queries.

## Look up a paper outside the local dataset

The recorder and `investigate start --question` ask Codex to search Europe PMC for relevant information even if the local evidence agrees. By default they allow exact queries for the bundled public compound and target pairs. For another topic, use `--public-query` to replace those defaults with one or more approved queries. Repeat the flag for each query.

```sh
python examples/capture_codex.py \
  'What does PMID 41237375 report about Dasatinib and EPHA2? Check its characterization of Dasatinib as a reported observation, and separately whether the cited passage alone establishes direct binding.' \
  --public-query 'EXT_ID:41237375 AND SRC:MED' --output .review/paper.json
python -m examples.investigate start --recording .review/paper.json
```

In a live Codex run, the local lookup returned zero rows. Europe PMC found [PMID 41237375](https://europepmc.org/article/MED/41237375). Both full-text attempts timed out. Across seven MCP calls, Codex retrieved and cited the abstract, the verifier supported a claim about what the abstract reported, and the ledger found insufficient evidence for direct binding. Open the recording in **Replay Codex runs** to compare the agent's answer with each checked claim. Results can change with availability and model behavior.

1. `search_literature` returns up to five hits with publication identifiers and a total count. A search hit alone cannot be cited. Narrow the query to explore other results.
2. `get_paper` opens a hit and returns four passages per page. Pass `next_offset` as `offset` for another page. For open articles with a PMCID the connector requests body paragraphs, retries a timeout once and falls back to the abstract when possible. It flags missing text. Figures, tables and supplements may need separate review.
3. `extract_evidence` accepts a returned passage ID and exact compound and target labels present in that passage. It copies the text with markup removed and whitespace normalized. The agent cannot supply a quote. `get_source` shows the citation. `verify_claim` evaluates extracted records alongside local records for the same pair. An abstract can support what it explicitly reports. A passage alone cannot clear the ledger's direct-binding requirement.

The scientist can inspect all returned hits and passages, even ones the agent omitted. Only extracted passages enter the verifier's context. A recheck uses the saved passages without another Europe PMC lookup. Import checks the chain from search to passage to citation, including the passage digest. Import also repeats each local search against the bundled snapshot, checks source IDs, and reconstructs the verification context in call order. This detects missing local observations without contacting Codex. It cannot authenticate a recorded model response. Only import files you trust.

### Control what leaves the machine

The standalone `evidence-mcp` server keeps literature disabled by default. Start it with `evidence-mcp --public-query 'Dasatinib AND EPHA2'` to enable the same three literature tools for an existing client. Supply the exact query to the agent. The web review form continues to use its configured dataset.

For internal work, have the scientist approve public search terms before enabling them. Never put private identifiers in the flag. Only approved queries and returned PMC identifiers are used to contact Europe PMC. The server rejects other terms before sending a request. This restriction applies to the literature connector. Your agent client and configured verifier have separate data access. The Codex recorder is for public questions only.

## Challenge one finding

From the project root after [local setup](#run-locally), import the included four-claim STAT6 recording. This is offline. Each import prints a new investigation ID on its first line.

```sh
python -m examples.investigate start --recording src/evidence_review/web/codex-stat6.json
```

To start fresh instead, use `start --question "Compare the evidence for AK-1690 and the Pfizer patent series on STAT6."`. Both modes accept repeated `--assume "…"` arguments. The fresh run uses your Codex login. Claim IDs follow the order of calls in that recording, so inspect the IDs before choosing.

For the included recording, **C2** is the prediction about the patent series. **C1** concerns experimental confirmation. Replace the example ID below with the one printed at import.

```sh
ID=your_investigation_id
python -m examples.investigate show "$ID"
python -m examples.investigate recheck "$ID" --base 1 --select C2 --flag C1 \
  --judgment "Limit this interpretation to the top ten." \
  --reason "Does the mean profile justify a statement about every compound?"
python -m examples.investigate compare "$ID" 1 2
python -m examples.investigate show "$ID" --revision 1
```

The scientist's judgment stays separate from the verifier's assessment. Codex receives the reasoning as a concern to examine. Each selected claim goes through citation checks before a model runs. The ledger preserves the previous verdict on flagged claims and marks them **New evidence not reviewed**. The other findings carry forward. Rechecking a claim that the ledger rejects costs zero verifier calls.

A fresh [four-claim run](docs/reassessment.md) used three verifier calls initially and one on revision 2. Counts describe verifier invocations, not tokens or costs. An unavailable verifier leaves its reason and a next step.

### Review in agent chat

For a chat client with its working directory at the project root, start a dedicated stdio server with `.venv/bin/python -m examples.investigate serve ID` using the actual investigation ID. To register it in Codex from that directory, use the following command.

```sh
codex mcp add investigation-review -- "$PWD/.venv/bin/python" -m examples.investigate --db "$PWD/.review/investigations.sqlite3" serve "$ID"
```

Ask the agent to call `inspect_revision`, explain which claims share evidence and wait for your choice. Use `reassess_findings` with the base revision and your selected IDs, then `compare_revisions`. Review the requested IDs before approving a write. The server checks the base revision and IDs. The client controls human approval. The original `evidence-mcp` server remains read-only.

Use **public data only**. The demo stores snapshots in `.review/investigations.sqlite3` by default. Rechecking sends the claim, matching public evidence and your reason to Codex. A connected agent can read the chosen investigation, including your notes. Only import trusted recordings. The importer checks public evidence records against the selected bundled dataset, but cannot authenticate a recording's author or model verdicts. These commands work independently of the web review audit log.

## Scripted walkthrough

After [local setup](#run-locally), open [the review page](http://127.0.0.1:8000/) and select **Replay steps**. Expand **Review process** to inspect the trace. To build the static example, run `python -m evidence_review.demo --output dist` and serve `dist/` from a static web host.

The [17-step STAT6 walkthrough](docs/stat6-review.gif) shows the same evidence checks with a fixed draft and scripted model verdicts. The SQLite lookups and ledger rules run locally. [Reproduce the binding decision over MCP](examples/verify_stat6.py) without a model.

For a recorded agent session, [watch the Dasatinib terminal replay](docs/codex-review.gif) or [inspect its nine calls](src/evidence_review/web/codex-dasatinib.json). The verifier withheld direct ERK binding and supported the narrower observation that Kinobeads detected no interaction under the tested conditions.

## Questions from the papers

- **Ptarmigan-1 · STAT6** (`#stat6`, default). Does the AK-1690 crystal structure confirm where the Pfizer patent compounds bind STAT6? Compare [Figure 6](https://www.biorxiv.org/content/10.64898/2026.07.28.741295v1.full#F6) and [Supplementary Figure 6C](https://www.biorxiv.org/content/10.64898/2026.07.28.741295v1.full#F12) with [PDB 9BIG](https://www.rcsb.org/structure/9BIG). The structure is specific to AK-1690. The preprint reports a predicted site for the patent series. The label `Pfizer patent series` groups the authors’ benchmark compounds, with the mean localization profile limited to the top ten.
- **Regulome · Menin** (`#menin`). Does losing Menin from chromatin establish degradation? [Figure 5A](https://www.biorxiv.org/content/10.1101/2025.06.14.659727v2.full#F5) of the regulome preprint shows a corresponding rise in nucleoplasmic Menin for both M-1121 and VTP50469. Open a held verification step to see the fraction omitted from the claim.
- **decryptM · ERK** (`#erk`). Does a cellular response establish direct binding? [Figure 1G](https://pmc.ncbi.nlm.nih.gov/articles/PMC7615311/#F1) separates cellular phosphoproteomics from the Kinobeads assay.

These examples use manually curated public findings. No Talus systems or private data are accessed. With a model configured, selecting a paper fills the form. **Run review** submits that question against the configured dataset.

## Check citations without a model

After installation, run `python examples/verify_stat6.py`. The script starts a local MCP server, retrieves two Pfizer records and submits a direct-binding claim. Both citations match the compound, but neither reports direct binding. The ledger returns `insufficient`. In the GIF the agent pairs the Pfizer prediction with the AK-1690 structure. That compound mismatch triggers `withheld`.

```json
{
  "status": "insufficient",
  "publishable": false,
  "verifier": "ledger",
  "reason": "The citations lack direct binding evidence for this compound and target."
}
```

## Configure live mode

Set `REVIEW_MODEL` to enable submissions. Set `REVIEW_BASE_URL` to an OpenAI-compatible API base including its version path. Use `REVIEW_API_KEY` for custom endpoints that require authentication. Without it, the server uses `OPENAI_API_KEY` only for `https://api.openai.com` and `ANTHROPIC_API_KEY` only for `https://api.anthropic.com`, both on the default HTTPS port. Drafting and verification bypass environment proxies for `localhost`, `127.0.0.1`, and `::1`.

Jev is optional. With `TYPESAFE_API_KEY` configured, it verifies first; `JEV_MODEL` can pin its model. Without Jev, or when Jev cannot return a usable verdict, verification reuses the configured model endpoint. Set `REVIEW_VERIFIER_MODEL` to choose a cheaper model on that endpoint; it defaults to `REVIEW_MODEL`. A valid unsupported or insufficient Jev verdict is final. If neither verifier can return a verdict, the claim remains unavailable.

For example, with a Claude API key in the server environment:

```sh
export REVIEW_BASE_URL=https://api.anthropic.com/v1
export REVIEW_MODEL=claude-sonnet-4-6
export REVIEW_VERIFIER_MODEL=claude-haiku-4-5
```

The MCP client can search and retrieve evidence with its own agent model. For `verify_claim`, configure either Jev or a verification model in the server environment; the MCP connection does not supply the agent's API credentials. Set only `REVIEW_VERIFIER_MODEL` if this MCP server needs a verifier but won't run web drafts.

Each completed live web review records its searches, sources, proposed claims, and verdicts in `.review/ledger.sqlite3`. The ledger names the verifier used and records a fallback when one occurred. Set `REVIEW_LEDGER` to use a different local path.

GitHub Pages can serve the saved static example. Host the FastAPI service separately for live requests, and put any hosted Jev or provider key in that service's environment. Give reviewers the demo URL or the MCP setup instructions.

Set `EVIDENCE_FILE` to load a CSV with the same columns as the [example](src/evidence_review/data/public.csv). A private evidence export uses the local store. To allow an external provider to receive custom dataset records, the operator must explicitly set `EVIDENCE_ALLOW_REMOTE=1`. The server sends the records needed to evaluate each claim.

## Import a DIA-NN protein-group matrix

Supply a `report.pg_matrix.tsv` and a CSV sample manifest with `run,compound,condition,replicate,source_url`. Run names must match the matrix headers. Quantities are treated as protein-group abundance in the source matrix's units. Ambiguous protein groups retain their full identifier. For labels over 100 characters, search using `group-` followed by the SHA-256 of the full group identifier. The source locator retains the original. Missing or zero values produce no evidence row.

```sh
python -m evidence_review.diann report.pg_matrix.tsv samples.csv imported-evidence.csv
EVIDENCE_FILE=imported-evidence.csv evidence-mcp
```

The importer creates a new file and refuses to overwrite an existing one. Keep the source URL and manifest with the export. [DIA-NN output format](https://github.com/vdemichev/diann#output) · [Public example matrix](https://github.com/czbiohub-sf/protdata)

## Checks

```sh
python -m unittest discover -s tests -v
```

The suite exercises retrieval, dataset replacement, DIA-NN import, citation checks, contradictory evidence passed to the verifier, provider response parsing, the browser endpoint, and a real stdio connection using the Python MCP client. Provider HTTP calls in the suite use controlled responses. A live OpenAI-compatible and Jev run requires the operator to configure those endpoints.
