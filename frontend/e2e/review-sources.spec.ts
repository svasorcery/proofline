import { expect, test } from '@playwright/test';
import type { ProposalView } from '../src/api-types';
import { startReplay } from './helpers';

const checks = [
  {
    id: 'V01',
    title: 'Журнал доставки',
    line: '2026-08-14T09:36:00+03:00 — почтовый шлюз принял ответ клиента в этой переписке.',
    basis: 'Подтверждаю перенос на выезд',
    reminder: 'Согласие',
  },
  {
    id: 'V05',
    title: 'Уведомление поставщика',
    line: 'Уведомление отправлено клиенту: 2026-10-05T15:05:00+03:00',
    basis: '2026-10-04T10:00:00+03:00',
    reminder: 'отмены',
  },
];
for (const { id, title, line, basis, reminder } of checks) {
  test(
    id + ' opens the linked review document from the snapshot without a new request',
    async ({ page, request }) => {
      await page.setViewportSize({ width: 1366, height: 768 });
      await page.goto('/cases/' + id);
      const run = await startReplay(page);
      const proposal = (await (
        await request.get('/api/v1/proposals/' + run.proposal_revision_id)
      ).json()) as ProposalView;
      const source = proposal.snapshot.catalog.find((s) => s.text?.includes(line))!;
      expect(
        proposal.latest_validation?.resolved_spans.some((s) => s.source_id === source.source_id),
      ).toBe(false);
      const hint = page.getByRole('region', { name: 'Что проверить' });
      const shortcut = hint.getByRole('button', { name: new RegExp(title, 'i') });
      const reader = page.getByRole('complementary', { name: 'Источник' });
      const calls: string[] = [];
      page.on('request', (req) => {
        if (req.url().includes('/api/')) calls.push(req.url());
      });
      await expect(shortcut).toBeInViewport({ ratio: 1 });
      await shortcut.click();
      await expect(reader.getByRole('heading', { name: title, exact: true })).toBeInViewport();
      await expect(reader.getByText('Снимок из выбранного разбора')).toBeVisible();
      await expect(reader.getByTestId('source-text')).toHaveText(source.text!);
      const mark = reader.locator('mark[data-focused=true]');
      await expect(mark).toHaveText(line);
      await expect(mark).toBeInViewport({ ratio: 1 });
      await expect(reader).toContainText(reminder);
      await expect(page.locator('.input-section')).not.toHaveAttribute('open');
      await expect(page.getByLabel('Версия разбора')).toHaveValue(proposal.id);
      await reader.getByText('Версия источника и SHA256').click();
      await expect(reader).toContainText(source.version_id!);
      await expect(reader).toContainText(source.text_sha256!);
      await page.locator('button.evidence').filter({ hasText: basis }).first().click();
      await expect(reader.getByTestId('source-text')).toContainText(basis);
      await expect(reader.getByRole('heading', { name: title, exact: true })).toHaveCount(0);
      await page.setViewportSize({ width: 375, height: 844 });
      await page.evaluate(() => window.scrollTo(0, 0));
      await shortcut.click();
      await expect(mark).toBeInViewport({ ratio: 1 });
      await expect(page.locator('body')).toHaveJSProperty('scrollWidth', 375);
      await page.getByRole('button', { name: 'Разбор', exact: true }).click();
      await expect(shortcut).toBeFocused();
      await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0);
      expect(calls).toEqual([]);
    },
  );
}
