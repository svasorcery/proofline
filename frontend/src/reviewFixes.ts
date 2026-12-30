import type {
  AssemblyOutput,
  Evidence,
  IssueView,
  ProposalView,
  SnapshotSource,
  SpanView,
} from './api-types';
import { evidenceFocus, evidenceSource } from './reviewSource';

export type ReviewFix =
  | {
      kind: 'cancellation';
      timing: NonNullable<ProposalView['cancellation_review']>;
      eventIndex: number;
      factIndex: number;
      statusIndex: number;
    }
  | {
      kind: 'release';
      factIndex: number;
      eventIndex: number;
      review: NonNullable<ProposalView['release_review']>;
    }
  | {
      kind: 'room';
      factIndex: number;
      review: NonNullable<ProposalView['hotel_review']>;
      stepOnly: boolean;
    }
  | {
      kind: 'order';
      issue: IssueView;
      factIndex: number;
      value: 'before_supplier_cancel' | 'after_supplier_cancel';
    }
  | {
      kind: 'submission';
      issue: IssueView;
      submission: NonNullable<ProposalView['form_submission']>;
    }
  | { kind: 'acceptance'; eventIndex: number; issue: IssueView }
  | { kind: 'request'; issue: IssueView };

export interface InlineReview {
  fixes: ReviewFix[];
  source: SnapshotSource;
  quote: SpanView;
}

function currentCheck(p: ProposalView) {
  const check = p.latest_validation;
  return p.active &&
    !p.stale &&
    !p.decision &&
    p.validation_current &&
    check?.proposal_revision_id === p.id
    ? check
    : null;
}

export function releaseProof(proposal: ProposalView) {
  const review = proposal.release_review;
  if (!review || !currentCheck(proposal)) return null;
  const proof = evidenceFocus(proposal.snapshot, review.ledger, review.status);
  return proof?.source.kind === 'payment_ledger' ? proof : null;
}

export function releaseReview(proposal: ProposalView): InlineReview | null {
  const { body, release_review: review, blocking_issues: issues } = proposal;
  const proof = releaseProof(proposal);
  if (
    !proof ||
    !review ||
    !issues.length ||
    issues.some(
      (i) =>
        !['authorization_release_unverified', 'authorization_release_event_unverified'].includes(
          i.code,
        ),
    ) ||
    body.follow_up.action !== 'none' ||
    body.follow_up.requirements.length
  )
    return null;
  const factIndex = body.facts.findIndex(
    (f) => f.key === 'payment_outcome' && f.value === 'authorization_release',
  );
  if (factIndex < 0) return null;
  const eventIndex = body.timeline.findIndex((e) => e.event_type === 'authorization_released');
  if (
    body.timeline.some(
      (e, i) =>
        e.event_type === 'authorization_released' &&
        (eventIndex !== i || e.time.value !== review.scheduled_at),
    )
  )
    return null;
  if (review.bank && evidenceSource(proposal.snapshot, review.bank)?.kind !== 'document')
    return null;
  return { ...proof, fixes: [{ kind: 'release', factIndex, eventIndex, review }] };
}

function roomReview(proposal: ProposalView): InlineReview | null {
  const { hotel_review: review, body, blocking_issues: issues } = proposal;
  const check = currentCheck(proposal);
  const [issue] = issues;
  if (
    !review ||
    !check ||
    !issue ||
    body.facts.length !== 1 ||
    body.facts[0]?.key !== 'alternative_acceptance' ||
    !['hotel_room_conditions', 'hotel_guest_declined', 'hotel_missing_condition'].includes(
      issue.code,
    ) ||
    issues.slice(1).some((i) => i.code !== 'hotel_acceptance_unsupported') ||
    !['none', 'ask_user'].includes(body.follow_up.action) ||
    body.follow_up.requirements.some((r) => r !== 'quiet_room' && r !== 'courtyard_windows')
  )
    return null;
  const [group, index] = issue.path;
  const stepOnly = issue.code === 'hotel_missing_condition';
  if (stepOnly ? group !== 'follow_up' || issues.length !== 1 : group !== 'facts' || index !== 0)
    return null;
  const source = evidenceSource(proposal.snapshot, review.guest);
  if (
    source?.kind !== 'guest_message' ||
    review.hotel.some((item) => !evidenceSource(proposal.snapshot, item))
  )
    return null;
  const quote = check.resolved_spans.find(
    (s) =>
      s.source_id === source.source_id &&
      s.source_version_id === source.version_id &&
      s.source_sha256 === source.text_sha256 &&
      s.fragment === review.guest.fragments[0],
  );
  if (!quote) return null;
  return { source, quote, fixes: [{ kind: 'room', factIndex: 0, review, stepOnly }] };
}

