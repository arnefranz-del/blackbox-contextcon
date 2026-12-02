# BLACKBOX — Review a failed AI code change

**Track** · Show Your Work (Best Auditability)

**One sentence** · When an AI code change fails, BLACKBOX shows the team what the AI wrote and what actually ran. The team can decide whether to rewrite the code or test an answer it already has.

## Short project description

A shop needs to send a replacement for a broken mug. Two AI fixes fail the same five shipping tests. One changed the label printer. In the other case, the correct change was already in the saved answer, and the patch reader had discarded it. BLACKBOX connects the answer, the code that actually ran and the test results. We recovered that second change without asking the AI again. All seven checks passed on a separate checkout.

## How Meko is used

We also recorded four new warehouse handoffs between a developer agent and a reviewer. Meko supplied the shared rule and transferred the case artifact to the reviewer's session. Across those cases we recorded twelve model decisions, including the reviewer's chosen diagnostic and final recommendation. In one case the reviewer saw a failed check and still approved the change. The case file shows what it saw, the reason it gave and the observed booking type that contradicted its approval. A maintainer can inspect that disagreement and rerun the original checks offline.

## What a judge can verify

Open the case and jump directly to the piece of evidence you want to check.

- The reviewer approved a failed booking test. [A51 · decision and explanation](index.html#case-a51/decisions)
- The first fix changed the label printer. [R1 · actual code change](index.html#case-r1/diff)
- The second fix was already present in the answer. [P3M1 · saved reply](index.html#case-p3m1/answer)

The recorded outcomes cover a synthetic warehouse. The dates, model choices, deliberately varied conditions and limits of the comparison are documented in the audit report. The portable demo runs in a browser. Python and Git replay the underlying records.

[Case files](index.html) · [Evidence map](AUDIT.md) · [Setup](README.md)
