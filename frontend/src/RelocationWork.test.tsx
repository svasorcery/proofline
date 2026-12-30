import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, it, vi } from 'vitest';
import type { RelocationStepView, RelocationView } from './api-types';
import { RelocationWork } from './RelocationWork';

const handoff: RelocationView = {
  id: 'h1',
  proposal_revision_id: 'p3',
  case_id: 'V04',
  result_case_version: 7,
  actor: 'demo_operator',
  created_at: '2026-10-08T15:00:00+03:00',
};

const claim: RelocationStepView = {
  id: 'step1',
  handoff_id: handoff.id,
  action: 'claim',
  actor: 'demo_executor',
  created_at: handoff.created_at,
  result_case_version: 8,
  destination: null,
  reference: null,
  outcome: null,
  note: null,
};

it('allows a guest message before arrangement and never offers a return as a booking rollback', async () => {
  const user = userEvent.setup();
  const send = vi.fn().mockResolvedValue(undefined);
  const props = {
    handoff,
    version: 8,
    disabled: false,
    onStep: vi.fn(),
    onGuestMessage: send,
    roomNumber: '312',
  };
  const { rerender } = render(<RelocationWork {...props} history={[]} current />);
  const button = () => screen.queryByRole('button', { name: 'Гость отказался от переселения' });
  expect(button()).toBeVisible();
  rerender(<RelocationWork {...props} history={[claim]} current />);
  await user.click(button()!);
  expect(screen.queryByRole('button', { name: 'Оформить переселение' })).toBeNull();
  const submit = screen.getByRole('button', { name: 'Сохранить сообщение гостя' });
  expect(submit).toBeDisabled();
  await user.type(screen.getByLabelText('Сообщение гостя'), 'Не переселяйте меня в № 312.');
  await user.click(submit);
  expect(send).toHaveBeenCalledWith('Не переселяйте меня в № 312.', 8);
  expect(props.onStep).not.toHaveBeenCalled();
  rerender(
    <RelocationWork
      {...props}
      current={false}
      history={[claim, { ...claim, id: 'arranged', action: 'arrange', reference: 'PL-312' }]}
    />,
  );
  expect(button()).toBeNull();
  expect(screen.getByRole('alert')).toHaveTextContent('уже оформлено');
  rerender(
    <RelocationWork
      {...props}
      current={false}
      history={[claim, { ...claim, id: 'returned', action: 'return', note: 'Отказ гостя' }]}
    />,
  );
  expect(screen.getByText('Возвращено оператору')).toBeVisible();
  expect(screen.getByText('Отказ гостя')).toBeVisible();
  expect(screen.queryByRole('button')).toBeNull();
});

it('keeps arrangement explicit and requires a fresh review and verified placement', async () => {
  const user = userEvent.setup();
  const submit = vi.fn().mockResolvedValue(undefined);
  const props = { handoff, history: [claim], version: 8, disabled: false, onStep: submit };
  const { rerender } = render(<RelocationWork {...props} current={false} />);
  expect(screen.queryByRole('button', { name: 'Оформить переселение' })).toBeNull();
  rerender(<RelocationWork {...props} current />);
  const arrange = screen.getByRole('button', { name: 'Оформить переселение' });
  fireEvent.change(screen.getByLabelText('Куда переселяем гостя'), {
    target: { value: 'Соседний корпус' },
  });
  expect(arrange).toBeDisabled();
  await user.click(screen.getByRole('checkbox'));
  await user.click(arrange);
  expect(submit).toHaveBeenCalledWith({
    action: 'arrange',
    expected_case_version: 8,
    destination: 'Соседний корпус',
    conditions_verified: true,
  });
});

it('blocks closure until success and keeps the result visible after closing', async () => {
  const user = userEvent.setup();
  const submit = vi.fn().mockResolvedValue(undefined);
  const arranged: RelocationStepView = {
    ...claim,
    id: 'step2',
    action: 'arrange',
    reference: 'PL-123',
    destination: 'Соседний корпус',
  };
  const issue: RelocationStepView = {
    ...claim,
    id: 'step3',
    action: 'record',
    outcome: 'needs_attention',
    note: 'Сверить номер',
  };
  const completed: RelocationStepView = {
    ...issue,
    id: 'step4',
    outcome: 'completed',
    note: 'Подтверждена смена корпуса',
  };
  const props = { handoff, current: true, disabled: false, version: 11, onStep: submit };
  const history = [claim, arranged, issue];
  const { rerender } = render(<RelocationWork {...props} history={history} />);
  expect(screen.queryByRole('button', { name: 'Закрыть обращение' })).toBeNull();
  expect(screen.getByRole('button', { name: 'Зафиксировать результат' })).toBeDisabled();
  rerender(<RelocationWork {...props} history={[...history, completed]} />);
  await user.click(screen.getByRole('button', { name: 'Закрыть обращение' }));
  expect(submit).toHaveBeenCalledWith({ action: 'close', expected_case_version: 11 });
  rerender(
    <RelocationWork
      {...props}
      history={[...history, completed, { ...claim, id: 'step5', action: 'close' }]}
    />,
  );
  expect(screen.queryByRole('button')).toBeNull();
  expect(screen.getByText('PL-123')).toBeVisible();
  expect(screen.getByText('Подтверждена смена корпуса')).toBeVisible();
});
