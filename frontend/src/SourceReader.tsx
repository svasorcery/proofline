import { useLayoutEffect, useRef } from 'react';
import type { SpanView } from './api-types';
import { highlightSegments } from './evidence';
import { JsonDetails } from './shared';

export interface ReaderDocument {
  source_id: string;
  version_id: string;
  text_sha256: string;
  text: string;
  title: string;
  origin: 'snapshot' | 'current';
  reviewNote?: string;
  spans: SpanView[];
  focus?: SpanView;
}

export function SourceText({
  document: doc,
  anchor,
}: {
  document: ReaderDocument;
  anchor?: SpanView;
}) {
  const pane = useRef<HTMLDivElement>(null);
  const spans = doc.spans.filter(
    (s) => s.source_id === doc.source_id && s.source_version_id === doc.version_id,
  );
  const segments = highlightSegments(doc, spans);
  const target = doc.focus ?? anchor;
  const previous = useRef<string | null>(null);
  useLayoutEffect(() => {
    const box = pane.current;
    if (!box) return;
    // Keep the other document where the operator left it when focus changes sides.
    const version = JSON.stringify([doc.source_id, doc.version_id]);
    if (previous.current === version && anchor && !doc.focus) return;
    previous.current = version;
    const mark = box.querySelector('[data-anchor="true"]');
    if (!mark) {
      box.scrollTop = 0;
      return;
    }
    // Only the text viewport may move. scrollIntoView would also move the page.
    const bounds = box.getBoundingClientRect();
    const rect = mark.getBoundingClientRect();
    if (rect.top < bounds.top || rect.bottom > bounds.bottom) {
      box.scrollTop += rect.top - bounds.top - Math.max(0, (box.clientHeight - rect.height) / 2);
    }
  }, [doc.source_id, doc.version_id, doc.focus, anchor, target]);
  return (
    <div
      className="source-text"
      ref={pane}
      data-testid="source-text"
      tabIndex={0}
      role="region"
      aria-label={`Текст · ${doc.title}`}
    >
      {segments.map((segment, i) =>
        segment.highlighted ? (
          <mark
            key={i}
            data-anchor={segment.spanIndexes.some((n) => spans[n] === target)}
            data-focused={segment.spanIndexes.some((n) => spans[n] === doc.focus)}
          >
            {segment.text}
          </mark>
        ) : (
          <span key={i}>{segment.text}</span>
        ),
      )}
    </div>
  );
}

export function SourceReader({
  document: doc,
  onCompare,
}: {
  document: ReaderDocument | null;
  onCompare?: () => void;
}) {
  if (!doc)
    return (
      <aside className="reader empty-reader" aria-label="Источник">
        <span className="document-symbol" aria-hidden="true">
          ≡
        </span>
        <h2>Доказательство рядом</h2>
        <p>
          Откройте цитату в разборе. Здесь появится исходная версия документа с отдельной подсветкой
          каждого фрагмента.
        </p>
        <small>Тексты отображаются без исполнения HTML.</small>
      </aside>
    );
  return (
    <aside className={doc.reviewNote ? 'reader review-document' : 'reader'} aria-label="Источник">
      <div className="reader-heading">
        {onCompare && (
          <button className="text-button" onClick={onCompare}>
            ← К сверке возврата
          </button>
        )}
        <p className="eyebrow">
          {doc.origin === 'snapshot'
            ? 'Снимок из выбранного разбора'
            : 'Версия из текущего каталога'}
        </p>
        <h2>{doc.title}</h2>
        <p className="subtle">
          {doc.reviewNote ??
            (doc.origin === 'snapshot'
              ? 'Тот текст, на котором основано доказательство.'
              : 'Метаданные текущего каталога; выбранная версия текста.')}
        </p>
      </div>
      <SourceText document={doc} />
      <JsonDetails
        title="Версия источника и SHA256"
        value={{
          source_id: doc.source_id,
          version_id: doc.version_id,
          text_sha256: doc.text_sha256,
        }}
      />
    </aside>
  );
}
