import { expect, test } from '@playwright/test';
import { startReplay } from './helpers';

const rows = [
  ['V01', 11, 6],
  ['V02', 8, 5],
  ['V03', 14, 8],
  ['V04', 10, 6],
  ['V05', 7, 3],
  ['V06', 6, 4],
] as const;

for (const [id, bindings, unique] of rows) {
  test(`${id} keeps every evidence binding but shows each verified quote once`, async ({
    page,
  }) => {
    await page.goto('/cases/' + id);
    await startReplay(page);
    const cards = page.locator('button.evidence');
    const links = page.locator('button.evidence-ref');
    await expect(cards).toHaveCount(unique);
    await expect(links).toHaveCount(bindings - unique);
    if (id === 'V03') {
      const settlement = page.locator('.timeline li').last();
      await expect(settlement.locator('.evidence-ref-source')).toHaveText([
        'Платёжный журнал',
        'Банковская выписка',
      ]);
      await expect(settlement.locator('button.evidence-ref')).toHaveCount(5);
    }
    expect(
      await cards.evaluateAll((els) => els.map((e) => Number(e.getAttribute('data-citation')))),
    ).toEqual(Array.from({ length: unique }, (_, i) => i + 1));
    const writes: string[] = [];
    page.on('request', (req) => {
      if (req.method() !== 'GET') writes.push(req.url());
    });
    for (const link of await links.all()) {
      const number = Number(await link.getAttribute('data-citation'));
      const original = cards.nth(number - 1);
      const full = original.locator('.evidence-quote');
      await expect(link).toHaveAttribute(
        'aria-describedby',
        (await full.getAttribute('id')) as string,
      );
      const fragment = (await full.textContent())!.slice(1, -1);
      await link.scrollIntoViewIfNeeded();
      const y = await page.evaluate(() => window.scrollY);
      await link.click();
      await expect(link).toHaveAttribute('aria-pressed', 'true');
      await expect(original).toHaveAttribute('aria-pressed', 'true');
      const highlighted = page.locator('aside mark[data-focused=true]');
      await expect(highlighted.first()).toBeVisible();
      expect((await highlighted.allTextContents()).join('')).toEqual(fragment);
      expect(await page.evaluate(() => window.scrollY)).toBe(y);
    }
    expect(writes).toEqual([]);
  });
}

test('return from a compact reference to its timeline row on a narrow screen', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/cases/V01');
  await startReplay(page);
  const link = page.locator('.timeline button.evidence-ref').last();
  await link.scrollIntoViewIfNeeded();
  const top = await page.evaluate(() => window.scrollY);
  await link.click();
  await expect(page.locator('aside mark[data-focused=true]').first()).toBeVisible();
  await page.getByRole('button', { name: 'Разбор', exact: true }).click();
  await expect(link).toBeFocused();
  await expect(link).toBeInViewport();
  expect(await page.evaluate(() => window.scrollY)).toBe(top);
  await expect(page.locator('body')).toHaveJSProperty('scrollWidth', 390);
});
