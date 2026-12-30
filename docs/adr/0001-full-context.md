# ADR 001 · Send the selected evidence in one request

**Accepted** · Recorded 30 December 2026 · [Case review in Proofline](../../README.md#how-the-review-works)

## Why this matters

In [V03](../../fixtures/cases/travel-cases.json), the payment service requested a refund on 5 July. The bank credited the card on 6 July and issued the statement on 7 July. To find the right date, the agent must match the ledger reference to the credit in the statement.

## Decision

In Live mode, send the customer's question, requested facts and all selected texts in one model request. The [snapshot](../../src/proofline/domain/inputs.py) omits the text and version of excluded documents. The model can suggest a missing check for the agent to pursue.

The local demo defaults to Replay. It loads a recorded response for a matching input and makes no model call.

## Why keep the single request?

The [six-case pilot](../research/operator-study-v2.md) compared manual entry with two sets of recorded drafts. The selective approach used two steps to choose checks, followed by one call to assemble each draft.

| Approach | Form actions | Primary documents opened | Recorded model calls |
|---|---:|---:|---:|
| Manual entry | 160 | 15 | 0 |
| Full context | 33 | 15 | 6 |
| Model selects additional checks | 35 | 15 | 18 |

Selective reading helped in V03. The draft already linked the request to the credit, so the script made one edit instead of three.

Opening the plan took six clicks. Showing it by default would bring the selective total down to 29 in the same script. The pilot did not measure human review time. **The reason to keep full context is one call per case instead of three.**

## Trade-off

The full-context approach included six background documents that selective reading skipped. The [default limits](../../src/proofline/config.py) allow 20 sources and 80,000 selected characters in total. The [server rejects oversized inputs](../../src/proofline/application/state.py#L148-L169) before generation.

Revisit selective reading if representative cases regularly exceed those limits or agents can review them faster at comparable quality.
