import { expect, test } from '@playwright/test';
import type { CaseDetail, RunView, ReplayOption } from '../src/api-types';

test('admit before navigation and verify a prepared posting from the queue', async ({
  page,
  request,
}) => {
  const base = '/api/v1/cases/V03';
  const c = (await (await request.get(base)).json()) as CaseDetail;
  const [option] = (await (await request.get(base + '/replay-options')).json()) as ReplayOption[];
  const result = await request.post(base + '/runs', {
    headers: { Prefer: 'respond-async', 'Idempotency-Key': crypto.randomUUID() },
    data: { expected_case_version: c.version, mode: 'replay', replay_id: option!.replay_id },
  });
  expect(result.status()).toBe(202);
  const run = (await result.json()) as RunView;
  expect(run.status).toBe('running');
  const posts: string[] = [];
  page.on('request', (req) => {
    if (req.method() === 'POST' && req.url().endsWith('/runs')) posts.push(req.url());
  });
  await page.goto('/');
  const row = page.getByRole('row', { name: /V03/ });
  await expect(row).toContainText('Сверьте номер трассы');
  await row.click();
  const panel = page.getByRole('region', { name: 'Что проверить' });
  await expect(panel).toContainText('дату зачисления');
  const latest = (await (await request.get('/api/v1/runs/' + run.id)).json()) as RunView;
  await expect(page.getByLabel('Версия разбора')).toHaveValue(latest.proposal_revision_id!);
  await panel.getByRole('button', { name: /К доказательствам/ }).click();
  await expect(
    page.getByTestId('source-text').locator('mark').filter({ hasText: 'Дата проводки' }).first(),
  ).toBeVisible();
  await page.reload();
  await expect(panel).toBeVisible();
  expect(posts).toHaveLength(0);
});
