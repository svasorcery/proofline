import { useLayoutEffect, useRef } from 'react';
import type { SpanView } from './api-types';
import type { RefundDocument, RefundPair } from './refundEvidence';
import { SourceText } from './SourceReader';
import { JsonDetails } from './shared';
import './refund-comparison.css';

interface ComparisonProps {
  pair: RefundPair;
  focus?: SpanView;
}

function DocumentPane({
  doc,
  focus,
  ledger,
}: {
  doc: RefundDocument;
  focus?: SpanView;
  ledger: boolean;
}) {
  const selected = doc.spans.find((span) => span === focus);
  return (
    <section className="refund-document" data-active={!!selected} aria-label={doc.title}>
      <div className="refund-document-title">
        <svg
          width="19"
          height="19"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.7"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          {ledger ? (
            <>
              <rect x="3" y="3" width="18" height="18" rx="2" />
              <path d="M3 9h18M3 15h18M9 9v12" />
            </>
          ) : (
            <>
              <path d="M3 9h18L12 3 3 9ZM5 18h14M3 21h18M6 9v9m6-9v9m6-9v9" />
            </>
          )}
        </svg>
        <h3>{doc.title}</h3>
        <span className="refund-trace">
          Трасса <code>{doc.trace}</code>
        </span>
      </div>
      <SourceText document={{ ...doc, focus: selected }} anchor={doc.operation} />
    </section>
  );
}

function Comparison({
  pair,
  focus,
  expanded,
  onToggle,
}: ComparisonProps & { expanded: boolean; onToggle: () => void }) {
  const same = pair.ledger.trace === pair.statement.trace;
  const metadata = (doc: RefundDocument) => ({
    source_id: doc.source_id,
    version_id: doc.version_id,
    text_sha256: doc.text_sha256,
  });
  return (
    <>
      <div className="refund-head">
        <div>
          <p className="eyebrow">Снимок из выбранного разбора</p>
          <h2>Сверка возврата</h2>
        </div>
        <button className="secondary" type="button" onClick={onToggle}>
          {expanded ? 'Вернуться к разбору' : 'Развернуть'}
          {!expanded && (
            <svg
              aria-hidden="true"
              width="16"
              height="16"
              viewBox="0 0 16 16"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.6"
            >
              <path d="M2 6V2h4M10 2h4v4M2 10v4h4m4 0h4v-4" />
            </svg>
          )}
        </button>
      </div>
      <div
        className={
          'trace-result' +
          (same && !pair.bookingIssue && !pair.postingIssue ? '' : ' trace-conflict')
        }
      >
        <strong>
          {pair.bookingIssue
            ? 'Связь зачисления с бронью не подтверждена'
            : pair.postingIssue
              ? 'Время зачисления в разборе не совпадает со справкой'
              : same
                ? 'Трассы совпадают'
                : 'Трассы различаются'}
        </strong>
        <span>
          {pair.bookingIssue ??
            pair.postingIssue ??
            (same
              ? 'Сверьте дату проводки и подтверждение зачисления.'
              : 'Проверьте, относятся ли документы к одной операции.')}
        </span>
      </div>
      <div className="refund-papers">
        <DocumentPane doc={pair.ledger} focus={focus} ledger />
        <DocumentPane doc={pair.statement} focus={focus} ledger={false} />
      </div>
      <JsonDetails
        title="Версии источников и SHA256"
        value={{
          'Платёжный журнал': metadata(pair.ledger),
          [pair.statement.title]: metadata(pair.statement),
        }}
      />
    </>
  );
}

export function RefundReader(props: ComparisonProps & { onExpand: () => void }) {
  return (
    <aside className="reader refund-reader" aria-label="Сверка возврата">
      <Comparison
        pair={props.pair}
        focus={props.focus}
        expanded={false}
        onToggle={props.onExpand}
      />
    </aside>
  );
}

export function RefundDialog(props: ComparisonProps & { onDismiss: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog
      className="refund-dialog"
      ref={ref}
      aria-label="Сверка возврата"
      onCancel={(e) => {
        e.preventDefault();
        props.onDismiss();
      }}
    >
      <Comparison pair={props.pair} focus={props.focus} expanded onToggle={props.onDismiss} />
    </dialog>
  );
}
