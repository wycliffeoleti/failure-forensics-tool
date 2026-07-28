# Synthetic Dataset Governance

The initial fixture dataset contains four hand-authored documents created
solely for this local project. The portfolio demo separately generates 50
deterministic documents with
`provenance="deterministic_synthetic_generator"`, synthetic labels in every
title and body, and no human identities. Neither source includes customer,
employer, confidential, personal, scraped, or provider-generated content.

Each failure scenario has exactly one named fault injection in oracle metadata.
Core pipeline input contains only the synthetic document. Traces retain only
observable step input/output and never the fault name. The analyzer receives a
typed expected outcome with no fault label.

The original three hand-authored failure fixtures remain unchanged. The
portfolio demo adds 10 generated-corpus examples defined in
`fixtures/demo_scenarios.json`; each also activates exactly one step override.
Their names are allowed only in scenario/report metadata and tests, never in
trace data or analyzer input.

Evaluation cases are created only from explicit human-reviewed feedback. Each
case records reviewer, human-confirmed provenance, the original input, failing
step, observed faulty output, corrected output, and confirmed category. These
records are local runtime data under ignored `var/` and are not automatically
treated as public or autonomous ground truth.

Before using any non-synthetic document, the data policy, retention, redaction,
and authorization model must be redesigned and separately approved.