// Only offer fixes with an unambiguous target in the checked revision.
export function hotelReview(proposal: ProposalView): InlineReview | null {
  if (proposal.hotel_review) return roomReview(proposal);
  const { body, blocking_issues: issues } = proposal;
  const check = currentCheck(proposal);
  const { follow_up: step } = body;
  const fact = body.facts.findIndex(
    (f) => f.key === 'alternative_acceptance' && f.value === 'conditional',
  );
  if (
    !check ||
    !issues.length ||
    fact < 0 ||
    body.readiness !== 'request_evidence' ||
    step.requirements.length !== 2 ||
    !step.requirements.includes('quiet_room') ||
    !step.requirements.includes('courtyard_windows')
  )
    return null;
  const spans = check.resolved_spans;
  const quote = spans.find(
    (s) =>
      s.path[0] === 'facts' &&
      s.path[1] === fact &&
      spans.some(
        (other) =>
          other.path[0] === 'timeline' &&
          typeof other.path[1] === 'number' &&
          body.timeline[other.path[1]]?.event_type === 'customer_replied' &&
          other.source_id === s.source_id &&
          other.fragment === s.fragment,
      ),
  );
  if (!quote) return null;
  const guest = proposal.snapshot.catalog.find(
    (s) =>
      s.case_id === proposal.snapshot.case_id &&
      s.included &&
      s.kind === 'provider_log' &&
      s.source_id === quote.source_id &&
      s.version_id === quote.source_version_id &&
      s.text_sha256 === quote.source_sha256 &&
      s.text?.includes(quote.fragment),
  );
  if (!guest) return null;

  const fixes: ReviewFix[] = [];
  for (const issue of issues) {
    const [group, index] = issue.path;
    if (issue.path.length !== 2) return null;
    if (
      issue.code === 'acceptance_fact_event_conflict' &&
      group === 'timeline' &&
      typeof index === 'number'
    ) {
      const event = body.timeline[index];
      const quotesGuest = (e: AssemblyOutput['timeline'][number]) =>
        e.evidence.some(
          (item) => item.source_id === guest.source_id && item.fragments.includes(quote.fragment),
        );
      if (
        event?.event_type !== 'alternative_accepted' ||
        !quotesGuest(event) ||
        !body.timeline.some(
          (e) =>
            e.event_type === 'customer_message_received' &&
            e.time.value === event.time.value &&
            quotesGuest(e),
        )
      )
        return null;
      fixes.push({ kind: 'acceptance', eventIndex: index, issue });
    } else if (
      issue.code === 'repeated_snapshot_lookup' &&
      group === 'follow_up' &&
      index === 'locator' &&
      step.action === 'query_provider' &&
      step.locator === guest.locator
    ) {
      fixes.push({ kind: 'request', issue });
    } else return null;
  }
  if (new Set(fixes.map((f) => f.kind)).size !== fixes.length) return null;
  return { fixes, source: guest, quote };
}

export function timeProof(p: ProposalView, item: Evidence, at: string) {
  const fragment = item.fragments.find((f) => f.includes(at));
  return fragment ? evidenceFocus(p.snapshot, item, fragment) : null;
}

export function cancellationReview(p: ProposalView): InlineReview | null {
  const { cancellation_review: timing, body, blocking_issues: issues } = p;
  const [issue] = issues;
  if (
    !timing ||
    !currentCheck(p) ||
    issues.length !== 1 ||
    issue?.code !== 'notification_time_used_as_cancellation' ||
    timing.value === 'unconfirmed'
  )
    return null;
  const [group, eventIndex] = issue.path;
  if (
    group !== 'timeline' ||
    typeof eventIndex !== 'number' ||
    timing.position < 0 ||
    timing.position >= body.timeline.length
  )
    return null;
  const event = body.timeline[eventIndex];
  if (
    event?.event_type !== 'supplier_cancelled' ||
    event.time.value !== timing.notified_at ||
    event.evidence.length !== 1 ||
    event.evidence[0]?.source_id !== timing.notice.source_id
  )
    return null;
  const factIndex = body.facts.findIndex((f) => f.key === 'withdrawal_timing');
  const statusIndex = body.facts.findIndex((f) => f.key === 'cancellation_status');
  const fact = body.facts[factIndex],
    status = body.facts[statusIndex];
  if (
    !fact ||
    fact.value === 'unconfirmed' ||
    status?.value !== 'confirmed' ||
    status.evidence.length !== 1 ||
    status.evidence[0]?.source_id !== timing.notice.source_id ||
    fact.evidence.length !== 2 ||
    !fact.evidence.some((e) => e.source_id === timing.notice.source_id) ||
    !fact.evidence.some((e) => e.source_id === timing.receipt.source_id)
  )
    return null;
  const proof = timeProof(p, timing.operation, timing.cancelled_at);
  if (
    !proof ||
    proof.source.kind !== 'provider_log' ||
    !timeProof(p, timing.notice, timing.notified_at) ||
    !timeProof(p, timing.receipt, timing.received_at)
  )
    return null;
  return {
    ...proof,
    fixes: [{ kind: 'cancellation', timing, eventIndex, factIndex, statusIndex }],
  };
}

