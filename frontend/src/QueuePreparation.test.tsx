import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, it, vi } from 'vitest';
import { api, ApiError, command } from './api';
import type { CaseSummary } from './api-types';
import { QueuePreparation } from './QueuePreparation';

vi.mock('./api', async (load) => ({
  ...(await load<typeof import('./api')>()),
  api: vi.fn(),
  command: vi.fn(),
  newKey: () => 'single-attempt',
}));

const fresh: CaseSummary = {
  id: 'fresh',
  version: 1,
  content_revision: 1,
  title: 'Новая заявка',
  current_proposal_revision_id: null,
  analysis_running: false,
  blocking_issue_count: 0,
  status: 'unanalysed',
  created_at: '2026-01-02T10:11:12Z',
  updated_at: '2026-01-02T10:11:12Z',
};

it('never selects Live implicitly, even on a missing replay, and reuses the same key on a lost response', async () => {
  const user = userEvent.setup();
  const started = vi.fn();
  vi.mocked(api).mockImplementation(async (path) =>
    path.endsWith('capabilities') ? { live_available: true } : [],
  );
  vi.mocked(command)
    .mockRejectedValueOnce(new ApiError('NETWORK_ERROR', 'Нет ответа', { outcomeUnknown: true }))
    .mockResolvedValueOnce({});
  render(<QueuePreparation cases={[fresh]} onStarted={started} />);
  expect(await screen.findByRole('button', { name: 'Запустить Replay в фоне' })).toBeDisabled();
  expect(command).not.toHaveBeenCalled();
  await user.selectOptions(screen.getByLabelText('Режим подготовки'), 'live');
  await user.click(screen.getByRole('button', { name: 'Запустить Live в фоне' }));
  expect(started).not.toHaveBeenCalled();
  await user.click(await screen.findByRole('button', { name: 'Проверить результат запроса' }));
  await waitFor(() => expect(started).toHaveBeenCalledOnce());
  expect(command).toHaveBeenCalledTimes(2);
  expect(vi.mocked(command).mock.calls[0]).toEqual([
    '/cases/fresh/runs',
    'POST',
    { mode: 'live', expected_case_version: 1 },
    'single-attempt',
  ]);
  expect(vi.mocked(command).mock.calls[1]).toEqual(vi.mocked(command).mock.calls[0]);
});
