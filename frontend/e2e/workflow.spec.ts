import { expect, test } from '@playwright/test';
import { showRunControls, startReplay } from './helpers';
import type { CaseDetail } from '../src/api-types';

test('a delivery record alone cannot prove consent and the operator can request clarification', async ({
  page,
  request,
}) => {
  const original = (await (await request.get('/api/v1/cases/V01')).json()) as CaseDetail;
  const source = original.sources.find((s) => s.source_id === 'f9a88d5b726a4d4b')!;
  await page.goto('/cases/V01');
  await page.getByText('Обращение и источники', { exact: false }).click();
  const changed = page.waitForResponse(
    (r) => r.url().endsWith(`/sources/${source.source_id}`) && r.request().method() === 'PATCH',
  );
  await page.getByLabel(`Включить ${source.title}`, { exact: true }).uncheck();
  await changed;
  try {
    await showRunControls(page);
    await expect(page.getByLabel('Запись Replay')).toContainText('ablation');
    await startReplay(page);
    await expect(page.getByText('Не подтверждено', { exact: true })).toBeVisible();
    await expect(page.getByText('Оригинал безусловного согласия', { exact: true })).toBeVisible();
    await expect(page.getByText('Предложение модели о готовности:')).toContainText(
      'Нужны подтверждения',
    );
    const edit = page.getByRole('button', { name: 'Исправить разбор', exact: true });
    const save = page.getByRole('button', { name: 'Сохранить новую версию' });
    const approve = page.getByRole('button', { name: 'Подтвердить разбор', exact: true });
    const reason = page.getByLabel('Причина исправления', { exact: true });
    await edit.click();
    await page.getByLabel('Факт 1: значение', { exact: true }).selectOption('confirmed');
    await reason.fill('Проверяю, достаточно ли записи о получении.');
    await save.click();
    await expect(
      page.getByText('Согласие на перенос не подтверждено', { exact: true }),
    ).toBeVisible();
    await expect(approve).toBeDisabled();
    await page.reload();
    await expect(approve).toBeDisabled();
    await expect(page.getByRole('button', { name: 'Отклонить разбор' })).toBeEnabled();
    await edit.click();
    await page.getByRole('button', { name: 'Подготовить запрос уточнения' }).click();
    await reason.fill('Запрошу у клиента прямой ответ по времени выезда.');
    await save.click();
    await expect(page.getByText('Нужен прямой ответ клиента')).toBeVisible();
    await expect(approve).toBeEnabled();
  } finally {
    const current = (await (await request.get('/api/v1/cases/V01')).json()) as CaseDetail;
    const restore = await request.patch(`/api/v1/cases/V01/sources/${source.source_id}`, {
      data: { expected_case_version: current.version, included: source.included },
    });
    expect(restore.ok()).toBeTruthy();
  }
});

