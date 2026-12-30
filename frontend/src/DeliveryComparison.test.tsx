import { render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import type { ProposalView, SnapshotSource } from './api-types';
import { deliveryPair, DeliveryComparison } from './DeliveryComparison';

function example(receiptId: string): ProposalView {
  const source = (id: string, text: string, position: number): SnapshotSource => ({
    source_id: id,
    case_id: 'custom',
    kind: 'document',
    title: id,
    trust: 'primary',
    locator: 'doc:' + id,
    version_id: 'v-' + id,
    text_sha256: 'hash-' + id,
    included: true,
    position,
    text,
  });
  const catalog = [
    source(
      'mail',
      'Message-ID: <A-5>\nDate: 2026-04-14T08:25:00+03:00\nОтказываюсь от поездки.',
      0,
    ),
    source(
      'proof',
      'Message-ID: ' + receiptId + '\nПолучено поставщиком: 2026-04-14T08:28:00+03:00',
      1,
    ),
  ];
  const spans = catalog.map((s, i) => {
    const fragment = s.text!.split('\n')[1]!;
    const start_cp = s.text!.indexOf(fragment);
    return {
      source_id: s.source_id,
      source_version_id: s.version_id!,
      source_sha256: s.text_sha256!,
      start_cp,
      end_cp: start_cp + fragment.length,
      fragment,
      path: ['facts', 0, 'evidence', i, 'fragments', 0],
    };
  });
  const at = '2026-04-15T00:00:00Z';
  const issues =
    receiptId === '<A-5>'
      ? []
      : [
          {
            code: 'withdrawal_message_mismatch',
            path: ['facts', 0, 'evidence'],
            message: 'Чужая квитанция',
          },
        ];
  return {
    id: 'p',
    case_id: 'custom',
    origin: 'model',
    parent_revision_id: null,
    analysis_run_id: 'run',
    reason: null,
    content_revision: 1,
    input_digest: 'digest',
    source_bindings: {},
    body_sha256: 'hash',
    created_at: at,
    active: true,
    stale: false,
    decision: null,
    decision_current: false,
    room_consent_valid: false,
    validation_current: true,
    case_version: 1,
    status: issues.length ? 'blocked_for_approval' : 'needs_operator_review',
    validations: [],
    blocking_issues: issues,
    latest_validation: {
      id: 'check',
      proposal_revision_id: 'p',
      profile_version: 'test',
      result: issues.length ? 'blocked_for_approval' : 'needs_operator_review',
      issues,
      resolved_spans: spans,
      created_at: at,
    },
    snapshot: {
      case_id: 'custom',
      user_text: 'Сверьте отказ',
      requested_fact_keys: ['withdrawal_timing'],
      money: null,
      context: {},
      catalog,
    },
    body: {
      case_id: 'custom',
      facts: [
        {
          key: 'withdrawal_timing',
          value: 'before_supplier_cancel',
          evidence: spans.map((s) => ({ source_id: s.source_id, fragments: [s.fragment] })),
        },
      ],
      timeline: [],
      readiness: 'human_review',
      follow_up: { action: 'none', locator: null, requirements: [] },
    },
  };
}

it('reads the IDs from the complete selected versions even if the quoted lines omit them', () => {
  const view = example('<A-50>');
  const pair = deliveryPair(view)!;
  expect(pair.letter.messageId).toBe('<A-5>');
  expect(pair.receipt.messageId).toBe('<A-50>');
  const { rerender } = render(<DeliveryComparison proposal={view} />);
  expect(screen.getByText('Message-ID различаются')).toBeInTheDocument();
  expect(screen.queryByText('Message-ID совпадают')).toBeNull();
  rerender(<DeliveryComparison proposal={example('<A-5>')} />);
  expect(screen.getByText('Message-ID совпадают')).toBeInTheDocument();
});
it('does not compare unrelated, excluded or stale sources', () => {
  const view = example('<A-5>');
  const receipt = view.snapshot.catalog[1]!;
  receipt.included = false;
  expect(deliveryPair(view)).toBeNull();
  receipt.included = true;
  receipt.version_id = 'later';
  expect(deliveryPair(view)).toBeNull();
  receipt.version_id = 'v-proof';
  view.latest_validation!.proposal_revision_id = 'previous';
  expect(deliveryPair(view)).toBeNull();
});
