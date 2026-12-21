# Human review guide for generated answers

Automated quote checks establish that a quoted string appears in the cited source and that the claim wording appears in that quote. They do not prove contextual entailment. Use this checklist when reviewing real provider output or building a larger answer-quality set.

For each answerable question:

1. **Source provenance:** Does every `[n]` resolve to the source shown at position `n` in the response, with the right filename and page?
2. **Quote accuracy:** Is the quotation copied exactly from that source passage, including units, negation, dates, and qualifiers?
3. **Claim support:** Does the quote support the full claim in context? Check whether the response dropped a condition, changed a comparison, widened a population, or inferred causality.
4. **Completeness:** Are all requested parts answered? If a multi-part question has only partial evidence, should the model abstain or clearly state which part is unavailable?
5. **Answerability:** Mark `answerable`, `incomplete`, `ambiguous`, `contradictory`, or `out_of_scope`. For ambiguous or contradictory cases, verify a refusal rather than a guessed resolution.

Keep the original question, evidence passages, expected source IDs, answerability label, generated answer, and reviewer rationale together. A reviewer should judge claim support independently of whether the retrieval system found a passage. Resolve disagreements before using labels as a benchmark. Do not treat exact lexical overlap as entailment.
