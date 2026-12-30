import { describe, expect, it } from 'vitest';
import type { AnalysisInput, SnapshotSource } from './api-types';
import { highlightSegments } from './evidence';
import { reviewSource } from './reviewSource';

it('links the mobile protocol to a single selected form and highlights the receipt definition', () => {
  const app = source(
    'mobile',
    'document',
    'На устройстве нажали «Отправить»: 2026-03-19T13:02:46Z\nКарточка создана в поддержке: 2026-03-19T13:03:00Z\nЧто с заявкой?',
  );
  const rule = 'Событие создания регистрируется при приёме формы поддержкой.';
  const protocol = source(
    'protocol',
    'document',
    'Используемый канал — мобильное приложение. ' + rule,
  );
  expect(reviewSource(snapshot(app, protocol))?.focus?.fragment).toBe(rule);
  expect(reviewSource(snapshot(app, { ...protocol, included: false }))).toBeNull();
  expect(reviewSource(snapshot(protocol))).toBeNull();
});

const delivered =
  '2026-08-14T09:36:00+03:00 — почтовый шлюз принял ответ клиента в этой переписке.';
const sent = 'Уведомление отправлено клиенту: 2026-10-05T15:05:00+03:00';
const source = (id: string, kind: SnapshotSource['kind'], text: string): SnapshotSource => ({
  case_id: 'other',
  source_id: id,
  kind,
  title: 'Запись обращения',
  locator: 'record-' + id,
  position: 0,
  trust: 'synthetic',
  included: true,
  version_id: 'version-' + id,
  text_sha256: 'hash-' + id,
  text,
});
const log = source('log', 'provider_log', '📨\n' + delivered + '\nТекст сообщения не хранится.');
const letter = source(
  'offer',
  'document',
  'Письмо поставщика клиенту\nКвитанция переписки: record-log.',
);
const notice = source(
  'notice',
  'document',
  'Уведомление поставщика по бронированию\nДокумент сформирован: 2026-10-05T15:00:00+03:00\n' +
    sent +
    '\nДанные операции находятся в журнале record-cancel.',
);
const operation = source(
  'cancel',
  'provider_log',
  '2026-10-04T10:00:00+03:00 | операция поставщика | бронирование снято с исполнения',
);
function snapshot(...catalog: SnapshotSource[]): AnalysisInput {
  return {
    case_id: 'other',
    requested_fact_keys: ['alternative_acceptance', 'withdrawal_timing'],
    user_text: 'Проверьте документы',
    catalog,
    money: null,
    context: {},
  };
}
describe('reviewSource', () => {
  it.each([
    { target: log, related: letter, text: delivered, name: 'Журнал доставки' },
    { target: notice, related: operation, text: sent, name: 'Уведомление поставщика' },
  ])(
    'opens $name by its literal link in the selected snapshot',
    ({ target, related, text, name }) => {
      const other = source('other-doc', 'document', 'Справочная карточка уведомлений');
      const input = snapshot(other, related, target);
      const before = structuredClone(input);
      const doc = reviewSource(input)!;
      expect(doc).toMatchObject({
        title: name,
        origin: 'snapshot',
        text: target.text,
        source_id: target.source_id,
        version_id: target.version_id,
        text_sha256: target.text_sha256,
      });
      expect(
        highlightSegments(doc, doc.spans)
          .filter((s) => s.highlighted)
          .map((s) => s.text),
      ).toEqual([text]);
      expect(input).toEqual(before);
      expect(reviewSource(snapshot({ ...target, included: false }, related))).toBeNull();
      expect(reviewSource(snapshot({ ...target, version_id: null }, related))).toBeNull();
      expect(reviewSource(snapshot({ ...target, text_sha256: null }, related))).toBeNull();
      expect(reviewSource(snapshot({ ...target, case_id: 'foreign' }, related))).toBeNull();
      expect(reviewSource(snapshot(target, { ...related, included: false }))).toBeNull();
      expect(reviewSource(snapshot(target, { ...related, text: null }))).toBeNull();
      expect(
        reviewSource(snapshot({ ...target, text: target.text + '\n' + text }, related)),
      ).toBeNull();
      expect(reviewSource({ ...input, requested_fact_keys: ['payment_outcome'] })).toBeNull();
    },
  );
  it('does not use a partial locator match or resolve ambiguity by document order', () => {
    expect(reviewSource(snapshot({ ...log, locator: 'record-lo' }, letter))).toBeNull();
    expect(reviewSource(snapshot(notice, { ...operation, locator: 'record-can' }))).toBeNull();
    const duplicate = source('second', 'document', notice.text!);
    expect(reviewSource(snapshot(notice, operation, duplicate))).toBeNull();
    const log2 = source('copy', 'provider_log', delivered);
    const other = source('another', 'document', 'Квитанция переписки: record-copy.');
    expect(reviewSource(snapshot(log, letter, other, log2))).toBeNull();
  });
});
