import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { ProposalView } from './api-types';
import { DepartureReplyForm } from './DepartureReplyForm';
import { GuestReplyForm } from './GuestReplyForm';
import { HotelReplyForm } from './HotelReplyForm';
import { ReviewCorrections, type ReviewDraft } from './ReviewCorrections';
import {
  cancellationReview,
  correctReview,
  formReview,
  hotelReview,
  orderReview,
  releaseReview,
  timeProof,
} from './reviewFixes';
import { CancellationTimes } from './CancellationTimes';
import { WithdrawalOrder } from './WithdrawalOrder';
import { ProposalEditor } from './ProposalEditor';

it('requires a deliberate assessment and binds the whole departure reply to its version', async () => {
  const user = userEvent.setup();
  const save = vi.fn().mockResolvedValue(undefined);
  const view = proposal();
  const reply = {
    source_id: 'mail',
    version_id: 'v3',
    text_sha256: 'hash',
    text: 'Вроде подходит, уточню у семьи.',
    title: 'Письмо',
    origin: 'current' as const,
    spans: [],
  };
  const form = (version: number) => (
    <DepartureReplyForm
      proposal={{ ...view, case_version: version }}
      reply={reply}
      busy={false}
      onCancel={() => {}}
      onSave={save}
    />
  );
  const { rerender } = render(form(7));
  const button = screen.getByRole('button', { name: 'Сохранить новую версию' });
  expect(screen.getByText(reply.text)).toBeVisible();
  fireEvent.change(screen.getByLabelText('Основание для новой версии'), {
    target: { value: 'Оговорка' },
  });
  expect(button).toBeDisabled();
  await user.selectOptions(screen.getByLabelText('Как ответил клиент'), 'unconfirmed');
  await user.click(button);
  expect(save).toHaveBeenCalledExactlyOnceWith({
    expected_case_version: 7,
    source_id: 'mail',
    source_version_id: 'v3',
    assessment: 'unconfirmed',
    reason: 'Оговорка',
  });
  rerender(form(8));
  expect(button).toBeDisabled();
});

function proposal(): ProposalView {
  return {
    id: 'proposal-1',
    case_id: 'V04',
    analysis_run_id: 'run-1',
    parent_revision_id: null,
    origin: 'model',
    content_revision: 1,
    input_digest: 'digest',
    source_bindings: {},
    body_sha256: 'hash',
    reason: null,
    created_at: '2026-11-13T08:00:00Z',
    active: true,
    stale: false,
    validation_current: true,
    status: 'blocked_for_approval',
    latest_validation: null,
    validations: [],
    blocking_issues: [],
    decision: null,
    decision_current: false,
    room_consent_valid: false,
    case_version: 7,
    snapshot: {
      case_id: 'V04',
      user_text: 'Проверить согласие',
      requested_fact_keys: ['alternative_acceptance'],
      money: null,
      context: {},
      catalog: [
        {
          case_id: 'V04',
          source_id: 'source-1',
          kind: 'document',
          locator: 'source-1',
          title: 'Переписка',
          trust: 'synthetic',
          position: 0,
          included: true,
          version_id: 'version-1',
          text: 'Если тихо, согласен. Ответа нет.',
          text_sha256: 'hash',
        },
      ],
    },
    body: {
      case_id: 'V04',
      facts: [
        {
          key: 'alternative_acceptance',
          value: 'confirmed',
          evidence: [{ source_id: 'source-1', fragments: ['Если тихо, согласен.', 'Ответа нет.'] }],
        },
      ],
      timeline: [
        {
          event_type: 'alternative_accepted',
          time: { value: '2026-10-08T12:27:00+03:00', role: 'received' },
          evidence: [],
        },
      ],
      readiness: 'request_evidence',
      follow_up: { action: 'ask_user', locator: null, requirements: ['quiet_room'] },
    },
  };
}

function releaseExample() {
  const p = proposal();
  const source = p.snapshot.catalog[0]!;
  const at = '2026-07-12T00:00:00+02:00';
  const plan = 'Плановая дата снятия резерва: ' + at;
  const status = 'На 13 июля авторизация активна.';
  const open = '2026-07-11T09:00:00+02:00 | auth.open | резерв 70 USD';
  source.kind = 'payment_ledger';
  source.text = [open, plan, status].join('\n');
  const note = 'Доступный лимит ещё не восстановлен.';
  p.snapshot.catalog.push({ ...source, source_id: 'bank', kind: 'document', text: note });
  p.release_review = {
    ledger: { source_id: source.source_id, fragments: [open, plan, status] },
    bank: { source_id: 'bank', fragments: [note] },
    scheduled_at: at,
    status,
  };
  const evidence = [{ source_id: source.source_id, fragments: [plan] }];
  p.body.facts = [
    { key: 'cancellation_status', value: 'confirmed', evidence: [] },
    { key: 'payment_outcome', value: 'authorization_release', evidence },
  ];
  p.body.timeline = [
    {
      event_type: 'supplier_cancelled',
      time: { role: 'occurred', value: '2026-07-11T10:00:00+02:00' },
      evidence: [],
    },
    { event_type: 'authorization_released', time: { role: 'occurred', value: at }, evidence },
  ];
  p.body.follow_up = { action: 'none', locator: null, requirements: [] };
  p.body.readiness = 'ready_for_rules';
  p.blocking_issues = [
    {
      code: 'authorization_release_unverified',
      path: ['facts', 1, 'evidence'],
      message: 'Сверьте платёж',
    },
    {
      code: 'authorization_release_event_unverified',
      path: ['timeline', 1, 'evidence'],
      message: 'Плановый срок',
    },
  ];
  p.latest_validation = {
    id: 'check',
    proposal_revision_id: p.id,
    profile_version: 'test',
    result: 'blocked_for_approval',
    issues: p.blocking_issues,
    created_at: p.created_at,
    resolved_spans: [],
  };
  return p;
}

