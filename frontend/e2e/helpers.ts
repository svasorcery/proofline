import { expect } from '@playwright/test';
import type { Page } from '@playwright/test';
import type { RunView } from '../src/api-types';

export async function showRunControls(page: Page) {
  await expect(page.getByLabel('Версия разбора')).toBeVisible();
  const toggle = page.getByRole('button', { name: 'Повторный анализ', exact: true });
  if ((await toggle.isVisible()) && (await toggle.getAttribute('aria-expanded')) === 'false') {
    await toggle.click();
  }
  await expect(page.getByRole('combobox', { name: 'Режим анализа' })).toBeVisible();
}

export async function startReplay(page: Page) {
  await showRunControls(page);
  const response = page.waitForResponse(
    (r) => /\/cases\/[^/]+\/runs$/.test(r.url()) && r.request().method() === 'POST',
  );
  await page.getByRole('button', { name: 'Запустить Replay' }).click();
  const result = await response;
  expect(result.ok()).toBeTruthy();
  expect(result.status()).toBe(202);
  const accepted = (await result.json()) as RunView;
  expect(accepted.status).toBe('running');
  const readRun = async () =>
    (await (await page.request.get(`/api/v1/runs/${accepted.id}`)).json()) as RunView;
  await expect.poll(async () => (await readRun()).status).toBe('succeeded');
  const run = await readRun();
  await expect(page.getByLabel('Версия разбора')).toHaveValue(run.proposal_revision_id!);
  await expect(page.getByRole('button', { name: 'Повторный анализ', exact: true })).toHaveAttribute(
    'aria-expanded',
    'false',
  );
  await expect(page.getByText(/Происхождение: Replay · сохранённая запись/)).toBeVisible();
  return run;
}
