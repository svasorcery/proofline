import { expect, test } from '@playwright/test';
import type { ProposalView } from '../src/api-types';
import { startReplay } from './helpers';

test('restore only the missing submission from the V02 warning and review the new version', async ({
  page,
  request,
}) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  await page.goto('/cases/V02');
  const run = await startReplay(page);
  const read = async (id: string) =>
    (await (await request.get('/api/v1/proposals/' + id)).json()) as ProposalView;
  const parent = await read(run.proposal_revision_id!);
  const button = (name: string) => page.getByRole('button', { name, exact: true });
  const approve = button('Подтвердить разбор');
  const send = 'Отправлено клиентом через форму: 2026-09-18T12:09:55+03:00';
  const actions: string[] = [];
  page.on('request', (req) => {
    if (req.method() !== 'GET') actions.push(req.url());
  });
  expect(parent.blocking_issues.map((i) => i.code)).toEqual(['support_form_send_missing']);
  await expect(approve).toBeDisabled();
  await page.getByRole('button', { name: /К замечаниям и правкам/ }).click();
  const panel = page.getByRole('form', { name: 'Исправления по замечаниям' });
  await expect(panel).toBeInViewport();
  await expect(panel.getByText(send, { exact: true })).toBeInViewport();
  await expect(page.getByTestId('source-text').locator('mark[data-focused=true]')).toHaveText(send);
  await expect(page.getByTestId('source-text')).toContainText(
    'Получено службой поддержки: 2026-09-18T12:10:00+03:00',
  );
  const add = button('Добавить отправку в хронологию');
  await add.click();
  await expect(page.getByLabel('Версия разбора')).toBeDisabled();
  await expect(button('Сохранить новую версию')).toBeDisabled();
  await expect(approve).toBeDisabled();
  await button('Отменить добавление').click();
  await expect(page.getByLabel('Версия разбора')).toBeEnabled();
  await add.click();
  await expect(page.getByLabel('Событие 2: тип')).toHaveCount(0);
  await panel
    .getByLabel('Причина исправления')
    .fill('Отправка и получение формы подтверждены разными строками.');
  expect(actions).toEqual([]);
  const saving = page.waitForResponse(
    (r) => r.request().method() === 'POST' && r.url().endsWith('/revisions'),
  );
  await button('Сохранить новую версию').click();
  const response = await saving;
  expect(response.status()).toBe(201);
  const child = (await response.json()) as ProposalView;
  expect(child.body).toEqual({
    ...parent.body,
    timeline: [
      parent.body.timeline[0],
      {
        event_type: 'customer_replied',
        time: { role: 'sent', value: '2026-09-18T12:09:55+03:00' },
        evidence: [{ source_id: '5c3fe2fc12a3430e', fragments: [send] }],
      },
      parent.body.timeline[1],
    ],
  });
  expect(child.parent_revision_id).toBe(parent.id);
  expect(child.snapshot).toEqual(parent.snapshot);
  expect(child.decision).toBeNull();
  expect(child.blocking_issues).toEqual([]);
  await expect(approve).toBeEnabled();
  await expect(page.locator('.timeline li')).toHaveCount(3);
  const sent = page.locator('.timeline li').nth(1);
  await expect(sent).toContainText('Клиент отправил обращение через форму');
  await expect(page.locator('.timeline li').nth(2)).toContainText('Поддержка получила форму');
  await sent.getByRole('button', { name: /Отправлено клиентом через форму/ }).click();
  await expect(page.getByTestId('source-text').locator('mark[data-focused=true]')).toHaveText(send);
  await page.reload();
  await expect(page.getByLabel('Версия разбора')).toHaveValue(child.id);
  await expect(add).toHaveCount(0);
  await page.getByLabel('Версия разбора').selectOption(parent.id);
  await expect(page.locator('.timeline li')).toHaveCount(2);
  await expect(add).toHaveCount(0);
  await expect(approve).toBeDisabled();
  expect((await read(parent.id)).body).toEqual(parent.body);
  expect(actions).toHaveLength(1);
});

test('V02 on mobile shows both marks and a cancellable, unsaved draft', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/cases/V02');
  await startReplay(page);
  await page.getByRole('button', { name: /К замечаниям и правкам/ }).click();
  const panel = page.getByRole('form', { name: 'Исправления по замечаниям' });
  await panel.getByText('Текст формы', { exact: true }).click();
  await expect(panel.locator('details blockquote')).toContainText('Получено службой поддержки');
  await panel.getByText('Текст формы', { exact: true }).click();
  await panel.getByRole('button', { name: 'Добавить отправку в хронологию' }).click();
  await expect(page.locator('body')).toHaveJSProperty('scrollWidth', 390);
  await panel.getByRole('button', { name: 'Сбросить правки' }).click();
  await expect(page.getByRole('button', { name: 'Подтвердить разбор' })).toBeDisabled();
  await expect(page.locator('.timeline li')).toHaveCount(2);
});