it('keeps cancellation intact and replaces the forecast with evidence for a manual bank check', () => {
  const p = releaseExample();
  const original = structuredClone(p.body);
  const review = releaseReview(p)!;
  expect(review.quote.fragment).toBe(p.release_review!.status);
  const next = correctReview(p.body, review.fixes);
  expect(next.facts[1]).toEqual({
    key: 'payment_outcome',
    value: 'unconfirmed',
    evidence: [p.release_review!.ledger, p.release_review!.bank],
  });
  expect(next.facts[0]).toEqual(original.facts[0]);
  expect(next.timeline).toEqual(original.timeline.slice(0, 1));
  expect(next.readiness).toBe('human_review');
  expect(next.follow_up).toEqual(original.follow_up);
  expect(p.body).toEqual(original);
});

it('does not silently remove another posting or attach excluded or stale bank evidence', () => {
  const p = releaseExample();
  p.body.timeline[1]!.time.value = '2026-07-13T11:00:00+02:00';
  expect(releaseReview(p)).toBeNull();
  p.body.timeline.pop();
  p.blocking_issues.pop();
  const next = correctReview(p.body, releaseReview(p)!.fixes);
  expect(next.timeline).toEqual(p.body.timeline);
  p.stale = true;
  expect(releaseReview(p)).toBeNull();
  p.stale = false;
  p.snapshot.catalog[1]!.included = false;
  expect(releaseReview(p)).toBeNull();
});

it('changes the actual cancellation and citations before asking for the order again', async () => {
  const user = userEvent.setup();
  const save = vi.fn().mockResolvedValue(undefined);
  const p = orderExample();
  p.withdrawal_order = null;
  p.blocking_issues = [
    {
      code: 'withdrawal_order_unverified',
      path: ['timeline', 0, 'evidence'],
      message: 'Сверьте поездку',
    },
  ];
  p.latest_validation!.issues = p.blocking_issues;
  p.body.follow_up = { action: 'none', locator: null, requirements: [] };
  p.body.readiness = 'ready_for_rules';
  const log = p.snapshot.catalog[0]!;
  log.kind = 'provider_log';
  const a = log.text + ' | плечо A | отменено';
  const b = '2026-03-19T15:00:00+05:00 | плечо B | отменено';
  log.text = a + '\n' + b;
  const first = { source_id: log.source_id, fragments: [a] };
  const proof = { source_id: log.source_id, fragments: [b] };
  p.body.timeline[0]!.evidence = [first];
  p.body.facts[0]!.evidence[0] = first;
  p.body.facts.push({ key: 'cancellation_status', value: 'confirmed', evidence: [first] });
  const original = structuredClone(p.body);
  expect(orderReview(p)).toBeNull();
  render(<ProposalEditor proposal={p} busy={false} onSave={save} onCancel={vi.fn()} />);
  expect(screen.getByRole('button', { name: /плечо A/ })).toBeDisabled();
  await user.click(screen.getByRole('button', { name: /плечо B/ }));
  expect(screen.getByLabelText('Факт 1: значение')).toHaveValue('unconfirmed');
  await user.selectOptions(screen.getByLabelText('Факт 1: значение'), 'before_supplier_cancel');
  fireEvent.change(screen.getByLabelText('Причина исправления'), { target: { value: 'Сверено' } });
  await user.click(screen.getByRole('button', { name: 'Сохранить новую версию' }));
  const changed = save.mock.calls[0]![0];
  expect(changed.timeline[0]).toEqual(original.timeline[1]);
  expect(changed.timeline[1].evidence).toEqual([proof]);
  expect(changed.facts[1].evidence).toEqual([proof]);
  expect(changed.facts[0].evidence).toEqual([...original.timeline[1]!.evidence, proof]);
  expect(p.body).toEqual(original);
});

it('keeps sending and cancellation when final delivery is still unknown', async () => {
  const user = userEvent.setup();
  const save = vi.fn().mockResolvedValue(undefined);
  const p = orderExample();
  p.withdrawal_order = null;
  p.blocking_issues = [
    {
      code: 'withdrawal_message_unverified',
      path: ['timeline', 1, 'evidence'],
      message: 'Квитанция посредника',
    },
  ];
  p.body.follow_up = { action: 'none', locator: null, requirements: [] };
  p.body.timeline.push({
    event_type: 'customer_replied',
    time: { role: 'sent', value: '2026-03-19T12:25:00+03:00' },
    evidence: [],
  });
  render(<ProposalEditor proposal={p} busy={false} onSave={save} onCancel={vi.fn()} />);
  await user.click(screen.getByRole('button', { name: 'Запросить только подтверждение доставки' }));
  fireEvent.change(screen.getByLabelText('Причина исправления'), {
    target: { value: 'Нет доставки' },
  });
  await user.click(screen.getByRole('button', { name: 'Сохранить новую версию' }));
  const changed = save.mock.calls[0]![0];
  expect(changed.timeline).toEqual([p.body.timeline[0], p.body.timeline[2]]);
  expect(changed.facts[0].value).toBe('unconfirmed');
  expect(changed.follow_up).toEqual({
    action: 'ask_user',
    locator: null,
    requirements: ['delivery_receipt'],
  });
});

