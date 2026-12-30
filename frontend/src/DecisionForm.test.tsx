import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { ProposalView, RelocationStepView } from './api-types';
import { DecisionForm } from './DecisionForm';
import { ProposalRead } from './ProposalRead';
import { ReturnRelocationForm } from './ReturnRelocationForm';

function proposal(overrides: Partial<ProposalView> = {}): ProposalView {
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
    status: 'needs_operator_review',
    latest_validation: null,
    validations: [],
    blocking_issues: [],
    decision: null,
    decision_current: false,
    room_consent_valid: false,
    case_version: 7,
    snapshot: {
      case_id: 'V04',
      user_text: 'Обращение',
      requested_fact_keys: [],
      money: null,
      context: {},
      catalog: [],
    },
    body: {
      case_id: 'V04',
      facts: [],
      timeline: [],
      readiness: 'human_review',
      follow_up: { action: 'none', locator: null, requirements: [] },
    },
    ...overrides,
  };
}

it('ties the return to a specific handoff, current guest quote and explicit refusal', async () => {
  const user = userEvent.setup();
  const fragment = 'Я отказываюсь от переселения в № 312.';
  const reply = {
    source_id: 'mail',
    version_id: 'v9',
    text_sha256: 'hash',
    text: 'Здравствуйте. ' + fragment,
    title: 'Гость',
    origin: 'current' as const,
    spans: [],
  };
  const onSave = vi.fn().mockResolvedValue(undefined);
  const form = (version: number) => (
    <ReturnRelocationForm
      reply={reply}
      proposal={proposal({
        case_version: version,
        room_number: '312',
        return_source_ids: ['mail'],
      })}
      busy={false}
      onSave={onSave}
      onCancel={vi.fn()}
      handoffId="h1"
    />
  );
  const { rerender } = render(form(9));
  const submit = screen.getByRole('button', { name: 'Остановить оформление и вернуть оператору' });
  const verified = screen.getByRole('checkbox');
  await user.type(screen.getByLabelText('Причина возврата оператору'), 'Отказ от 312');
  expect(submit).toBeDisabled();
  await user.click(verified);
  const quote = screen.getByLabelText('Цитата с отказом гостя');
  fireEvent.change(quote, { target: { value: 'Выдумка' } });
  expect(verified).toBeDisabled();
  fireEvent.change(quote, { target: { value: fragment } });
  expect(verified).not.toBeChecked();
  await user.click(verified);
  await user.click(submit);
  expect(onSave).toHaveBeenCalledWith({
    action: 'return',
    expected_case_version: 9,
    handoff_id: 'h1',
    source_id: 'mail',
    source_version_id: 'v9',
    guest_declined: true,
    fragment,
    note: 'Отказ от 312',
  });
  rerender(form(10));
  expect(submit).toBeDisabled();
});

it('shows only a reviewed and current refusal action, never an active transfer', () => {
  const props = { disabled: false, onEvidence: vi.fn(), onTransfer: vi.fn(), onStep: vi.fn() };
  const pending = proposal({ hotel_refusal: { source_id: 'mail', next_step: 'consult_guest' } });
  const { rerender } = render(<ProposalRead {...props} proposal={pending} />);
  expect(screen.getByText('Подходящих номеров нет')).toBeVisible();
  expect(screen.getByText('Уточнить у гостя, как поступить')).toBeVisible();
  expect(screen.queryByText('Следующий шаг не предложен')).toBeNull();
  expect(screen.queryByText('Черновик для гостя')).toBeNull();
  const reviewed = proposal({
    ...pending,
    status: 'approved',
    decision_current: true,
    decision: {
      id: 'review',
      kind: 'approve',
      case_id: 'V04',
      proposal_revision_id: pending.id,
      actor: 'demo_operator',
      reason: 'Проверено',
      validation_check_id: 'check',
      body_sha256: 'hash',
      source_bindings_digest: 'bindings',
      created_at: '2026-10-08T12:30:00Z',
      result_case_version: 8,
    },
  });
  rerender(<ProposalRead {...props} proposal={reviewed} />);
  expect(screen.getByText('Черновик для гостя')).toBeVisible();
  expect(screen.queryByRole('button', { name: 'Передать на оформление переселения' })).toBeNull();
  rerender(
    <ProposalRead
      {...props}
      proposal={{
        ...reviewed,
        hotel_refusal: { source_id: 'mail', next_step: 'find_alternative' },
      }}
    />,
  );
  expect(screen.getByText('Задание на подбор')).toBeVisible();
  rerender(
    <ProposalRead {...props} proposal={{ ...reviewed, stale: true, decision_current: false }} />,
  );
  expect(screen.queryByText('Черновик для гостя')).toBeNull();
});