export function formReview(proposal: ProposalView): InlineReview | null {
  const { form_submission: submission, blocking_issues: issues } = proposal;
  const [issue] = issues;
  if (
    !submission ||
    !currentCheck(proposal) ||
    issues.length !== 1 ||
    issue?.code !== 'support_form_send_missing'
  )
    return null;
  const { event, index } = submission;
  const [item] = event.evidence;
  const fragment = item?.fragments[0];
  if (
    !item ||
    !fragment?.includes(event.time.value) ||
    event.event_type !== 'customer_replied' ||
    event.time.role !== 'sent' ||
    event.evidence.length !== 1 ||
    item.fragments.length > 2 ||
    !Number.isInteger(index) ||
    index < 0 ||
    index > proposal.body.timeline.length
  )
    return null;
  const proof = evidenceFocus(proposal.snapshot, item, fragment);
  if (!proof) return null;
  return {
    fixes: [{ kind: 'submission', issue, submission }],
    source: proof.source,
    quote: { ...proof.quote, path: issue.path },
  };
}

export function orderReview(proposal: ProposalView): InlineReview | null {
  const { withdrawal_order: order, blocking_issues: issues, body } = proposal;
  const check = currentCheck(proposal);
  const [issue] = issues;
  if (
    !order ||
    order.value === 'unconfirmed' ||
    !check ||
    issues.length !== 1 ||
    issue?.code !== 'withdrawal_order_mismatch'
  )
    return null;
  const [group, index, field] = issue.path;
  if (group !== 'facts' || typeof index !== 'number' || field !== 'value') return null;
  const fact = body.facts[index];
  if (fact?.key !== 'withdrawal_timing' || fact.value === order.value) return null;
  const event = body.timeline.findIndex((e) => e.event_type === 'customer_withdrawal');
  const stamp = body.timeline[event]?.time.value;
  const quote =
    stamp &&
    check.resolved_spans.find(
      (s) => s.path[0] === 'timeline' && s.path[1] === event && s.fragment.includes(stamp),
    );
  if (!quote) return null;
  const source = proposal.snapshot.catalog.find(
    (s) =>
      s.case_id === proposal.snapshot.case_id &&
      s.included &&
      s.source_id === quote.source_id &&
      s.version_id === quote.source_version_id &&
      s.text_sha256 === quote.source_sha256 &&
      s.text?.includes(quote.fragment),
  );
  if (!source) return null;
  return { source, quote, fixes: [{ kind: 'order', issue, factIndex: index, value: order.value }] };
}

export function correctReview(body: AssemblyOutput, selected: ReviewFix[]): AssemblyOutput {
  const next = structuredClone(body);
  for (const fix of selected) {
    if (fix.kind === 'cancellation') {
      const { timing, eventIndex, factIndex, statusIndex } = fix;
      const [event] = next.timeline.splice(eventIndex, 1);
      event!.time.value = timing.cancelled_at;
      event!.evidence = [structuredClone(timing.operation)];
      next.timeline.splice(timing.position, 0, event!);
      next.facts[statusIndex]!.evidence = [structuredClone(timing.operation)];
      const fact = next.facts[factIndex]!;
      fact.value = timing.value;
      fact.evidence = structuredClone([timing.receipt, timing.operation]);
    } else if (fix.kind === 'release') {
      const { ledger, bank } = fix.review;
      const fact = next.facts[fix.factIndex]!;
      fact.value = 'unconfirmed';
      fact.evidence = structuredClone(bank ? [ledger, bank] : [ledger]);
      if (fix.eventIndex >= 0) next.timeline.splice(fix.eventIndex, 1);
      next.readiness = 'human_review';
    } else if (fix.kind === 'room') {
      const { review, stepOnly } = fix;
      if (!stepOnly) {
        const fact = next.facts[fix.factIndex]!;
        fact.value = review.value;
        fact.evidence = structuredClone([review.guest, ...review.hotel]);
        next.timeline = next.timeline.filter((e) => e.event_type !== 'alternative_accepted');
      }
      const ask = review.requirements.length > 0;
      next.readiness = ask ? 'request_evidence' : 'human_review';
      next.follow_up = {
        action: ask ? 'ask_user' : 'none',
        locator: null,
        requirements: [...review.requirements],
      };
    } else if (fix.kind === 'order') {
      next.facts[fix.factIndex]!.value = fix.value;
    } else if (fix.kind === 'acceptance') {
      next.timeline.splice(fix.eventIndex, 1);
    } else if (fix.kind === 'submission') {
      next.timeline.splice(fix.submission.index, 0, structuredClone(fix.submission.event));
    } else {
      next.follow_up.action = 'ask_user';
      next.follow_up.locator = null;
    }
  }
  return next;
}