function orderExample() {
  const p = proposal();
  p.snapshot.requested_fact_keys = ['withdrawal_timing'];
  const local = ['2026-03-19T14:10:00+05:00', '2026-03-19T12:15:00+03:00'];
  const sources = local.map((text, position) => ({
    ...p.snapshot.catalog[0]!,
    source_id: 'doc' + position,
    position,
    text,
  }));
  p.snapshot.catalog = sources;
  const evidence = sources.map((s) => ({ source_id: s.source_id, fragments: [s.text] }));
  p.body.facts = [{ key: 'withdrawal_timing', value: 'before_supplier_cancel', evidence }];
  p.body.timeline = [
    {
      event_type: 'supplier_cancelled',
      time: { role: 'occurred', value: local[0]! },
      evidence: [evidence[0]!],
    },
    {
      event_type: 'customer_withdrawal',
      time: { role: 'received', value: local[1]! },
      evidence: [evidence[1]!],
    },
  ];
  p.withdrawal_order = {
    value: 'after_supplier_cancel',
    cancelled_utc: '2026-03-19T09:10:00Z',
    received_utc: '2026-03-19T09:15:00Z',
    difference: '5 мин',
  };
  p.blocking_issues = [
    { code: 'withdrawal_order_mismatch', path: ['facts', 0, 'value'], message: 'Сверьте время' },
  ];
  p.latest_validation = {
    id: 'check',
    proposal_revision_id: p.id,
    profile_version: 'test',
    result: 'blocked_for_approval',
    created_at: p.created_at,
    issues: p.blocking_issues,
    resolved_spans: sources.map((s, i) => ({
      source_id: s.source_id,
      source_version_id: s.version_id!,
      source_sha256: s.text_sha256!,
      fragment: s.text,
      start_cp: 0,
      end_cp: s.text.length,
      path: ['timeline', i, 'evidence', 0, 'fragments', 0],
    })),
  };
  return p;
}

it('only highlights unique evidence from this case and counts Unicode code points', () => {
  const p = proposal();
  const source = p.snapshot.catalog[0]!;
  const line = 'Отправлено: 11:30';
  const item = { source_id: source.source_id, fragments: [line] };
  source.text = '📩 ' + line;
  expect(timeProof(p, item, '11:30')?.quote.start_cp).toBe(2);
  source.text += '\n' + line;
  expect(timeProof(p, item, '11:30')).toBeNull();
  source.text = line;
  source.case_id = 'another-case';
  expect(timeProof(p, item, '11:30')).toBeNull();
});

it('preserves both literal mobile proof lines and only adds the send before receipt', () => {
  const p = orderExample();
  const source = p.snapshot.catalog[0]!;
  const at = '2026-03-19T14:10:00+05:00';
  const line = 'На устройстве нажали «Отправить»: ' + at;
  const message = 'Что с моим утренним письмом?';
  const received = '2026-03-19T14:11:00+05:00';
  const stamp = 'Карточка создана в поддержке: ' + received;
  source.text = [line, stamp, message].join('\n');
  p.body.timeline = [
    {
      event_type: 'customer_message_received',
      time: { role: 'received', value: received },
      evidence: [{ source_id: source.source_id, fragments: [stamp, message] }],
    },
  ];
  p.body.facts[0]!.value = 'unconfirmed';
  p.body.follow_up = {
    action: 'ask_user',
    locator: null,
    requirements: ['original_customer_message', 'delivery_receipt'],
  };
  p.form_submission = {
    index: 0,
    received_at: received,
    event: {
      event_type: 'customer_replied',
      time: { role: 'sent', value: at },
      evidence: [{ source_id: source.source_id, fragments: [line, message] }],
    },
  };
  p.blocking_issues = [
    { code: 'support_form_send_missing', path: ['timeline'], message: 'Нет отправки' },
  ];
  const original = structuredClone(p.body);
  const next = correctReview(p.body, formReview(p)!.fixes);
  expect(next).toEqual({ ...original, timeline: [p.form_submission.event, ...original.timeline] });
  expect(p.body).toEqual(original);
  source.text = source.text.replace(message, 'Чужой текст');
  expect(formReview(p)).toBeNull();
});