test('correct replay opens evidence and records a human decision', async ({ page }) => {
  await page.goto('/cases/V01');
  await startReplay(page);
  await expect(page.getByRole('heading', { name: 'Разбор обращения', exact: true })).toBeVisible();
  await page.locator('button.evidence').first().click();
  await expect(page.getByTestId('source-text').locator('mark').first()).toBeVisible();
  await page
    .getByLabel('Комментарий к решению')
    .fill('Проверил факты и исходную переписку в учебном примере.');
  await page.getByRole('button', { name: 'Подтвердить разбор', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Решение оператора', exact: true })).toBeVisible();
  await expect(
    page
      .getByRole('paragraph')
      .filter({ hasText: /^Проверил факты и исходную переписку в учебном примере\.$/ }),
  ).toBeVisible();
});

test('missing confirmation remains explicit and a blocked model response is corrected as a new revision', async ({
  page,
}) => {
  await page.goto('/cases/V04');
  const originalRun = await startReplay(page);
  await expect(
    page.getByRole('button', { name: 'Подтвердить разбор', exact: true }),
  ).toBeDisabled();
  await page.getByRole('button', { name: 'Исправить разбор', exact: true }).click();
  await page.getByLabel('Факт 1: значение', { exact: true }).selectOption('conditional');
  // The recorded V04 invents an unconditional acceptance event. Remove only that event.
  const accepts = page.locator('select[aria-label$=": тип"]');
  let removed = false;
  for (let i = 0; i < (await accepts.count()); i++) {
    if ((await accepts.nth(i).inputValue()) === 'alternative_accepted') {
      await page.getByRole('button', { name: `Удалить событие ${i + 1}`, exact: true }).click();
      removed = true;
      break;
    }
  }
  expect(removed).toBeTruthy();
  await page
    .getByRole('combobox', { name: 'Предложенное действие', exact: true })
    .selectOption('ask_user');
  await page
    .getByLabel('Причина исправления', { exact: true })
    .fill('Согласие условное. Требуется получить подтверждения вместо повторного чтения снимка.');
  await page.getByRole('button', { name: 'Сохранить новую версию', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Подтвердить разбор', exact: true })).toBeEnabled();
  await page
    .getByLabel('Комментарий к решению')
    .fill('Подтверждаю исправленный разбор с запросом недостающих доказательств.');
  await page.getByRole('button', { name: 'Подтвердить разбор', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Решение оператора', exact: true })).toBeVisible();
  await expect(page.getByText(/Обращение изменилось после начала комментария/)).toHaveCount(0);
  await page.locator('button.evidence').first().click();
  await expect(page.getByTestId('source-text')).toBeVisible();
  await page.getByLabel('Версия разбора').selectOption(originalRun.proposal_revision_id!);
  await expect(page.getByText('Открыта версия из истории')).toBeVisible();
  await expect(page.getByTestId('source-text')).toHaveCount(0);
  await expect(
    page.getByRole('button', { name: 'Подтвердить разбор', exact: true }),
  ).toBeDisabled();
});

test('operator can reject with a reason and mobile retains selected evidence', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/cases/V06');
  await startReplay(page);
  await page.locator('button.evidence').first().click();
  await expect(page.getByTestId('source-text')).toBeVisible();
  await page.getByRole('button', { name: 'Разбор', exact: true }).click();
  await page
    .getByLabel('Комментарий к решению')
    .fill('Недостаточно подтверждений для содержательного принятия разбора.');
  await page.getByRole('button', { name: 'Отклонить разбор', exact: true }).click();
  await expect(
    page
      .getByRole('paragraph')
      .filter({ hasText: /^Недостаточно подтверждений для содержательного принятия разбора\.$/ }),
  ).toBeVisible();
  await expect(page.locator('body')).toHaveJSProperty('scrollWidth', 390);
});

test('a notice cannot date the cancellation until the operator cites the supplier operation', async ({
  page,
}) => {
  await page.goto('/cases/V05');
  await startReplay(page);
  const edit = page.getByRole('button', { name: 'Исправить разбор', exact: true });
  const when = page.getByLabel('Событие 2: время', { exact: true });
  const source = page.getByLabel('Событие 2 · доказательство 1 · источник', { exact: true });
  const fragment = page.getByLabel('Событие 2 · доказательство 1 · фрагмент 1', { exact: true });
  const reason = page.getByLabel('Причина исправления', { exact: true });
  const save = page.getByRole('button', { name: 'Сохранить новую версию' });
  const approve = page.getByRole('button', { name: 'Подтвердить разбор', exact: true });
  const warning = page.getByText('Время отмены не подтверждено', { exact: true });
  await expect(approve).toBeEnabled();
  await edit.click();
  const operation = {
    time: await when.inputValue(),
    source: await source.inputValue(),
    quote: await fragment.inputValue(),
  };
  const sent = '2026-10-05T15:05:00+03:00';
  await when.fill(sent);
  await source.selectOption('8d8725ea313142f0');
  await fragment.fill('Уведомление отправлено клиенту: ' + sent);
  await reason.fill('Проверка ошибочной подстановки времени отправки уведомления.');
  await save.click();
  await expect(warning).toBeVisible();
  const cancellation = page.locator('.timeline li').nth(1);
  await expect(cancellation).toContainText('Уведомление об отмене');
  await expect(approve).toBeDisabled();
  await expect(page.getByRole('button', { name: 'Отклонить разбор' })).toBeEnabled();
  await page.reload();
  await expect(warning).toBeVisible();
  await expect(approve).toBeDisabled();
  await edit.click();
  const created = '2026-10-05T15:00:00+03:00';
  await when.fill(created);
  await fragment.fill('Документ сформирован: ' + created);
  await reason.fill('Проверяю дату формирования документа отдельно от отправки.');
  await save.click();
  await expect(cancellation).toContainText('Сформирован документ');
  await expect(cancellation).toContainText('Время формирования документа не подтверждает');
  await expect(approve).toBeDisabled();
  await edit.click();
  await when.fill(operation.time);
  await source.selectOption(operation.source);
  await fragment.fill(operation.quote);
  await reason.fill('Время отмены сверено с журналом поставщика.');
  await save.click();
  await expect(approve).toBeEnabled();
  await expect(warning).toHaveCount(0);
});

test('a submitted refund needs a separate bank posting before approval', async ({
  page,
  request,
}) => {
  const url = '/api/v1/cases/V03';
  const original = (await (await request.get(url)).json()) as CaseDetail;
  const bank = original.sources.find((s) => s.source_id === '649b9972ad454b5e')!;
  await page.goto('/cases/V03');
  const catalog = page.getByText('Обращение и источники', { exact: false });
  await catalog.click();
  const selected = page.getByLabel(`Включить ${bank.title}`, { exact: true });
  const approve = page.getByRole('button', { name: 'Подтвердить разбор', exact: true });
  const edit = page.getByRole('button', { name: 'Исправить разбор', exact: true });
  const value = page.getByLabel('Факт 1: значение', { exact: true });
  const reason = page.getByLabel('Причина исправления', { exact: true });
  const save = page.getByRole('button', { name: 'Сохранить новую версию' });
  const warning = page.getByText('Зачисление возврата не подтверждено', { exact: true });
  try {
    await selected.uncheck();
    await showRunControls(page);
    await expect(page.getByLabel('Запись Replay')).toContainText('ablation');
    await startReplay(page);
    await expect(page.getByText('Нужна выписка о зачислении')).toBeVisible();
    await edit.click();
    await value.selectOption('refund_settled');
    await expect(page.getByText('В хронологии есть только запрос на возврат')).toBeVisible();
    await reason.fill('Проверка ошибочного вывода по return.submit.');
    await save.click();
    await expect(warning).toBeVisible();
    await expect(approve).toBeDisabled();
    await page.reload();
    await expect(warning).toBeVisible();
    await expect(approve).toBeDisabled();
    await expect(page.getByRole('button', { name: 'Отклонить разбор' })).toBeEnabled();
    await edit.click();
    await value.selectOption('refund_pending');
    await reason.fill('Запрос направлен в банк. Ожидаем выписку.');
    await save.click();
    await expect(approve).toBeEnabled();
    await expect(warning).toHaveCount(0);
    await catalog.click();
    await selected.check();
    await showRunControls(page);
    await expect(page.getByLabel('Запись Replay')).toContainText('full');
    await startReplay(page);
    await expect(page.locator('.fact-value')).toHaveText('Возврат зачислен');
    await expect(page.locator('.timeline li').last()).toContainText('2026-07-06T17:42:00+03:00');
    await expect(approve).toBeEnabled();
  } finally {
    const current = (await (await request.get(url)).json()) as CaseDetail;
    if (current.sources.find((s) => s.source_id === bank.source_id)?.included !== bank.included) {
      const restored = await request.patch(`${url}/sources/${bank.source_id}`, {
        data: {
          expected_case_version: current.version,
          included: bank.included,
        },
      });
      expect(restored.ok()).toBeTruthy();
    }
  }
});

test('release-only evidence blocks a false refund until the operator corrects it', async ({
  page,
}) => {
  await page.goto('/cases/V06');
  await startReplay(page);
  const edit = page.getByRole('button', { name: 'Исправить разбор', exact: true });
  const value = page.getByLabel('Факт 1: значение', { exact: true });
  const reason = page.getByLabel('Причина исправления', { exact: true });
  const save = page.getByRole('button', { name: 'Сохранить новую версию' });
  const approve = page.getByRole('button', { name: 'Подтвердить разбор', exact: true });
  await edit.click();
  await value.selectOption('refund_settled');
  await expect(page.getByText('В хронологии есть снятие резерва, но нет зачисления')).toBeVisible();
  await reason.fill('Проверка ошибочного вывода по журналу.');
  await save.click();
  await expect(page.getByText('Зачисление возврата не подтверждено')).toBeVisible();
  await expect(approve).toBeDisabled();
  await expect(page.getByRole('button', { name: 'Отклонить разбор' })).toBeEnabled();
  await page.reload();
  await expect(approve).toBeDisabled();
  await edit.click();
  await value.selectOption('authorization_release');
  await reason.fill('В журнале снят резерв без списания.');
  await save.click();
  await expect(approve).toBeEnabled();
  await expect(page.getByText('Зачисление возврата не подтверждено')).toHaveCount(0);
});