it('allows an explicit operator closure only after a reviewed final guest message', async () => {
  const user = userEvent.setup();
  const onStep = vi.fn().mockResolvedValue(undefined);
  const returned: RelocationStepView = {
    id: 'return',
    handoff_id: 'h',
    action: 'return',
    actor: 'demo_executor',
    created_at: '2026-10-08T15:00:00Z',
    result_case_version: 5,
    destination: null,
    reference: null,
    outcome: null,
    note: 'Отказ от 312',
  };
  const props = {
    disabled: false,
    onTransfer: vi.fn(),
    onStep,
    onEvidence: vi.fn(),
    history: [returned],
    relocation: {
      id: 'h',
      case_id: 'V04',
      proposal_revision_id: 'initial',
      return_revision_id: 'returned',
      actor: 'demo_operator',
      result_case_version: 4,
      created_at: returned.created_at,
    },
  };
  const reviewed = proposal({
    room_decline_source_id: 'first',
    status: 'approved',
    decision_current: true,
    decision: {
      id: 'review',
      kind: 'approve',
      case_id: 'V04',
      proposal_revision_id: 'proposal-1',
      actor: 'demo_operator',
      reason: 'Проверено',
      validation_check_id: 'check',
      body_sha256: 'hash',
      source_bindings_digest: 'bindings',
      created_at: returned.created_at,
      result_case_version: 7,
    },
  });
  const final = { ...reviewed, stay_source_id: 'stay' };
  const button = () => screen.queryByRole('button', { name: 'Закрыть обращение без переселения' });
  const { rerender } = render(<ProposalRead {...props} proposal={reviewed} />);
  expect(button()).toBeNull();
  rerender(
    <ProposalRead {...props} proposal={{ ...final, decision: null, decision_current: false }} />,
  );
  expect(button()).toBeNull();
  rerender(<ProposalRead {...props} proposal={final} />);
  expect(button()).toBeDisabled();
  await user.type(screen.getByLabelText('Итог обращения'), 'Без переселения');
  expect(button()).toBeDisabled();
  await user.click(screen.getByRole('checkbox', { name: /Исходный номер/ }));
  await user.click(button()!);
  expect(onStep).toHaveBeenCalledWith({
    action: 'close_without_relocation',
    expected_case_version: 7,
    handoff_id: 'h',
    proposal_revision_id: 'proposal-1',
    original_room_verified: true,
    note: 'Без переселения',
  });
  rerender(<ProposalRead {...props} proposal={{ ...final, case_version: 8 }} />);
  expect(button()).toBeDisabled();
  rerender(
    <ProposalRead
      {...props}
      proposal={final}
      disabled
      history={[
        returned,
        {
          ...returned,
          id: 'end',
          actor: 'demo_operator',
          action: 'close_without_relocation',
          note: 'Без переселения',
        },
      ]}
    />,
  );
  expect(button()).toBeNull();
  expect(screen.getByText('Закрыто без переселения')).toBeVisible();
  expect(screen.getByText('Гость остаётся в исходном номере')).toBeVisible();
  expect(screen.queryByText('Уточнить дальнейшие пожелания гостя')).toBeNull();
  expect(screen.queryByText('Оформить переселение')).toBeNull();
});

it('keeps effective consent, operator approval and relocation as separate steps', async () => {
  const user = userEvent.setup();
  const transfer = vi.fn().mockResolvedValue(undefined);
  const reviewed = proposal({
    origin: 'operator',
    confirmed_room_conditions: ['quiet_room', 'courtyard_windows'],
    room_consent_valid: true,
    decision_current: true,
    status: 'approved',
    decision: {
      id: 'review',
      kind: 'approve',
      case_id: 'V04',
      proposal_revision_id: 'proposal-1',
      actor: 'demo_operator',
      reason: 'Проверено',
      validation_check_id: 'check',
      body_sha256: 'hash',
      source_bindings_digest: 'bindings',
      created_at: '2026-11-13T08:00:00Z',
      result_case_version: 7,
    },
  });
  const props = { disabled: false, onEvidence: vi.fn(), onTransfer: transfer, onStep: vi.fn() };
  const action = 'Передать на оформление переселения';
  const { rerender } = render(
    <ProposalRead
      {...props}
      proposal={{
        ...reviewed,
        status: 'needs_operator_review',
        decision: null,
        decision_current: false,
      }}
    />,
  );
  expect(screen.getByText('Согласие действительно')).toBeVisible();
  expect(screen.queryByRole('button', { name: action })).toBeNull();
  rerender(<ProposalRead {...props} proposal={reviewed} />);
  expect(transfer).not.toHaveBeenCalled();
  await user.click(screen.getByRole('button', { name: action }));
  expect(transfer).toHaveBeenCalledOnce();
  rerender(
    <ProposalRead
      {...props}
      proposal={reviewed}
      relocation={{
        id: 'handoff',
        case_id: 'V04',
        proposal_revision_id: reviewed.id,
        actor: 'demo_operator',
        created_at: '2026-11-13T08:01:00Z',
        result_case_version: 8,
      }}
    />,
  );
  expect(screen.queryByRole('button', { name: action })).toBeNull();
  expect(screen.getByText('Передано на оформление переселения')).toBeVisible();
  expect(screen.getByRole('link', { name: /Открыть очередь переселений/ })).toHaveAttribute(
    'href',
    '/?queue=relocation',
  );
});