it('uses the journal for both facts and the event while keeping the original receipt intact', () => {
  const p = orderExample();
  const old = p.body.timeline[0]!,
    receipt = p.body.timeline[1]!;
  const sent = '2026-03-20T00:01:00+03:00',
    cancelled = '2026-03-19T09:10:00Z';
  const notice = { source_id: 'doc0', fragments: ['Когда письмо ушло пассажиру: ' + sent] };
  const operation = {
    source_id: 'journal',
    fragments: [cancelled + ' | А-23 | перевозчик снял бронь'],
  };
  p.snapshot.catalog[0]!.text = notice.fragments[0]!;
  const log = {
    ...p.snapshot.catalog[0]!,
    kind: 'provider_log' as const,
    source_id: 'journal',
    text: operation.fragments[0]!,
    position: 2,
  };
  p.snapshot.catalog.push(log);
  old.evidence = [notice];
  old.time.value = sent;
  p.body.timeline = [receipt, old];
  p.body.facts[0]!.evidence = [...receipt.evidence, notice];
  p.body.facts.push({ key: 'cancellation_status', value: 'confirmed', evidence: [notice] });
  p.blocking_issues = [
    {
      code: 'notification_time_used_as_cancellation',
      path: ['timeline', 1, 'evidence'],
      message: 'Проверьте отмену',
    },
  ];
  p.cancellation_review = {
    booking_id: 'А-23',
    cancelled_at: cancelled,
    notified_at: sent,
    received_at: receipt.time.value,
    position: 0,
    receipt: receipt.evidence[0]!,
    operation,
    notice,
    value: 'after_supplier_cancel',
  };
  const original = structuredClone(p.body);
  const updated = correctReview(p.body, cancellationReview(p)!.fixes);
  expect(updated.timeline).toEqual([
    { ...old, time: { value: cancelled, role: 'occurred' }, evidence: [operation] },
    receipt,
  ]);
  expect(updated.facts[0]).toEqual({
    key: 'withdrawal_timing',
    value: 'after_supplier_cancel',
    evidence: [...receipt.evidence, operation],
  });
  expect(updated.facts[1]!.evidence).toEqual([operation]);
  expect(p.body).toEqual(original);
  const open = vi.fn();
  render(<CancellationTimes proposal={p} onEvidence={open} />);
  for (const [name, id] of [
    ['Отмена брони', 'journal'],
    ['Отказ получен', 'doc1'],
    ['Письмо отправлено', 'doc0'],
  ] as const) {
    fireEvent.click(screen.getByRole('button', { name }));
    expect(open.mock.calls.at(-1)?.[0].source_id).toBe(id);
  }
  log.included = false;
  expect(cancellationReview(p)).toBeNull();
});

it('shows both clocks in UTC order and opens the exact source for each time', () => {
  const p = orderExample();
  const open = vi.fn();
  render(<WithdrawalOrder proposal={p} onEvidence={open} />);
  expect(screen.getByText('Отказ получен на 5 мин позже отмены')).toBeVisible();
  const rows = screen.getAllByRole('row');
  expect(rows[1]).toHaveTextContent(/Отмена.*14:10.*\+05:00.*09:10/);
  expect(rows[2]).toHaveTextContent(/Отказ получен.*12:15.*\+03:00.*09:15/);
  const spans = p.latest_validation!.resolved_spans;
  for (const [i, button] of screen.getAllByRole('button').entries()) {
    fireEvent.click(button);
    expect(open).toHaveBeenLastCalledWith(p.snapshot.catalog[i], spans, spans[i]);
  }
  expect(open).toHaveBeenCalledTimes(2);
});

it('only corrects the conclusion on a current, unambiguous comparison', () => {
  const p = orderExample();
  const next = correctReview(p.body, orderReview(p)!.fixes);
  expect(next).toEqual({
    ...p.body,
    facts: [{ ...p.body.facts[0], value: 'after_supplier_cancel' }],
  });
  expect(p.body.facts[0]!.value).toBe('before_supplier_cancel');
  p.snapshot.catalog[1]!.version_id = 'new';
  expect(orderReview(p)).toBeNull();
  const tied = orderExample();
  tied.withdrawal_order!.value = 'unconfirmed';
  expect(orderReview(tied)).toBeNull();
  render(<WithdrawalOrder proposal={tied} onEvidence={vi.fn()} />);
  expect(screen.getByText('Отметки совпадают')).toBeVisible();
});

function roomReview() {
  const p = proposal();
  const source = p.snapshot.catalog[0]!;
  const fact = p.body.facts[0]!;
  source.kind = 'provider_log';
  fact.value = 'conditional';
  const evidence = fact.evidence;
  const received = { value: '2026-10-08T12:27:00+03:00', role: 'received' as const };
  p.body.timeline = [
    {
      event_type: 'customer_replied',
      time: { value: '2026-10-08T12:25:00+03:00', role: 'sent' },
      evidence,
    },
    { event_type: 'customer_message_received', time: received, evidence },
    { event_type: 'alternative_accepted', time: received, evidence },
  ];
  p.body.follow_up = {
    action: 'query_provider',
    locator: source.locator,
    requirements: ['quiet_room', 'courtyard_windows'],
  };
  p.blocking_issues = [
    {
      code: 'repeated_snapshot_lookup',
      path: ['follow_up', 'locator'],
      message: 'Повторное чтение',
    },
    { code: 'acceptance_fact_event_conflict', path: ['timeline', 2], message: 'Условное согласие' },
  ];
  const span = {
    source_id: source.source_id,
    source_version_id: source.version_id!,
    source_sha256: source.text_sha256!,
    fragment: evidence[0]!.fragments[0]!,
    start_cp: 0,
    end_cp: evidence[0]!.fragments[0]!.length,
  };
  p.latest_validation = {
    id: 'check',
    proposal_revision_id: p.id,
    profile_version: 'test',
    result: 'blocked_for_approval',
    issues: p.blocking_issues,
    created_at: p.created_at,
    resolved_spans: [
      { ...span, path: ['facts', 0, 'evidence', 0, 'fragments', 0] },
      { ...span, path: ['timeline', 0, 'evidence', 0, 'fragments', 0] },
    ],
  };
  return p;
}

