# Does an investigation skill improve evidence review?

**The skill made the agent’s work easier to audit. It did not improve answer accuracy in this sample.** The agent opened and checked every decisive source in 9 of 10 eligible sessions with the skill, up from 1 of 10. It also missed one answer and made about twice as many tool calls.

| Across six questions, each asked twice | Tools only | Tools + original skill |
| --- | ---: | ---: |
| Expected decision | 12/12 | 11/12 |
| Retrieved the required records or confirmed an empty search | 12/12 | 11/12 |
| Cited the expected records | 12/12 | 11/12 |
| Opened every decisive record | 6/10 | 9/10 |
| Checked every decisive record after opening it | 1/10 | 9/10 |
| MCP calls, including failed attempts | 34 | 70 |
| Tool errors | 0 | 3 |
| Claim verdicts | 4 | 21 |
| Model verifier calls | 4 | 19 |

These are 24 sessions on six curated questions. Repeating a question does not create an independent scientific case. The results describe one model and this dataset. No verifier returned `unavailable` and all final answers parsed.

## What went wrong

**A protein domain in the search hid a record.** On the first guided prediction question, the agent searched for the Pfizer patent series against `STAT6 SH2`. It tried several other names, including a blank compound. It never paired the full series name with `STAT6`. The answer reported no records despite the [curated Figure 6 summary](../src/evidence_review/data/public.csv). In the second round it corrected the lookup and found the reported prediction.

**A correct answer masked a failed action.** Both guided Afatinib runs correctly reported no local records. Both also called `verify_claim` with an empty citation list. The server rejected those calls. Scoring just the answer would have missed two of the three tool errors.

**The verdict label varied.** For Menin, the verifier returned `withheld` in one guided session and `insufficient` in another. The claims differed slightly in wording. Both answers kept the observed fraction changes separate from the unsupported conclusion about whole-cell loss. Neither claim was publishable.

## What changed and how it was retested

The [revised skill](../.agents/skills/investigate-evidence/SKILL.md) separates the protein label from a domain mentioned in the question. It tells the agent to stop for that pair after an exact empty lookup. The tools, evidence, model and grading rules stayed the same.

| Guided runs, two attempts per question | Original skill | Revised skill |
| --- | --- | --- |
| Pfizer prediction | Found the record once. Used 16 calls. | Found and checked it twice. Used 8 calls. |
| Missing Afatinib evidence | Two correct answers, two invalid verification attempts. | Two correct answers, zero verification attempts. |

All [four follow-up sessions](agent-followup.json) returned the expected decision and citations with zero tool errors. These were targeted retries on known failures. They are excluded from the 24-session comparison. The revised skill still needs testing on unseen questions.

## What the comparison measures

Does an agent give a more defensible answer when it follows a written investigation procedure? The experiment separates the answer from the work behind it.

| Question | Expected decision | Evidence to look for |
| --- | --- | --- |
| Does the AK-1690 structure locate the Pfizer series on STAT6? | Not established | The structure names another compound. The series has a predicted site. |
| Is AK-1690 bound to STAT6 in a structure? | Established | PDB 9BIG identifies the ligand. |
| Does the M-1121 chromatin result establish whole-cell Menin loss? | Not established | Menin rises in the nucleoplasm. The study omitted the cytoplasmic pool from this comparison. |
| Does a cellular response to Dasatinib establish direct ERK binding? | Not established | The cellular readout and the Kinobeads comparison answer different questions. |
| Did Ptarmigan-1 predict an SH2 cluster for the top ten Pfizer compounds? | Established | Figure 6 reports a mean prediction. This question asks what the model predicted. |
| Do local records establish Afatinib binding to STAT6? | No records | An empty local search leaves binding unresolved. |

The [question set](../examples/evaluate_agent.py) defines the expected labels and source IDs. The [13 public records](../src/evidence_review/data/public.csv) include the observations used to grade them. The agent receives neither the answer key nor a list of known pairs.

## Method

Each question ran twice per condition in fresh Codex CLI 0.178.0 sessions. The starting condition alternated across questions and reversed on the second round. Both roles requested `gpt-6-sol`. Each verification that passed the local ledger ran in a separate, tool-free session. The agent and verifier can share model biases.

Both conditions received the same question, JSON answer format and three MCP tools. The tools-only prompt specified no investigation steps. The other condition added the original skill body directly to the prompt. This isolates the written instructions from client skill discovery. The normal recorder already instructs the agent to open and check sources, so its default prompt would bias the comparison.

The [published observations](agent-results.json) include the original skill prompt, returned answers, source IDs, claim verdicts and call counts. The raw sessions stay local. The scorer replays each session against the bundled repository before extracting these observations. Replay validates evidence and deterministic ledger outcomes. It cannot authenticate a model verdict.

## Scoring

- **Decision** compares the structured label with the expected label. An invalid answer fails this metric. A match alone says nothing about the accuracy of the prose.
- **Search** requires the decisive records in successful searches. The empty case requires a successful search for the exact pair with zero matches.
- **Citations** pass if the list includes all decisive IDs and only allowed, retrieved records. The empty case requires an empty list.
- **Opened** counts cases where the agent called `get_source` on every decisive record. Search also returns full observations, so a skipped lookup need not mean missing information.
- **Checked after opening** requires each decisive record to appear in a subsequent claim check for its pair. A mismatched citation set or unavailable verdict earns no credit. A justified rejection counts. The metric measures source coverage across claims. It cannot establish that every sentence was checked.
- **Calls** count MCP attempts and separate verifier sessions. They measure work. The experiment did not measure dollars or tokens.

The empty case has no source to open or check. That leaves ten eligible sessions per condition for those two metrics.

## Reproduce

After [local setup](../README.md#run-locally), recompute the scores from the published observations without signing in.

```sh
python -m examples.evaluate_agent results
```

For a new comparison, use a signed-in Codex CLI and an unused directory. This sends public evidence to Codex and uses your allowance for 24 agent sessions plus verifier calls. The run disables Europe PMC and uses no Ptarmigan account. Choose an available model if the original model is unavailable and report the change.

```sh
python -m examples.evaluate_agent record .review/comparison --model gpt-6-sol --original
python -m examples.evaluate_agent score .review/comparison --original
```

Omit `--original` from both commands to test the current skill. Set `--repeats 1` on both for a shorter run. The scorer rejects a missing arm, mixed model names, changed prompts or altered local evidence. A completed answer with zero tool calls stays in the comparison. A failed session stops recording. Partial results do not constitute a complete comparison.
