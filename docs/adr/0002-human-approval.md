# ADR 002 · Reserve approval for the support agent

**Accepted** · Recorded 30 December 2026 · [Try the hotel case](../../README.md#review-the-hotel-case)

## Why this matters

In V04, a hotel received a message at 12:27. The guest would move only if the room was quiet and faced the courtyard. The recorded draft correctly marks consent as conditional, yet its timeline says the guest accepted. Each field fits the response schema. Taken together, they contradict each other.

## Decision

- **The model proposes** facts, events, supporting passages and a next step using the [structured response](../../contracts/assembly-output.schema.json).
- **The server checks** quotations and known contradictions. In V04 the [validator](../../src/proofline/validation/assembly.py) flags the acceptance event and a request to read the same log again.
- **The agent decides** whether the evidence is sufficient. They can reject the draft or save a correction and review it again.

The run succeeds when the response can be decoded into a draft. The draft can still be `blocked_for_approval`. A clean check leaves it `needs_operator_review`, even if the model says `ready_for_rules`. The [approval command](../../src/proofline/application/proposals.py#L371-L438) rechecks the active revision inside the transaction that records the decision.

In V04 the agent keeps the message receipt, removes the acceptance event and records a request for both conditions to be confirmed for one room. Approval leaves that question open. Proofline sends no message and requires a separate handoff before a relocation can proceed.

## Trade-off

Automatic approval after a schema check would have accepted the contradiction. A second model opinion would add a call without establishing what the hotel promised. An agent still has to spot omissions and judge ambiguous language.

We add a blocking rule when the documents support a reproducible distinction. The [hotel tests](../../tests/integration/test_hotel_review.py) keep a conditional answer valid while blocking a claim of unconditional consent. When the evidence is inconclusive, the agent can leave the question open.

[HTTP test of the blocked approval, correction and decision](../../tests/postgres/test_http_api.py#L516) · [How revisions retain evidence](0003-review-history.md)