describe('DecisionForm', () => {
  it('sends an explicit approval with comment and the version read by the operator', async () => {
    const user = userEvent.setup();
    const write = vi.fn().mockResolvedValue(undefined);
    render(<DecisionForm proposal={proposal()} disabled={false} write={write} />);
    await user.type(
      screen.getByLabelText('Комментарий к решению'),
      'Проверены смысл и доказательства',
    );
    await user.click(screen.getByRole('button', { name: 'Подтвердить разбор' }));
    expect(write).toHaveBeenCalledWith(
      '/proposals/proposal-1/decision',
      'POST',
      {
        kind: 'approve',
        reason: 'Проверены смысл и доказательства',
        expected_case_version: 7,
      },
      true,
    );
    expect(screen.getByLabelText('Комментарий к решению')).toHaveValue('');
  });

  it('allows rejection with reason when blocking issues prevent approval', async () => {
    const user = userEvent.setup();
    const write = vi.fn().mockResolvedValue(undefined);
    render(
      <DecisionForm
        proposal={proposal({
          blocking_issues: [{ code: 'INVALID', path: ['facts'], message: 'Ошибка' }],
        })}
        disabled={false}
        write={write}
      />,
    );
    expect(screen.getByRole('button', { name: 'Подтвердить разбор' })).toBeDisabled();
    await user.type(screen.getByLabelText('Комментарий к решению'), 'Противоречие в согласии');
    await user.click(screen.getByRole('button', { name: 'Отклонить разбор' }));
    expect(write).toHaveBeenCalledWith(
      expect.any(String),
      'POST',
      {
        kind: 'reject',
        reason: 'Противоречие в согласии',
        expected_case_version: 7,
      },
      true,
    );
    expect(screen.getByLabelText('Комментарий к решению')).toHaveValue('');
  });

  it('preserves a comment across a version change and requires explicit acknowledgement', async () => {
    const user = userEvent.setup();
    const write = vi.fn().mockResolvedValue(undefined);
    const { rerender } = render(
      <DecisionForm proposal={proposal()} disabled={false} write={write} />,
    );
    await user.type(
      screen.getByLabelText('Комментарий к решению'),
      'Проверил первоначальную версию',
    );
    rerender(
      <DecisionForm proposal={proposal({ case_version: 8 })} disabled={false} write={write} />,
    );
    expect(screen.getByLabelText('Комментарий к решению')).toHaveValue(
      'Проверил первоначальную версию',
    );
    expect(screen.getByRole('button', { name: 'Подтвердить разбор' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Отклонить разбор' })).toBeDisabled();
    expect(screen.getByRole('status')).toHaveTextContent('Обращение изменилось');
    expect(write).not.toHaveBeenCalled();
    await user.click(screen.getByRole('button', { name: 'Проверил обновлённые данные' }));
    await user.click(screen.getByRole('button', { name: 'Подтвердить разбор' }));
    expect(write).toHaveBeenCalledWith(
      expect.any(String),
      'POST',
      {
        kind: 'approve',
        reason: 'Проверил первоначальную версию',
        expected_case_version: 8,
      },
      true,
    );
  });

  it('uses the latest version when the form is still empty during refresh', async () => {
    const user = userEvent.setup();
    const write = vi.fn().mockResolvedValue(undefined);
    const { rerender } = render(
      <DecisionForm proposal={proposal()} disabled={false} write={write} />,
    );
    rerender(
      <DecisionForm proposal={proposal({ case_version: 8 })} disabled={false} write={write} />,
    );
    await user.type(screen.getByLabelText('Комментарий к решению'), 'Проверил обновлённые данные');
    await user.click(screen.getByRole('button', { name: 'Подтвердить разбор' }));
    expect(write).toHaveBeenCalledWith(
      expect.any(String),
      'POST',
      {
        kind: 'approve',
        reason: 'Проверил обновлённые данные',
        expected_case_version: 8,
      },
      true,
    );
    expect(
      screen.queryByRole('button', { name: 'Проверил обновлённые данные' }),
    ).not.toBeInTheDocument();
  });

  it('requires a comment and retains it after a failed write', async () => {
    const user = userEvent.setup();
    const write = vi.fn().mockRejectedValue(new Error('Conflict'));
    render(<DecisionForm proposal={proposal()} disabled={false} write={write} />);
    fireEvent.submit(screen.getByRole('form', { name: 'Решение по разбору' }));
    expect(write).not.toHaveBeenCalled();
    await user.type(screen.getByLabelText('Комментарий к решению'), 'Мой комментарий');
    await user.click(screen.getByRole('button', { name: 'Подтвердить разбор' }));
    await waitFor(() =>
      expect(screen.getByRole('alert')).toHaveTextContent('Комментарий сохранён'),
    );
    expect(screen.getByLabelText('Комментарий к решению')).toHaveValue('Мой комментарий');
  });
});
