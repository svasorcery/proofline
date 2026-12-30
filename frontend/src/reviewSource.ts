import type { AnalysisInput, Evidence, SnapshotSource, SpanView } from './api-types';
import type { ReaderDocument } from './SourceReader';

type Selected = SnapshotSource & { text: string; version_id: string; text_sha256: string };

function selected(source: SnapshotSource): source is Selected {
  return source.included && !!source.text && !!source.version_id && !!source.text_sha256;
}

// Navigation only. Saving a revision still resolves the evidence on the server.
function highlight(source: Selected, fragment: string): SpanView {
  const offset = source.text.indexOf(fragment);
  const start = Array.from(source.text.slice(0, offset)).length;
  return {
    source_id: source.source_id,
    source_version_id: source.version_id,
    source_sha256: source.text_sha256,
    start_cp: start,
    end_cp: start + Array.from(fragment).length,
    fragment,
    path: [],
  };
}

export function evidenceSource(snapshot: AnalysisInput, item: Evidence) {
  const doc = snapshot.catalog.find((s) => s.source_id === item.source_id);
  if (!doc || doc.case_id !== snapshot.case_id || !selected(doc) || !item.fragments.length)
    return null;
  const { text } = doc;
  for (const fragment of item.fragments) {
    const start = text.indexOf(fragment);
    if (!fragment || start < 0 || start !== text.lastIndexOf(fragment)) return null;
  }
  return doc;
}

export function evidenceFocus(snapshot: AnalysisInput, item: Evidence, fragment: string) {
  const source = evidenceSource(snapshot, item);
  if (!source || !item.fragments.includes(fragment)) return null;
  return { source, quote: highlight(source, fragment) };
}

function documentForReview(
  source: Selected,
  line: string,
  title: string,
  reviewNote: string,
): ReaderDocument {
  const focus = highlight(source, line);
  return {
    source_id: source.source_id,
    version_id: source.version_id,
    text_sha256: source.text_sha256,
    text: source.text,
    title,
    origin: 'snapshot',
    spans: [focus],
    focus,
    reviewNote,
  };
}

// Follow the literal reference between selected documents. Titles, list order and
// case numbers are not sufficient to identify a delivery log or a cancellation notice.
export function reviewSource(snapshot: AnalysisInput): ReaderDocument | null {
  const sources = snapshot.catalog.filter(selected).filter((s) => s.case_id === snapshot.case_id);
  const logs = sources.filter((s) => s.kind === 'provider_log');
  const documents = sources.filter((s) => s.kind === 'document');
  const candidates: ReaderDocument[] = [];
  if (snapshot.requested_fact_keys.includes('alternative_acceptance')) {
    for (const log of logs) {
      const lines = log.text
        .split('\n')
        .filter((line) =>
          /^\S+ — почтовый шлюз принял ответ клиента в этой переписке\.$/.test(line),
        );
      if (
        lines.length !== 1 ||
        !documents.some((doc) =>
          doc.text.split('\n').includes('Квитанция переписки: ' + log.locator + '.'),
        )
      )
        continue;
      candidates.push(
        documentForReview(
          log,
          lines[0]!,
          'Журнал доставки',
          'Журнал показывает, когда поставщик получил ответ. Согласие на перенос проверьте в письме клиента.',
        ),
      );
    }
  }
  if (snapshot.requested_fact_keys.includes('withdrawal_timing')) {
    const mobile = documents.filter((doc) =>
      /^(?:Входящее обращение клиента\n)?На устройстве нажали (?:«Отправить»|"Отправить"):\s*\S+\nКарточка создана в поддержке:\s*\S+(?:\n|$)/i.test(
        doc.text,
      ),
    );
    if (mobile.length === 1) {
      const rule = 'Событие создания регистрируется при приёме формы поддержкой.';
      for (const doc of documents) {
        if (
          doc === mobile[0] ||
          !doc.text.includes('канал — мобильное приложение.') ||
          !doc.text.includes(rule) ||
          doc.text.indexOf(rule) !== doc.text.lastIndexOf(rule)
        )
          continue;
        candidates.push(
          documentForReview(
            doc,
            rule,
            'Протокол формы',
            'Создание карточки отмечает приём формы. Отправку формы и доставку исходного письма проверяйте отдельно.',
          ),
        );
      }
    }
    for (const doc of documents) {
      const lines = doc.text.split('\n');
      if (lines[0] !== 'Уведомление поставщика по бронированию') continue;
      const sent = lines.filter((line) => /^Уведомление отправлено клиенту: \S+$/.test(line));
      if (
        sent.length !== 1 ||
        !logs.some((log) =>
          lines.some((line) => line.endsWith('находятся в журнале ' + log.locator + '.')),
        )
      )
        continue;
      candidates.push(
        documentForReview(
          doc,
          sent[0]!,
          'Уведомление поставщика',
          'Выделено время отправки уведомления. Дату отмены проверьте по операции в журнале поставщика.',
        ),
      );
    }
  }
  return candidates.length === 1 ? candidates[0]! : null;
}
