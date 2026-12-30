import type { ProposalView } from './api-types';
import type { OpenEvidence } from './ProposalRead';
import './withdrawal-order.css';

function offset(stamp: string) {
  return stamp.match(/(?:Z|[+-]\d\d(?::?\d\d)?)$/)?.[0];
}

// Keep source offsets and precision. The API has already compared both instants.
function Stamp({ value }: { value: string }) {
  const [date, clock] = value.split('T');
  const zone = offset(value);
  const time = clock?.slice(0, zone ? -zone.length : undefined).replace(/^(\d\d:\d\d):00$/, '$1');
  return (
    <time dateTime={value}>
      <small>{date?.split('-').reverse().join('.')}</small>
      <b>{time}</b>
      {zone !== 'Z' && <span> {zone}</span>}
    </time>
  );
}

export function WithdrawalOrder({
  proposal: p,
  onEvidence,
}: {
  proposal: ProposalView;
  onEvidence: OpenEvidence;
}) {
  const order = p.withdrawal_order;
  const issue = p.blocking_issues.find((i) => i.code.startsWith('withdrawal_order_'));
  if (!order)
    return issue ? (
      <div role="alert" className="notice error">
        {issue.message}
      </div>
    ) : null;
  const received = p.body.timeline.findIndex((e) => e.event_type === 'customer_withdrawal');
  const cancelled = p.body.timeline.findIndex((e) => e.event_type === 'supplier_cancelled');
  const receipt = p.body.timeline[received],
    cancellation = p.body.timeline[cancelled];
  if (
    !receipt ||
    !cancellation ||
    (!issue && offset(receipt.time.value) === offset(cancellation.time.value))
  )
    return null;
  const rows = [
    { index: cancelled, name: 'Отмена', value: cancellation.time.value, utc: order.cancelled_utc },
    { index: received, name: 'Отказ получен', value: receipt.time.value, utc: order.received_utc },
  ];
  if (order.value === 'before_supplier_cancel') rows.reverse();
  const spans = p.latest_validation?.resolved_spans ?? [];
  const heading =
    order.value === 'unconfirmed'
      ? 'Отметки совпадают'
      : 'Отказ получен на ' +
        order.difference +
        (order.value === 'before_supplier_cancel' ? ' раньше отмены' : ' позже отмены');
  return (
    <section className="order-comparison" aria-label="Сверка времени" data-conflict={!!issue}>
      <h4>{heading}</h4>
      <table>
        <thead>
          <tr>
            <th scope="col">Событие</th>
            <th scope="col">В документе</th>
            <th scope="col">UTC</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const quote = spans.find(
              (s) =>
                s.path[0] === 'timeline' &&
                s.path[1] === row.index &&
                s.fragment.includes(row.value),
            );
            const source =
              quote &&
              p.snapshot.catalog.find(
                (s) =>
                  s.included &&
                  s.source_id === quote.source_id &&
                  s.version_id === quote.source_version_id &&
                  s.text_sha256 === quote.source_sha256,
              );
            return (
              <tr key={row.index}>
                <th scope="row">
                  {source && quote ? (
                    <button
                      type="button"
                      className="text-button"
                      onClick={() => onEvidence(source, spans, quote)}
                    >
                      {row.name} <span aria-hidden="true">↗</span>
                    </button>
                  ) : (
                    row.name
                  )}
                </th>
                <td>
                  <Stamp value={row.value} />
                </td>
                <td>
                  <Stamp value={row.utc} />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p>
        Сравниваем получение отказа поставщиком с фактической отменой. Время отправки письма для
        этого не подходит.
      </p>
    </section>
  );
}
