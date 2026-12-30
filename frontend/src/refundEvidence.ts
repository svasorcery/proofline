import type { ProposalView, SnapshotSource, SpanView } from './api-types';
import type { ReaderDocument } from './SourceReader';
import { highlightSegments } from './evidence';

export interface RefundDocument extends ReaderDocument {
  trace: string;
  operation: SpanView;
}

export interface RefundPair {
  ledger: RefundDocument;
  statement: RefundDocument;
  bookingIssue?: string;
  postingIssue?: string;
}

export function bookingIssue(proposal: ProposalView) {
  return proposal.blocking_issues.find(
    (issue) =>
      issue.code === 'refund_booking_mismatch' || issue.code === 'refund_booking_unverified',
  );
}

function boundDocument(source: SnapshotSource, spans: SpanView[]): ReaderDocument | null {
  if (!source.included || !source.text || !source.version_id || !source.text_sha256) return null;
  const doc: ReaderDocument = {
    source_id: source.source_id,
    version_id: source.version_id,
    text_sha256: source.text_sha256,
    text: source.text,
    title: source.title,
    origin: 'snapshot',
    spans,
  };
  // The reader rejects all highlighting if any binding in this version is invalid.
  return highlightSegments(doc, spans).some((s) => s.highlighted) ? doc : null;
}

// Compare only complete fields that the proposal actually cites. No catalogue lookup,
// inference from an ID or pairing with a different version of the same document.
function citedLine(doc: ReaderDocument, pattern: RegExp) {
  const lines = doc.text.split('\n').filter((line) => pattern.test(line.trim()));
  if (lines.length !== 1) return null;
  const line = lines[0]!.trim();
  const match = pattern.exec(line);
  const span = doc.spans.find((s) => s.fragment.includes(line));
  return match?.[1] && span ? { value: match[1], line, span } : null;
}

export function refundPair(proposal: ProposalView): RefundPair | null {
  const factIndex = proposal.body.facts.findIndex(
    (f) => f.key === 'payment_outcome' && f.value === 'refund_settled',
  );
  if (factIndex < 0 || !proposal.latest_validation) return null;
  const spans = proposal.latest_validation.resolved_spans.filter((s) => {
    const [group, index] = s.path;
    if (group === 'facts') return index === factIndex;
    if (group !== 'timeline' || typeof index !== 'number') return false;
    const event = proposal.body.timeline[index]?.event_type;
    return (
      event === 'payment_captured' || event === 'refund_initiated' || event === 'refund_settled'
    );
  });
  const ledgers: RefundDocument[] = [],
    statements: RefundDocument[] = [];
  for (const source of proposal.snapshot.catalog) {
    const related = spans.filter((s) => s.source_id === source.source_id);
    if (!related.length) continue;
    const doc = boundDocument(source, related);
    if (!doc) continue;
    if (source.kind === 'payment_ledger') {
      const submission = citedLine(doc, /^[^|]+\|\s*return\.submit\s*\|[^|]*\sтрасса\s+([\w-]+)$/i);
      if (submission)
        ledgers.push({
          ...doc,
          title: 'Платёжный журнал',
          trace: submission.value,
          operation: submission.span,
        });
    } else if (source.kind === 'document') {
      const trace = citedLine(
        doc,
        /^(?:(?:Трасса|ARN возврата):|Покупка [\w-]+\. Код возврата)\s+([\w-]+)\.?$/i,
      );
      if (!trace) continue;
      const receipt = /^Покупка /i.test(trace.line);
      const posting = citedLine(
        doc,
        receipt
          ? /^(\S+)\s*\|\s*КРЕДИТ\s*\|/i
          : /^(?:Дата проводки по карте получателя|Время зачисления на карту):\s+(\S+)$/,
      );
      const arn = trace.line.startsWith('ARN возврата:');
      if (posting && arn === posting.line.startsWith('Время зачисления на карту:'))
        statements.push({
          ...doc,
          title: arn ? 'Справка банка' : 'Банковская выписка',
          trace: trace.value,
          operation: posting.span,
        });
    }
  }
  if (ledgers.length !== 1 || statements.length !== 1) return null;
  return {
    ledger: ledgers[0]!,
    statement: statements[0]!,
    bookingIssue: bookingIssue(proposal)?.message,
    postingIssue: proposal.blocking_issues.find((i) => i.code === 'refund_posting_time_mismatch')
      ?.message,
  };
}
