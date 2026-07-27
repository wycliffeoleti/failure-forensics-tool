# Synthetic Dataset Governance

The initial dataset contains four hand-authored documents created solely for
this local project. It includes no customer, employer, confidential, personal,
scraped, or provider-generated content.

Each failure scenario has exactly one named fault injection in oracle metadata.
Core pipeline input contains only the synthetic document. Traces retain only
observable step input/output and never the fault name. The analyzer receives a
typed expected outcome with no fault label.

Evaluation cases are created only from explicit human-reviewed feedback. Each
case records reviewer, human-confirmed provenance, the original input, failing
step, observed faulty output, corrected output, and confirmed category. These
records are local runtime data under ignored `var/` and are not automatically
treated as public or autonomous ground truth.

Before using any non-synthetic document, the data policy, retention, redaction,
and authorization model must be redesigned and separately approved.
