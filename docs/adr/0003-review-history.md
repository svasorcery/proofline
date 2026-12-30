# ADR 003 · Bind each decision to a revision and its evidence

**Accepted** · Recorded 30 December 2026 · [Review workflow](../api.md)

## Why this matters

An agent approves a review while a second analysis is running. A new document arrives later. Overwriting a single case summary could make the approval appear to cover a draft or document the agent never saw.

## Decision

Keep four [records in PostgreSQL](../../src/proofline/persistence/models.py). Each answers a different question.

| Record | What it preserves |
|---|---|
| `AnalysisRun` | Input snapshot, generation settings and raw response |
| `ProposalRevision` | Draft, source versions and, for a correction, its parent and reason |
| `ValidationCheck` | Rule version, findings and exact quote locations |
| `ReviewDecision` | Actor, decision and reason, bound to the revision, check and hashes of the draft and source bindings |

Proofline [resolves each quoted fragment](../../src/proofline/validation/evidence.py) against its selected document version. The text must occur exactly once. The check stores the source ID, version, SHA-256 and [Unicode code point offsets](../../frontend/src/evidence.ts). Separate passages keep separate offsets so the reader can see the words between them.

## What happens when the case changes?

1. The server [saves the input and case version](../../src/proofline/application/runs.py#L266-L294) before generation. It releases the database lock while the model works.
2. [On completion](../../src/proofline/application/runs.py#L412-L483), a successful draft becomes active only if the case version still matches. An approval advances that version. The late draft remains an inactive candidate with no decision of its own.
3. When the selected document changes, the previous decision becomes historical. [Freshness checks](../../src/proofline/application/state.py#L172-L179) prevent approving a draft based on outdated evidence. A correction creates a [child revision](../../src/proofline/application/proposals.py#L250-L284) with a fresh check.

## Trade-off

Storing snapshots costs space. It lets the agent reopen the exact evidence behind an earlier decision after the catalogue changes.

Each revision can have only one final decision. If the browser loses the response, a [retry with the same command and key](../../src/proofline/application/proposals.py#L379-L397) returns the saved decision. Reusing that key for a different decision in the same case produces a conflict.

[Late completion test](../../tests/postgres/test_concurrency.py#L221-L253) · [Changed source test](../../tests/postgres/test_workflow.py#L134) · [Approval boundary](0002-human-approval.md)