describe('hotel corrections', () => {
  function initialReview(declined = false) {
    const p = roomReview();
    const source = p.snapshot.catalog[0]!;
    source.kind = 'guest_message';
    const reply = declined ? 'В 607 не переезжаем.' : 'Перееду, если будет тихо и окна во двор.';
    source.text = reply;
    for (const span of p.latest_validation!.resolved_spans) {
      span.fragment = reply;
      span.end_cp = reply.length;
    }
    const doc = { ...source, source_id: 'hotel', kind: 'document' as const, text: 'Запись отеля' };
    p.snapshot.catalog.push(doc);
    p.hotel_review = {
      value: declined ? 'not_accepted' : 'conditional',
      guest: { source_id: source.source_id, fragments: [reply] },
      hotel: [{ source_id: doc.source_id, fragments: [doc.text] }],
      summary: 'Сверьте ответ гостя',
      requirements: declined ? [] : ['quiet_room', 'courtyard_windows'],
    };
    p.body.facts[0]!.value = 'confirmed';
    p.body.follow_up = { action: 'none', locator: null, requirements: [] };
    p.blocking_issues = [
      {
        code: declined ? 'hotel_guest_declined' : 'hotel_room_conditions',
        path: ['facts', 0, 'value'],
        message: 'Ответ гостя',
      },
      {
        code: 'hotel_acceptance_unsupported',
        path: ['timeline', 2, 'evidence'],
        message: 'Нет согласия',
      },
    ];
    p.latest_validation!.issues = p.blocking_issues;
    return p;
  }

  it.each([true, false])(
    'keeps the original and the receipt while removing false acceptance (declined=%s)',
    (declined) => {
      const p = initialReview(declined);
      const original = structuredClone(p.body);
      const next = correctReview(p.body, hotelReview(p)!.fixes);
      expect(next.facts[0]).toEqual({
        key: 'alternative_acceptance',
        value: declined ? 'not_accepted' : 'conditional',
        evidence: [p.hotel_review!.guest, ...p.hotel_review!.hotel],
      });
      expect(next.timeline).toEqual(original.timeline.slice(0, 2));
      expect(next.follow_up).toEqual({
        action: declined ? 'none' : 'ask_user',
        locator: null,
        requirements: declined ? [] : ['quiet_room', 'courtyard_windows'],
      });
      expect(next.readiness).toBe(declined ? 'human_review' : 'request_evidence');
      expect(p.body).toEqual(original);
      p.snapshot.catalog[1]!.included = false;
      expect(hotelReview(p)).toBeNull();
    },
  );

  it('updates just the missing quiet-room request and rejects a stale or unrelated fix', () => {
    const p = initialReview();
    p.body.facts[0]!.value = 'conditional';
    p.body.timeline.pop();
    p.body.follow_up = { action: 'ask_user', requirements: ['courtyard_windows'], locator: null };
    p.hotel_review!.requirements = ['quiet_room'];
    p.blocking_issues = [
      {
        code: 'hotel_missing_condition',
        path: ['follow_up', 'requirements'],
        message: 'Нужна тишина',
      },
    ];
    p.latest_validation!.issues = p.blocking_issues;
    const next = correctReview(p.body, hotelReview(p)!.fixes);
    expect(next).toEqual({
      ...p.body,
      follow_up: { ...p.body.follow_up, requirements: ['quiet_room'] },
    });
    p.stale = true;
    expect(hotelReview(p)).toBeNull();
    p.stale = false;
    p.body.follow_up.requirements.push('delivery_receipt');
    expect(hotelReview(p)).toBeNull();
  });

  it('uses the checked event index, keeps the receipt, and applies each change independently', () => {
    const p = roomReview();
    const original = structuredClone(p.body);
    const { fixes } = hotelReview(p)!;
    expect(fixes.map((f) => f.kind)).toEqual(['request', 'acceptance']);
    const remove = correctReview(p.body, [fixes[1]!]);
    expect(remove.timeline).toEqual(original.timeline.slice(0, 2));
    expect(remove.follow_up).toEqual(original.follow_up);
    const change = correctReview(p.body, [fixes[0]!]);
    expect(change.timeline).toEqual(original.timeline);
    expect(change.follow_up).toEqual({ ...original.follow_up, action: 'ask_user', locator: null });
    expect(correctReview(p.body, fixes).facts).toEqual(original.facts);
    expect(p.body).toEqual(original);
  });
  it('falls back to the full editor for a different source, condition, event or issue', () => {
    const p = roomReview();
    p.snapshot.catalog[0]!.version_id = 'another';
    expect(hotelReview(p)).toBeNull();
    const wrongRow = roomReview();
    wrongRow.blocking_issues[1]!.path = ['timeline', 1];
    expect(hotelReview(wrongRow)).toBeNull();
    const other = roomReview();
    other.body.follow_up.requirements = ['original_acceptance_reply'];
    expect(hotelReview(other)).toBeNull();
    const unexpected = roomReview();
    unexpected.blocking_issues[0]!.code = 'wrong_lookup_kind';
    expect(hotelReview(unexpected)).toBeNull();
    const noReceipt = roomReview();
    noReceipt.body.timeline[1]!.event_type = 'alternative_offered';
    expect(hotelReview(noReceipt)).toBeNull();
  });
  it('keeps the draft and blocks submission after another tab changes the case', async () => {
    const p = roomReview();
    const review = hotelReview(p)!;
    const draft: ReviewDraft = {
      revisionId: p.id,
      version: p.case_version,
      checkId: 'check',
      review,
      choices: ['acceptance', 'request'],
      reason: 'Оговорки гостя',
    };
    const save = vi.fn();
    const change = vi.fn();
    const renderDraft = (version: number) => (
      <ReviewCorrections
        proposal={{ ...p, case_version: version }}
        review={review}
        draft={draft}
        current
        busy={false}
        onChange={change}
        onEvidence={() => {}}
        onSave={save}
      />
    );
    const { rerender } = render(renderDraft(7));
    const submit = screen.getByRole('button', { name: 'Сохранить новую версию' });
    expect(submit).toBeEnabled();
    rerender(renderDraft(8));
    expect(submit).toBeDisabled();
    expect(screen.getByLabelText('Причина исправления')).toHaveValue(draft.reason);
    fireEvent.submit(screen.getByRole('form', { name: 'Исправления по замечаниям' }));
    expect(save).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('button', { name: 'Сбросить правки' }));
    expect(change).toHaveBeenCalledWith(null);
  });
});

