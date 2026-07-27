# Failure Taxonomy

`extraction_hallucination`
: Extraction introduces a name, date, amount, or key term unsupported by the
source document.

`misclassification`
: Classification selects a document type that differs from the reviewed
expected type.

`propagation_error`
: A later step receives correct structured input but transforms it into an
incorrect value, such as collapsing separate currency totals.

`prompt_failure`
: A step produces an empty, structurally invalid, or instruction-incompatible
result despite sufficient input. In this local build, the name describes the
observable failure shape; there is no real prompt or provider call.

`context_loss`
: A later output omits material information that was present in its input or an
earlier healthy span.

Diagnoses contain the earliest divergent step, category, deterministic
confidence with provenance, an explanation, and concrete expected/observed
evidence. Human confirmation or override is required before a diagnosis becomes
an evaluation case.
