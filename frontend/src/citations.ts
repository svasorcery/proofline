import type { Evidence, SnapshotSource, SpanView } from './api-types';
import { matchesSpan } from './evidence';

export function citationTitle(source: SnapshotSource): string {
  if (source.title !== source.source_id && source.title !== 'Запись обращения') return source.title;
  if (source.kind === 'payment_ledger') return 'Платёжный журнал';
  if (source.kind === 'provider_log') return 'Журнал поставщика';
  const heading = source.text?.split('\n', 1)[0]?.trim();
  return heading &&
    heading.length <= 65 &&
    /^(Письмо|Квитанция|Оригинал|Сообщение|Уведомление|Входящее обращение|Выписка) /.test(heading)
    ? heading
    : `Документ ${source.position + 1}`;
}

export interface Citation {
  source: SnapshotSource | undefined;
  sourceId: string;
  fragment: string;
  span?: SpanView;
  number?: number;
  repeat: boolean;
}

interface Claim {
  evidence: Evidence[];
}

export function sameCitation(a: SpanView, b: SpanView): boolean {
  return (
    a.source_id === b.source_id &&
    a.source_version_id === b.source_version_id &&
    a.source_sha256 === b.source_sha256 &&
    a.start_cp === b.start_cp &&
    a.end_cp === b.end_cp &&
    a.fragment === b.fragment
  );
}

// One index per revision. Keep a separate occurrence for every fact/event binding.
export function indexCitations(
  body: { facts: Claim[]; timeline: Claim[] },
  catalog: SnapshotSource[],
  spans: SpanView[],
) {
  const sources = new Map(catalog.map((s) => [s.source_id, s]));
  const byPath = new Map(spans.map((s) => [JSON.stringify(s.path), s]));
  const texts = new Map<string, string[]>();
  const numbers = new Map<string, number>();
  function rows(group: 'facts' | 'timeline'): Citation[][] {
    return body[group].map((claim, index) =>
      claim.evidence.flatMap((e, i) => {
        const source = sources.get(e.source_id);
        return e.fragments.map((fragment, j) => {
          const item: Citation = { source, sourceId: e.source_id, fragment, repeat: false };
          const span = byPath.get(JSON.stringify([group, index, 'evidence', i, 'fragments', j]));
          if (
            !source?.included ||
            !source.text ||
            !source.version_id ||
            !source.text_sha256 ||
            !span ||
            span.fragment !== fragment
          )
            return item;
          const points = texts.get(source.source_id) ?? Array.from(source.text);
          texts.set(source.source_id, points);
          if (
            !matchesSpan(
              {
                source_id: source.source_id,
                version_id: source.version_id,
                text_sha256: source.text_sha256,
              },
              points,
              span,
            )
          )
            return item;
          // The text and hash are checked above. A range is unique within this exact version.
          const key = JSON.stringify([
            span.source_id,
            span.source_version_id,
            span.start_cp,
            span.end_cp,
          ]);
          const existing = numbers.get(key);
          const number = existing ?? numbers.size + 1;
          if (!existing) numbers.set(key, number);
          return { ...item, span, number, repeat: existing !== undefined };
        });
      }),
    );
  }
  return { facts: rows('facts'), timeline: rows('timeline') };
}
