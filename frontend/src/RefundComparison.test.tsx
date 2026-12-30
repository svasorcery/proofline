import { render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import type { ProposalView, SnapshotSource, SpanView } from './api-types';
import { refundPair } from './refundEvidence';
import { RefundReader } from './RefundComparison';
import { ProposalRead } from './ProposalRead';

function proposal(trace = 'demo-42', arn = false, bankLines?: string[]) {
  const catalog: SnapshotSource[] = [];
  const spans: SpanView[] = [];
  function source(id: string, kind: SnapshotSource['kind'], lines: string[]) {
    const text = lines.join('\n');
    const version = 'version-' + id;
    const hash = 'hash-' + id;
    catalog.push({
      source_id: id,
      version_id: version,
      text_sha256: hash,
      text,
      kind,
      case_id: 'custom',
      locator: id,
      title: id,
      position: catalog.length,
      trust: 'synthetic',
      included: true,
    });
    let start = 0;
    for (const fragment of lines) {
      const size = Array.from(fragment).length;
      spans.push({
        source_id: id,
        source_version_id: version,
        source_sha256: hash,
        fragment,
        path: ['facts', 0, 'evidence', spans.length, 'fragments', 0],
        start_cp: start,
        end_cp: start + size,
      });
      start += size + 1;
    }
  }
  source('l', 'payment_ledger', [
    '🚆 Оплата',
    '2026-07-05T10:15:00+03:00 | return.submit | запрос передан банку; трасса demo-42',
  ]);
  source(
    'b',
    'document',
    bankLines ?? [
      arn ? 'Справка выдана: 2026-07-08T09:00:00+03:00' : 'Выписка',
      (arn ? 'ARN возврата: ' : 'Трасса: ') + trace,
      (arn ? 'Время зачисления на карту: ' : 'Дата проводки по карте получателя: ') +
        '2026-07-06T17:42:00+03:00',
    ],
  );
  const view: ProposalView = {
    id: 'revision',
    case_id: 'custom',
    analysis_run_id: 'run',
    parent_revision_id: null,
    origin: 'model',
    content_revision: 1,
    input_digest: 'digest',
    source_bindings: {},
    body_sha256: 'hash',
    reason: null,
    created_at: '2026-07-07T08:30:00Z',
    active: true,
    stale: false,
    validation_current: true,
    status: 'needs_operator_review',
    validations: [],
    blocking_issues: [],
    decision: null,
    decision_current: false,
    room_consent_valid: false,
    case_version: 1,
    snapshot: {
      case_id: 'custom',
      user_text: 'Проверьте возврат',
      requested_fact_keys: ['payment_outcome'],
      money: null,
      context: {},
      catalog,
    },
    body: {
      case_id: 'custom',
      facts: [{ key: 'payment_outcome', value: 'refund_settled', evidence: [] }],
      timeline: [],
      readiness: 'human_review',
      follow_up: { action: 'none', locator: null, requirements: [] },
    },
    latest_validation: {
      id: 'check',
      proposal_revision_id: 'revision',
      created_at: '2026-07-07T08:30:00Z',
      issues: [],
      profile_version: 'test',
      result: 'needs_operator_review',
      resolved_spans: spans,
    },
  };
  return { view, catalog, spans };
}

it('does not offer to copy a request for a statement that already proves the refund', () => {
  const { view } = proposal();
  view.body.facts[0]!.value = 'refund_pending';
  view.body.timeline = [
    {
      event_type: 'refund_initiated',
      time: { value: '2026-07-05T10:15:00+03:00', role: 'occurred' },
      evidence: [],
    },
  ];
  view.body.follow_up = {
    action: 'ask_user',
    locator: null,
    requirements: ['bank_settlement_document'],
  };
  const card = () => (
    <ProposalRead
      proposal={view}
      disabled={false}
      onEvidence={() => {}}
      onStep={async () => {}}
      onTransfer={async () => {}}
    />
  );
  const panel = render(card());
  expect(screen.getByText('Нужна выписка о зачислении')).toBeVisible();
  expect(screen.getByText('Скопировать требования')).toBeVisible();
  view.blocking_issues = [
    {
      code: 'refund_fact_event_conflict',
      path: ['facts', 0, 'value'],
      message: 'Выписка приложена.',
    },
  ];
  panel.rerender(card());
  expect(screen.queryByText('Нужна выписка о зачислении')).toBeNull();
  expect(screen.queryByText('Скопировать требования')).toBeNull();
  expect(screen.getByText(/Сверьте журнал и приложенную выписку/)).toBeVisible();
});

it('opens the dated credit for a receipt only when both bank fields are cited', () => {
  const link = 'Покупка SK-17. Код возврата demo-42.';
  const row = '2026-07-06T17:42:00Z | КРЕДИТ | возврат по чеку SK-17, +42 EUR.';
  const { view, spans } = proposal('demo-42', false, [link, row]);
  const pair = refundPair(view)!;
  expect(pair.statement.trace).toBe(pair.ledger.trace);
  expect(pair.statement.operation.fragment).toBe(row);
  spans.pop();
  expect(refundPair(view)).toBeNull();
});

it('opens an ARN certificate at the actual posting and flags an incorrect event date', () => {
  const { view, catalog } = proposal('demo-42', true);
  const pair = refundPair(view)!;
  expect(pair.statement.operation.fragment).toBe(
    'Время зачисления на карту: 2026-07-06T17:42:00+03:00',
  );
  const panel = render(<RefundReader pair={pair} onExpand={() => {}} />);
  expect(screen.getByText('Справка банка')).toBeVisible();
  expect(screen.getByText('Трассы совпадают')).toBeVisible();
  view.blocking_issues = [
    {
      code: 'refund_posting_time_mismatch',
      path: ['timeline', 2, 'time', 'value'],
      message: 'Сверьте время',
    },
  ];
  panel.rerender(<RefundReader pair={refundPair(view)!} onExpand={() => {}} />);
  expect(screen.getByText('Сверьте время')).toBeVisible();
  expect(screen.queryByText('Трассы совпадают')).toBeNull();
  catalog[1]!.text += '\nТрасса: foreign';
  expect(refundPair(view)).toBeNull();
});

it('uses only the explicitly cited pair and shows a mismatch without changing the fact', () => {
  const { view } = proposal('other-42');
  const pair = refundPair(view)!;
  render(<RefundReader pair={pair} focus={pair.ledger.operation} onExpand={() => {}} />);
  expect(screen.getByText('Трассы различаются')).toBeVisible();
  expect(screen.getByText('demo-42')).toBeVisible();
  expect(screen.getByText('other-42')).toBeVisible();
  expect(screen.getByText(/return\.submit/)).toHaveAttribute('data-focused', 'true');
  expect(view.body.facts[0]?.value).toBe('refund_settled');
});

it('shows the server booking conflict even when the trace numbers are identical', () => {
  const { view } = proposal();
  view.blocking_issues = [
    {
      code: 'refund_booking_mismatch',
      path: ['timeline', 2, 'evidence'],
      message: 'Запрошена К-411, выписка по К-414.',
    },
  ];
  const pair = refundPair(view)!;
  render(<RefundReader pair={pair} onExpand={() => {}} />);
  expect(screen.getByText('Связь зачисления с бронью не подтверждена')).toBeVisible();
  expect(screen.getByText('Запрошена К-411, выписка по К-414.')).toBeVisible();
  expect(screen.queryByText('Трассы совпадают')).toBeNull();
});

it('does not pair a missing, excluded or ambiguous statement or a stale binding', () => {
  const { view, catalog, spans } = proposal();
  expect(refundPair(view)?.ledger.trace).toBe('demo-42');
  const bank = catalog[1]!;
  bank.included = false;
  expect(refundPair(view)).toBeNull();
  bank.included = true;
  const version = bank.version_id;
  bank.version_id = 'other';
  expect(refundPair(view)).toBeNull();
  bank.version_id = version;
  const text = bank.text;
  bank.text += '\nТрасса: unrelated';
  expect(refundPair(view)).toBeNull();
  bank.text = text;
  spans.at(-1)!.source_sha256 = 'wrong';
  expect(refundPair(view)).toBeNull();
  catalog.pop();
  expect(refundPair(view)).toBeNull();
});

it('keeps the normal reader if only the catalogue has the trace or the refund is pending', () => {
  const { view, spans } = proposal();
  view.body.facts[0]!.value = 'refund_pending';
  expect(refundPair(view)).toBeNull();
  view.body.facts[0]!.value = 'refund_settled';
  spans.splice(
    spans.findIndex((s) => s.fragment.startsWith('Трасса:')),
    1,
  );
  expect(refundPair(view)).toBeNull();
});
