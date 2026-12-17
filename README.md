# Compound Evidence Review

Compare the assay evidence behind two compound claims. The app groups observations by compound, links each one to its source, and displays which proposed claims cleared the evidence gate. The public example is curated from [decryptM Figure 1G](https://pmc.ncbi.nlm.nih.gov/articles/PMC7615311/#F1). It is a saved replay with a scripted verifier. Live mode is a separate path.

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

Ask for evidence on Afatinib and ERK. Then call `verify_claim` with the exact proposed statement, type, and source IDs. A client receives the verdict and decides how to use it. The web review itself only marks a conclusion supported if it cleared the gate.

## Configure live mode

Set `REVIEW_MODEL` to enable submissions. Set `REVIEW_BASE_URL` to an OpenAI-compatible API base including its version path, and `OPENAI_API_KEY` if that endpoint requires it. Set `TYPESAFE_API_KEY` for the Jev verifier and optionally `JEV_MODEL` to pin its model. Claims never receive a live supported verdict from an unavailable verifier. Each completed live web review records its searches, sources, proposed claims, and verdicts in a local SQLite ledger at `.review/ledger.sqlite3`. Set `REVIEW_LEDGER` to use a different local path.

Set `EVIDENCE_FILE` to load a CSV with the same columns as the [example](src/evidence_review/data/decryptm.csv). A private evidence export uses the local store. To allow an external provider to receive custom dataset records, the operator must explicitly set `EVIDENCE_ALLOW_REMOTE=1`. The server sends the records needed to evaluate each claim.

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
