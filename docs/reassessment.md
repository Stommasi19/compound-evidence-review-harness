# One challenge in a four-claim investigation

A fresh Codex session retrieved the public STAT6 records and submitted four claims. The ledger stopped the first claim because the citations lacked direct binding evidence. Codex assessed the remaining three.

For the demonstration, we supplied a sample scientist challenge to C2 and marked C1 for later review. We reopened the SQLite database in another MCP process and compared revisions. The original snapshot was unchanged. Codex still supported C2, with a qualification on what the mean profile establishes.

The comparison below is the recorded text with the local investigation ID omitted. [Run the workflow](../README.md#challenge-one-finding) with the bundled example or a new recording. The bundled recording is a different run.

```text
Revision 1 → 2
Does the evidence show where the Pfizer patent series binds STAT6? Check exactly four claims separately: the series has a confirmed binding site, its predicted site is in SH2, AK-1690 binds STAT6 in the crystal structure, and the AK-1690 model prediction peaks at residue 566. For each claim use only records for its own compound.

C1 · carried forward · insufficient → insufficient
The Pfizer patent series has a confirmed binding site on STAT6.
ledger · The citations lack direct binding evidence for this compound and target.
New evidence not reviewed. Select this finding to reassess it.

C2 · rechecked · supported → supported
The predicted binding site of the Pfizer patent series is in the STAT6 SH2 domain.
Earlier assessment · Ptarmigan-1 explicitly predicts engagement in the STAT6 SH2 domain for the ten highest-ranked Pfizer patent compounds, and the retrieved context contains no contrary evidence.
Codex · Ptarmigan-1 predicts STAT6 SH2-domain engagement for the series based on the mean profile of its ten highest-ranked compounds, without establishing direct binding or individual predictions for every compound.

C3 · carried forward · supported → supported
AK-1690 binds STAT6 in the crystal structure.
Codex · The 3.30 Å X-ray crystal structure (PDB 9BIG) directly shows AK-1690 bound to STAT6, with no contrary assay results in the supplied context.

C4 · carried forward · supported → supported
The model prediction for AK-1690 engagement of STAT6 peaks at residue 566.
Codex · The cited model explicitly reports that predicted AK-1690 engagement of STAT6 peaks at residue 566, and the retrieved crystal structure provides no contradictory evidence.

Scientist on C2 · I would limit the prediction to the measured subset.
Figure 6 reports a mean prediction for the top ten compounds. Does the statement overgeneralize to the entire series?
Verifier calls in revision 2 · 1
```
