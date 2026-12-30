import { expect, test } from '@playwright/test';
import type { CaseDetail } from '../src/api-types';
import { startReplay } from './helpers';

test('prepared cases show the outcome and first proof before rerun settings', async ({ page }) => {
  test.setTimeout(75000);
  await page.setViewportSize({ width: 1366, height: 768 });
  for (const id of ['V01', 'V02', 'V03', 'V04', 'V05', 'V06']) {
    await page.goto('/cases/' + id);
    // Other scenarios can leave an operator correction or decision on the active version.
    await startReplay(page);
    await page.reload();
    const data = (await (await page.request.get('/api/v1/cases/' + id)).json()) as CaseDetail;
    const question = page.getByRole('region', { name: 'Вопрос клиента', exact: true });
    const original = question.locator('blockquote');
    await expect(original).toHaveText(data.user_text);
    await expect(original).toBeInViewport({ ratio: 1 });
    expect(await original.evaluate((el) => el.scrollHeight <= el.clientHeight + 1)).toBe(true);
    await expect(page.locator('.input-section')).not.toHaveAttribute('open');
    const settings = page.getByRole('button', { name: 'Повторный анализ', exact: true });
    await expect(settings).toHaveAttribute('aria-expanded', 'false');
    await expect(page.getByRole('region', { name: 'Что проверить' })).toBeVisible();
    await expect(page.getByRole('combobox', { name: 'Режим анализа' })).toHaveCount(0);
    await expect(page.locator('.fact-value').first()).toBeInViewport({ ratio: 1 });
    await expect(page.locator('button.evidence').first()).toBeInViewport({ ratio: 1 });
    await expect(page.getByLabel('Версия разбора')).toBeVisible();
    expect(await page.evaluate(() => window.scrollY)).toBe(0);
    await page.setViewportSize({ width: 375, height: 844 });
    await expect(original).toBeInViewport({ ratio: 1 });
    expect(await original.evaluate((el) => el.scrollHeight <= el.clientHeight + 1)).toBe(true);
    await expect(page.locator('body')).toHaveJSProperty('scrollWidth', 375);
    await page.setViewportSize({ width: 1366, height: 768 });
  }
});

test('opening and closing repeat analysis on mobile is read-only and keeps the selected evidence', async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/cases/V03');
  const toggle = page.getByRole('button', { name: 'Повторный анализ', exact: true });
  await expect(toggle).toBeVisible();
  const writes: string[] = [];
  page.on('request', (req) => {
    if (req.method() !== 'GET') writes.push(req.url());
  });
  const first = page.locator('button.evidence').first();
  await expect(first).toBeInViewport({ ratio: 1 });
  // A 390px window with a non-overlay scrollbar leaves 375px for the page.
  await page.setViewportSize({ width: 375, height: 844 });
  await expect(first).toBeInViewport({ ratio: 1 });
  const bank = page.getByRole('button', { name: /Дата проводки/ }).first();
  await bank.click();
  await page.getByRole('button', { name: 'Вернуться к разбору' }).click();
  await expect(bank).toHaveAttribute('aria-pressed', 'true');
  await page.evaluate(() => window.scrollTo(0, 0));
  await toggle.click();
  await expect(toggle).toHaveAttribute('aria-expanded', 'true');
  await expect(page.getByRole('combobox', { name: 'Режим анализа' })).toHaveValue('replay');
  await expect(page.getByRole('button', { name: 'Запустить Replay' })).toBeEnabled();
  await toggle.click();
  await expect(page.getByRole('button', { name: 'Запустить Replay' })).toHaveCount(0);
  await expect(bank).toHaveAttribute('aria-pressed', 'true');
  await expect(first).toBeInViewport({ ratio: 1 });
  await expect(page.locator('body')).toHaveJSProperty('scrollWidth', 375);
  expect(writes).toEqual([]);
});
