# Compound Evidence Review

Review a compound claim against the observations an agent retrieved, including evidence it left out of its proposed answer. The demo opens with a short answer and figure links. **Replay steps** shows the searches, records, proposed claims and verification decisions.

## Questions from the papers

- **Ptarmigan-1 · STAT6** (`#stat6`, default). Does the AK-1690 crystal structure confirm where the Pfizer patent compounds bind STAT6? Compare [Figure 6](https://www.biorxiv.org/content/10.64898/2026.07.28.741295v1.full#F6) and [Supplementary Figure 6C](https://www.biorxiv.org/content/10.64898/2026.07.28.741295v1.full#F12) with [PDB 9BIG](https://www.rcsb.org/structure/9BIG). The structure is specific to AK-1690. The preprint reports a predicted site for the patent series. The label `Pfizer patent series` groups the authors’ benchmark compounds, with the mean localization profile limited to the top ten.
- **Regulome · Menin** (`#menin`). Does losing Menin from chromatin establish degradation? [Figure 5A](https://www.biorxiv.org/content/10.1101/2025.06.14.659727v2.full#F5) of the regulome preprint shows a corresponding rise in nucleoplasmic Menin for both M-1121 and VTP50469. Open a held verification step to see the fraction omitted from the claim.
- **decryptM · ERK** (`#erk`). Does a cellular response establish direct binding? [Figure 1G](https://pmc.ncbi.nlm.nih.gov/articles/PMC7615311/#F1) separates cellular phosphoproteomics from the Kinobeads assay.

These independent examples use manually curated public findings. The saved summaries, drafts and verifier responses are scripted. Searches, citation checks and the requirement for binding evidence run through the same ledger as live reviews. No Talus systems or private data are accessed. Select a paper to fill the live form when a model is configured. Only **Run review** submits the question to that model, using the configured dataset.

## Run locally

Requires Python 3.11 or newer.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
uvicorn evidence_review.app:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. To build the keyless static example, run `python -m evidence_review.demo --output dist` and serve `dist/` from an ordinary static web host.

## Use an existing agent

Run `evidence-mcp` as a local stdio server. It provides `search_evidence`, `get_source`, and `verify_claim`. The calling client manages its model connection. For example, when started from this repo:

```sh
codex mcp add compound-evidence -- "$PWD/.venv/bin/evidence-mcp"
claude mcp add --transport stdio compound-evidence -- "$PWD/.venv/bin/evidence-mcp"
```

Try asking the agent to compare `AK-1690` and `Pfizer patent series` for `STAT6` using `search_evidence`. Ask it to retrieve the sources with `get_source`, separate predictions from structural findings and call `verify_claim` with the exact proposed statement, type, and source IDs. Use `reported_prediction` for a model prediction and `direct_binding` for a binding claim. A client receives the verdict and decides how to use it. The web review itself only marks a conclusion supported if it cleared the gate.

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

Supply a `report.pg_matrix.tsv` and a CSV sample manifest with `run,compound,condition,replicate,source_url`. Run names must match the matrix headers. Quantities are treated as protein-group abundance in the source matrix's units. Ambiguous protein groups keep their group identifier. Missing or zero values produce no evidence row.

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
