import { expect, test } from '@playwright/test';
import type { Page } from '@playwright/test';

async function openRefund(page: Page) {
  await page.goto('/cases/V03');
  await expect(page.getByRole('region', { name: 'Что проверить' })).toBeVisible();
}

test('clicking the submitted refund leaves both the page and the clicked row in place', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await openRefund(page);
  await page.getByRole('button', { name: /К доказательствам/ }).click();
  const ledger = page.getByRole('button', { name: /return\.submit/ }).first();
  const bank = page.getByRole('button', { name: /Дата проводки/ }).first();
  await expect(ledger).toBeInViewport();
  const top = await page.evaluate(() => window.scrollY);
  for (const item of [ledger, bank, ledger]) {
    const rect = await item.boundingBox();
    expect(rect).not.toBeNull();
    await item.click();
    await page.evaluate(
      () => new Promise<void>((r) => requestAnimationFrame(() => requestAnimationFrame(() => r()))),
    );
    expect(await page.evaluate(() => window.scrollY)).toBe(top);
    expect((await item.boundingBox())!.y).toBe(rect!.y);
    await expect(item).toHaveAttribute('aria-pressed', 'true');
    const pair = page.getByRole('complementary', { name: 'Сверка возврата' });
    await expect(pair.getByRole('heading', { name: 'Платёжный журнал' })).toBeInViewport();
    await expect(pair.getByRole('heading', { name: 'Банковская выписка' })).toBeInViewport();
    await expect(pair.locator('mark[data-focused=true]')).toHaveCount(1);
    await expect(pair.locator('mark[data-focused=true]')).toContainText(
      item === ledger ? 'return.submit' : 'Дата проводки',
    );
  }
});

for (const width of [1366, 390]) {
  test(
    'compare the two frozen sources without losing position at ' + width + 'px',
    async ({ page }) => {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 768 });
      await openRefund(page);
      const trigger = page.getByRole('button', { name: 'Сверить документы' });
      const pos = await page.evaluate(() => window.scrollY);
      await trigger.click();
      const modal = page.getByRole('dialog', { name: 'Сверка возврата' });
      await expect(modal).toBeVisible();
      await expect(modal.getByRole('heading', { name: 'Платёжный журнал' })).toBeInViewport();
      await expect(modal.getByRole('heading', { name: 'Банковская выписка' })).toBeInViewport();
      await expect(modal.getByText('189a5d15e84a4adb', { exact: true })).toHaveCount(2);
      await expect(modal.getByText('Трассы совпадают', { exact: true })).toBeVisible();
      await expect(modal.locator('mark').filter({ hasText: 'return.submit' })).toBeInViewport();
      await expect(modal.locator('mark').filter({ hasText: 'Дата проводки' })).toBeInViewport();
      await expect(
        modal.locator('mark').filter({ hasText: 'Кредитование карты' }),
      ).toBeInViewport();
      expect(await modal.evaluate((e) => e.scrollWidth <= e.clientWidth)).toBeTruthy();
      await page.keyboard.press('Escape');
      await expect(modal).toHaveCount(0);
      expect(await page.evaluate(() => window.scrollY)).toBe(pos);
      await expect(trigger).toBeFocused();
      if (width === 390) {
        const citation = page.getByRole('button', { name: /Дата проводки/ }).first();
        await citation.scrollIntoViewIfNeeded();
        const before = await page.evaluate(() => window.scrollY);
        await citation.click();
        await expect(modal).toBeVisible();
        await modal.getByRole('button', { name: 'Вернуться к разбору' }).click();
        await expect(citation).toBeInViewport();
        expect(await page.evaluate(() => window.scrollY)).toBe(before);
      }
    },
  );
}
