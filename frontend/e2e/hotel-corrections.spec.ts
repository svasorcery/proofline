import { expect, test } from '@playwright/test';
import type { ProposalView } from '../src/api-types';
import { startReplay } from './helpers';

test('correct both hotel issues from the checks and keep the original review', async ({
  page,
  request,
}) => {
  await page.goto('/cases/V04');
  const run = await startReplay(page);
  const read = async (id: string) =>
    (await (await request.get('/api/v1/proposals/' + id)).json()) as ProposalView;
  const original = await read(run.proposal_revision_id!);
  const posts: string[] = [];
  page.on('request', (req) => {
    if (req.method() === 'POST') posts.push(req.url());
  });
  const button = (name: string) => page.getByRole('button', { name, exact: true });
  await page.getByRole('button', { name: /К замечаниям/ }).click();
  const panel = page.getByRole('form', { name: 'Исправления по замечаниям' });
  await expect(panel).toBeInViewport();
  await expect(page.getByTestId('source-text')).toContainText(
    'Если там тихий номер с окнами во двор',
  );
  await expect(panel).toContainText('Событие 4');
  await expect(button('Подтвердить разбор')).toBeDisabled();
  await button('Убрать ошибочное принятие').click();
  await expect(page.getByLabel('Факт 1: значение', { exact: true })).toHaveCount(0);
  await expect(page.getByLabel('Версия разбора')).toBeDisabled();
  await button('Отменить правку события').click();
  await button('Убрать ошибочное принятие').click();
  await button('Запросить ответ у гостя').click();
  await expect(button('Сохранить новую версию')).toBeDisabled();
  await panel
    .getByLabel('Причина исправления')
    .fill('Согласие условное. Нужен ответ отеля по обоим условиям.');
  await expect(button('Подтвердить разбор')).toBeDisabled();
  expect(posts).toHaveLength(0);
  const saved = page.waitForResponse(
    (r) => r.request().method() === 'POST' && r.url().endsWith('/revisions'),
  );
  await button('Сохранить новую версию').click();
  const response = await saved;
  expect(response.status()).toBe(201);
  const child = (await response.json()) as ProposalView;
  expect(child.parent_revision_id).toBe(original.id);
  expect(child.decision).toBeNull();
  expect(child.blocking_issues).toEqual([]);
  expect(child.snapshot).toEqual(original.snapshot);
  expect(child.body).toEqual({
    ...original.body,
    timeline: original.body.timeline.filter((e) => e.event_type !== 'alternative_accepted'),
    follow_up: { ...original.body.follow_up, action: 'ask_user', locator: null },
  });
  await expect(page.getByLabel('Версия разбора')).toHaveValue(child.id);
  await expect(page.getByText('Блокирующих ошибок нет', { exact: true })).toBeVisible();
  await expect(button('Подтвердить разбор')).toBeEnabled();
  expect(posts).toHaveLength(1);
  await page.reload();
  await expect(page.getByLabel('Версия разбора')).toHaveValue(child.id);
  await page.getByLabel('Версия разбора').selectOption(original.id);
  await expect(panel).toHaveCount(0);
  await expect(button('Подтвердить разбор')).toBeDisabled();
  expect((await read(original.id)).body).toEqual(original.body);
});

test('mobile: check the quote, keep the second issue after a partial fix and reset its draft', async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/cases/V04');
  await startReplay(page);
  const btn = (name: string) => page.getByRole('button', { name, exact: true });
  const panel = page.getByRole('form', { name: 'Исправления по замечаниям' });
  await page.getByRole('button', { name: /К замечаниям/ }).click();
  await panel.getByText('Ответ гостя', { exact: true }).click();
  await expect(panel.getByRole('blockquote')).toContainText(
    'Если там тихий номер с окнами во двор',
  );
  await btn('Убрать ошибочное принятие').click();
  await expect(panel).toContainText('Остались неисправленные замечания');
  await panel
    .getByLabel('Причина исправления')
    .fill('Сохраняю получение сообщения, убираю принятие.');
  await btn('Сохранить новую версию').click();
  await expect(panel).not.toContainText('Событие 4');
  await expect(btn('Убрать ошибочное принятие')).toHaveCount(0);
  await expect(btn('Подтвердить разбор')).toBeDisabled();
  await btn('Запросить ответ у гостя').click();
  await btn('Сбросить правки').click();
  await expect(btn('Сохранить новую версию')).toHaveCount(0);
  await expect(btn('Подтвердить разбор')).toBeDisabled();
  await expect(page.locator('body')).toHaveJSProperty('scrollWidth', 390);
});