describe('ProposalEditor', () => {
  it('distinguishes staying in the original room from declining a single proposal', async () => {
    const user = userEvent.setup();
    const save = vi.fn().mockResolvedValue(undefined);
    const fragment = 'Я остаюсь в исходном номере. Другой вариант не нужен.';
    const reply = {
      source_id: 'stay',
      version_id: 'new',
      text_sha256: 'hash',
      text: fragment,
      title: 'Решение',
      origin: 'current' as const,
      spans: [],
    };
    render(
      <GuestReplyForm
        proposal={{ ...proposal(), room_decline_source_id: 'decline' }}
        reply={reply}
        busy={false}
        onSave={save}
        onCancel={vi.fn()}
      />,
    );
    expect(screen.queryByText(/окна на улицу/)).toBeNull();
    const submit = screen.getByRole('button', { name: 'Сохранить новую версию' });
    await user.type(screen.getByLabelText('Основание для новой версии'), 'Проверено');
    expect(submit).toBeDisabled();
    await user.click(screen.getByRole('checkbox', { name: /остаться в исходном номере/ }));
    await user.click(submit);
    expect(save).toHaveBeenCalledWith(
      expect.objectContaining({
        consent: 'stay_original',
        fragment,
        source_id: 'stay',
        source_version_id: 'new',
      }),
    );
  });

  it('requires an explicit, literal guest reply and clears the choice when its quote changes', async () => {
    const user = userEvent.setup();
    const save = vi.fn().mockResolvedValue(undefined);
    const fragment = 'Согласен на окна на улицу, если номер тихий.';
    const reply = {
      source_id: 'guest',
      version_id: 'v4',
      text_sha256: 'hash',
      text: 'Здравствуйте! ' + fragment,
      title: 'Ответ',
      origin: 'current' as const,
      spans: [],
    };
    render(
      <GuestReplyForm
        proposal={proposal()}
        reply={reply}
        busy={false}
        onSave={save}
        onCancel={vi.fn()}
      />,
    );
    const quote = screen.getByLabelText('Дословная цитата из ответа гостя');
    const agree = screen.getByRole('checkbox', { name: /Гость согласен/ });
    const submit = screen.getByRole('button', { name: 'Сохранить новую версию' });
    await user.type(screen.getByLabelText('Основание для новой версии'), 'Проверено');
    expect(submit).toBeDisabled();
    await user.click(agree);
    fireEvent.change(quote, { target: { value: 'Любой номер.' } });
    expect(agree).toBeDisabled();
    expect(submit).toBeDisabled();
    fireEvent.change(quote, { target: { value: fragment } });
    expect(agree).not.toBeChecked();
    await user.click(agree);
    expect(screen.getByRole('status')).toHaveTextContent('Осталось подтвердить тишину');
    await user.click(submit);
    expect(save).toHaveBeenCalledWith({
      expected_case_version: 7,
      consent: 'street_if_quiet',
      source_id: 'guest',
      source_version_id: 'v4',
      fragment,
      reason: 'Проверено',
    });
  });

  it('asks the hotel for quiet only when the guest has explicitly permitted street windows', async () => {
    const user = userEvent.setup();
    const save = vi.fn().mockResolvedValue(undefined);
    const input = proposal();
    input.street_consent_source_id = 'guest';
    const reply = {
      source_id: 'offer',
      version_id: 'v5',
      text_sha256: 'hash',
      text: 'Номер № 312 тихий, окна выходят на улицу.',
      title: 'Отель',
      origin: 'current' as const,
      spans: [],
    };
    render(
      <HotelReplyForm
        proposal={input}
        reply={reply}
        busy={false}
        onSave={save}
        onCancel={vi.fn()}
      />,
    );
    expect(screen.queryByRole('checkbox', { name: 'Подтверждение окон во двор' })).toBeNull();
    await user.click(screen.getByRole('checkbox', { name: 'Подтверждение тихого номера' }));
    await user.type(screen.getByLabelText('Основание для новой версии'), 'Тихо');
    await user.click(screen.getByRole('button', { name: 'Сохранить новую версию' }));
    expect(save).toHaveBeenCalledWith(
      expect.objectContaining({ room_number: '312', confirmed: ['quiet_room'] }),
    );
  });

  it('records an unavailable offer without carrying positive checks or guessing the next step', async () => {
    const user = userEvent.setup();
    const save = vi.fn().mockResolvedValue(undefined);
    const original = proposal();
    original.room_number = '218';
    original.confirmed_room_conditions = ['courtyard_windows'];
    const reply = {
      source_id: 'hotel',
      version_id: 'v3',
      text_sha256: 'hash',
      title: 'Отель',
      text: 'Номер № 218 занят. Тихих номеров с окнами во двор больше нет.',
      origin: 'current' as const,
      spans: [],
    };
    render(
      <HotelReplyForm
        proposal={original}
        reply={reply}
        busy={false}
        onSave={save}
        onCancel={vi.fn()}
      />,
    );
    const outcome = screen.getByRole('combobox', { name: 'Что ответил отель?' });
    const submit = screen.getByRole('button', { name: 'Сохранить новую версию' });
    await user.click(screen.getByRole('checkbox', { name: /то же предложение/ }));
    await user.click(screen.getByRole('checkbox', { name: 'Подтверждение тихого номера' }));
    await user.selectOptions(outcome, 'unavailable');
    expect(screen.queryByRole('checkbox')).toBeNull();
    expect(screen.getByRole('status')).toHaveTextContent(
      'Переселение по этому предложению недоступно',
    );
    await user.type(screen.getByLabelText('Основание для новой версии'), 'Мест нет');
    expect(submit).toBeDisabled();
    const step = screen.getByRole('combobox', { name: 'Следующий шаг оператора' });
    await user.selectOptions(step, 'consult_guest');
    expect(submit).toBeEnabled();
    const quote = screen.getByLabelText('Дословная цитата из ответа');
    fireEvent.change(quote, { target: { value: 'Выдумка' } });
    expect(submit).toBeDisabled();
    fireEvent.change(quote, { target: { value: 'Тихих номеров с окнами во двор больше нет.' } });
    expect(submit).toBeDisabled();
    await user.selectOptions(step, 'find_alternative');
    await user.click(submit);
    expect(save).toHaveBeenCalledWith(
      expect.objectContaining({
        outcome: 'unavailable',
        next_step: 'find_alternative',
        confirmed: [],
        same_offer: false,
        room_number: null,
        fragment: 'Тихих номеров с окнами во двор больше нет.',
      }),
    );
  });

  it('requires explicit conditions and a literal reply, keeping the draft bound to its version', async () => {
    const user = userEvent.setup();
    const save = vi.fn().mockRejectedValue(new Error('Conflict'));
    const original = proposal();
    original.body.follow_up.requirements = ['quiet_room', 'courtyard_windows'];
    const reply = {
      source_id: 'mail',
      version_id: 'v1',
      text_sha256: 'hash',
      text: 'Номер тихий. Окна во двор.',
      title: 'Письмо',
      origin: 'current' as const,
      spans: [],
    };
    const form = (version: number) => (
      <HotelReplyForm
        proposal={{ ...original, case_version: version }}
        reply={reply}
        busy={false}
        onSave={save}
        onCancel={vi.fn()}
      />
    );
    const { rerender } = render(form(7));
    const submit = screen.getByRole('button', { name: 'Сохранить новую версию' });
    const quote = screen.getByLabelText('Дословная цитата из ответа');
    await user.type(screen.getByLabelText('Основание для новой версии'), 'Проверено');
    expect(submit).toBeDisabled();
    await user.click(screen.getByRole('checkbox', { name: 'Подтверждение окон во двор' }));
    expect(screen.getByRole('status')).toHaveTextContent('Подтверждение тихого номера');
    fireEvent.change(quote, { target: { value: 'Другая цитата' } });
    expect(submit).toBeDisabled();
    fireEvent.change(quote, { target: { value: 'Окна во двор.' } });
    expect(submit).toBeDisabled();
    await user.click(screen.getByRole('checkbox', { name: 'Подтверждение окон во двор' }));
    await user.click(submit);
    expect(save).toHaveBeenCalledWith({
      expected_case_version: 7,
      source_id: 'mail',
      source_version_id: 'v1',
      room_number: null,
      same_offer: false,
      outcome: 'conditions',
      next_step: null,
      confirmed: ['courtyard_windows'],
      fragment: 'Окна во двор.',
      reason: 'Проверено',
    });
    rerender(form(8));
    expect(submit).toBeDisabled();
    expect(quote).toHaveValue('Окна во двор.');
  });

  it('separates a replacement from an explicitly verified continuation of the same room', async () => {
    const user = userEvent.setup();
    const save = vi.fn().mockResolvedValue(undefined);
    const original = proposal();
    original.room_number = '214';
    original.confirmed_room_conditions = ['quiet_room'];
    original.body.follow_up.requirements = ['courtyard_windows'];
    const reply = {
      source_id: 'mail',
      version_id: 'v2',
      text_sha256: 'hash',
      title: 'Отель',
      text: 'Окна № 214 во двор. Окна № 218 во двор.',
      origin: 'current' as const,
      spans: [],
    };
    render(
      <HotelReplyForm
        proposal={original}
        reply={reply}
        busy={false}
        onSave={save}
        onCancel={vi.fn()}
      />,
    );
    const quote = screen.getByLabelText('Дословная цитата из ответа');
    const submit = screen.getByRole('button', { name: 'Сохранить новую версию' });
    const windows = () => screen.getByRole('checkbox', { name: 'Подтверждение окон во двор' });
    await user.type(screen.getByLabelText('Основание для новой версии'), 'Проверено');
    expect(windows()).toBeDisabled();
    expect(screen.getByRole('alert')).toHaveTextContent('Уточните');
    fireEvent.change(quote, { target: { value: 'Окна № 214 во двор.' } });
    await user.click(windows());
    expect(screen.getByRole('status')).toHaveTextContent('Подтверждение тихого номера');
    await user.click(screen.getByRole('checkbox', { name: /то же предложение/ }));
    expect(windows()).not.toBeChecked();
    await user.click(windows());
    expect(screen.getByRole('status')).toHaveTextContent('Все запрошенные условия отмечены');
    fireEvent.change(quote, { target: { value: 'Окна № 218 во двор.' } });
    expect(submit).toBeDisabled();
    expect(screen.queryByRole('checkbox', { name: /то же предложение/ })).toBeNull();
    await user.click(windows());
    expect(screen.getByRole('status')).toHaveTextContent('Подтверждение тихого номера');
    await user.click(submit);
    expect(save).toHaveBeenCalledWith(
      expect.objectContaining({
        room_number: '218',
        same_offer: false,
        confirmed: ['courtyard_windows'],
      }),
    );
  });

  it('saves a structured correction, separate fragments and an immutable revision reason', async () => {
    const user = userEvent.setup();
    const save = vi.fn().mockResolvedValue(undefined);
    render(<ProposalEditor proposal={proposal()} busy={false} onSave={save} onCancel={vi.fn()} />);

    await user.selectOptions(screen.getByLabelText('Факт 1: значение'), 'conditional');
    await user.click(screen.getByRole('button', { name: 'Удалить событие 1' }));
    await user.type(screen.getByLabelText('Причина исправления'), 'Согласие зависит от условий.');
    await user.click(screen.getByRole('button', { name: 'Сохранить новую версию' }));

    expect(save).toHaveBeenCalledOnce();
    expect(save).toHaveBeenCalledWith(
      expect.objectContaining({
        facts: [
          {
            key: 'alternative_acceptance',
            value: 'conditional',
            evidence: [
              { source_id: 'source-1', fragments: ['Если тихо, согласен.', 'Ответа нет.'] },
            ],
          },
        ],
        timeline: [],
      }),
      'Согласие зависит от условий.',
      7,
    );
  });

  it('requires a nonblank reason before creating a revision', async () => {
    const save = vi.fn();
    render(<ProposalEditor proposal={proposal()} busy={false} onSave={save} onCancel={vi.fn()} />);
    fireEvent.submit(screen.getByRole('form', { name: 'Исправление разбора' }));
    expect(save).not.toHaveBeenCalled();
    expect(screen.getByRole('alert')).toHaveTextContent('Укажите причину');
  });

  it('keeps the version read when editing began, even after the parent refreshes', async () => {
    const user = userEvent.setup();
    const save = vi.fn().mockResolvedValue(undefined);
    const initial = proposal();
    const { rerender } = render(
      <ProposalEditor proposal={initial} busy={false} onSave={save} onCancel={vi.fn()} />,
    );
    await user.type(screen.getByLabelText('Причина исправления'), 'Проверено вручную');
    rerender(
      <ProposalEditor
        proposal={{ ...initial, case_version: 8 }}
        busy={false}
        onSave={save}
        onCancel={vi.fn()}
      />,
    );
    await user.click(screen.getByRole('button', { name: 'Сохранить новую версию' }));
    expect(save).toHaveBeenCalledWith(expect.anything(), 'Проверено вручную', 7);
  });

  it('retains the draft after a failed save and lets the operator cancel explicitly', async () => {
    const user = userEvent.setup();
    const save = vi.fn().mockRejectedValue(new Error('Conflict'));
    const cancel = vi.fn();
    render(<ProposalEditor proposal={proposal()} busy={false} onSave={save} onCancel={cancel} />);
    const fragment = screen.getByLabelText('Факт 1 · доказательство 1 · фрагмент 2');
    await user.clear(fragment);
    await user.type(fragment, 'Уточнённый отдельный фрагмент');
    await user.type(screen.getByLabelText('Причина исправления'), 'Уточнил доказательство');
    await user.click(screen.getByRole('button', { name: 'Сохранить новую версию' }));
    await waitFor(() =>
      expect(screen.getByRole('alert')).toHaveTextContent('Правки сохранены в редакторе'),
    );
    expect(fragment).toHaveValue('Уточнённый отдельный фрагмент');
    expect(screen.getByLabelText('Причина исправления')).toHaveValue('Уточнил доказательство');
    await user.click(screen.getByRole('button', { name: 'Отменить исправление' }));
    expect(cancel).toHaveBeenCalledOnce();
  });
});
