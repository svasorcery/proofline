import { useRef } from 'react';
import type { ProposalView, SnapshotSource, SpanView } from './api-types';
import { matchesSpan } from './evidence';
import { SourceText, type ReaderDocument } from './SourceReader';
import { JsonDetails } from './shared';
import './refund-comparison.css';

export function deliveryIssue(p: ProposalView) {
  return p.blocking_issues.find(
    (i) => i.code === 'withdrawal_message_mismatch' || i.code === 'withdrawal_message_unverified',
  );
}

interface MailDocument extends ReaderDocument {
  messageId: string | null;
}

function mailDocument(source: SnapshotSource, spans: SpanView[]): MailDocument | null {
  if (!source.included || !source.text || !source.version_id || !source.text_sha256) return null;
  const bound = {
    source_id: source.source_id,
    version_id: source.version_id,
    text_sha256: source.text_sha256,
    text: source.text,
  };
  const points = Array.from(source.text);
  const related = spans.filter((s) => s.source_id === source.source_id);
  if (!related.length || !related.every((s) => matchesSpan(bound, points, s))) return null;
  const headers = source.text.split('\n').filter((line) => /^Message-ID[ \t]*:/i.test(line));
  const header = headers.length === 1 ? headers[0] : undefined;
  const messageId = header?.split(/:(.*)/s)[1]?.trim() || null;
  return {
    ...bound,
    title: source.title,
    origin: 'snapshot',
    spans: related,
    messageId,
    focus: header ? related.find((s) => s.fragment.includes(header)) : undefined,
  };
}

// Only show this shortcut for one unambiguous pair from the selected revision.
// The server alone determines whether the evidence is sufficient for review.
export function deliveryPair(p: ProposalView) {
  const check = p.latest_validation;
  if (
    !check ||
    check.proposal_revision_id !== p.id ||
    !p.body.facts.some((f) => f.key === 'withdrawal_timing')
  )
    return null;
  const spans = check.resolved_spans.filter((s) => {
    const [group, i] = s.path;
    if (typeof i !== 'number') return false;
    return (
      (group === 'facts' && p.body.facts[i]?.key === 'withdrawal_timing') ||
      (group === 'timeline' && p.body.timeline[i]?.event_type === 'customer_withdrawal')
    );
  });
  const letters: MailDocument[] = [],
    receipts: MailDocument[] = [];
  for (const s of p.snapshot.catalog) {
    const doc = mailDocument(s, spans);
    if (!doc) continue;
    if (
      (s.kind === 'document' || s.kind === 'guest_message') &&
      /^(?:Date|Отправлено клиентом)[ \t]*:/im.test(doc.text)
    )
      letters.push(doc);
    if (
      (s.kind === 'document' || s.kind === 'provider_log') &&
      /^(?:Received by supplier|Получено поставщиком|Доставлено поставщику)[ \t]*:/im.test(doc.text)
    )
      receipts.push(doc);
  }
  if (letters.length !== 1 || receipts.length !== 1 || letters[0] === receipts[0]) return null;
  return { letter: letters[0]!, receipt: receipts[0]! };
}

export function DeliveryComparison({ proposal }: { proposal: ProposalView }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const pair = deliveryPair(proposal);
  if (!pair) return null;
  const { letter, receipt } = pair;
  const issue = deliveryIssue(proposal);
  const matched = !issue && !!letter.messageId && letter.messageId === receipt.messageId;
  const metadata = (doc: MailDocument) => ({
    source_id: doc.source_id,
    version_id: doc.version_id,
    text_sha256: doc.text_sha256,
  });
  return (
    <>
      <button type="button" aria-haspopup="dialog" onClick={() => dialog.current?.showModal()}>
        Сверить письмо и квитанцию
      </button>
      <dialog ref={dialog} className="refund-dialog delivery-dialog" aria-label="Сверка доставки">
        <div className="refund-head">
          <div>
            <p className="eyebrow">Снимок из выбранного разбора</p>
            <h2>Сверка доставки</h2>
          </div>
          <button className="secondary" type="button" onClick={() => dialog.current?.close()}>
            Вернуться к разбору
          </button>
        </div>
        <div className={'trace-result' + (matched ? '' : ' trace-conflict')}>
          <strong>
            {matched
              ? 'Message-ID совпадают'
              : issue?.code === 'withdrawal_message_mismatch'
                ? 'Message-ID различаются'
                : 'Связь с письмом не подтверждена'}
          </strong>
          <span>
            {matched
              ? 'Сверьте текст отказа, адресата и время получения.'
              : (issue?.message ?? 'Запросите квитанцию к исходному письму об отказе.')}
          </span>
        </div>
        <div className="refund-papers">
          {[letter, receipt].map((doc, i) => (
            <section key={doc.source_id} className="refund-document" aria-label={doc.title}>
              <div className="refund-document-title">
                <h3>{i === 0 ? 'Оригинал письма' : 'Квитанция доставки'}</h3>
                <span className="refund-trace">
                  Message-ID <code>{doc.messageId ?? 'не установлен'}</code>
                </span>
              </div>
              <SourceText document={doc} />
            </section>
          ))}
        </div>
        <JsonDetails
          title="Версии источников и SHA256"
          value={{ Письмо: metadata(letter), Квитанция: metadata(receipt) }}
        />
      </dialog>
    </>
  );
}
