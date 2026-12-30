import type { ProposalView } from './api-types';
import type { OpenEvidence } from './ProposalRead';
import { timeProof } from './reviewFixes';
import { label } from './labels';
import './withdrawal-order.css';

export function CancellationTimes({
  proposal: p,
  onEvidence,
}: {
  proposal: ProposalView;
  onEvidence: OpenEvidence;
}) {
  const times = p.cancellation_review;
  if (!times) return null;
  const blocked = p.blocking_issues.some(
    (i) => i.code === 'notification_time_used_as_cancellation',
  );
  const rows = [
    { name: 'Отмена брони', at: times.cancelled_at, evidence: times.operation },
    { name: 'Отказ получен', at: times.received_at, evidence: times.receipt },
    { name: 'Письмо отправлено', at: times.notified_at, evidence: times.notice },
  ];
  return (
    <section
      className="order-comparison"
      aria-label="Сверка времени отмены"
      data-conflict={blocked}
    >
      <h4>
        Заказ {times.booking_id} · {label(times.value)}
      </h4>
      <table>
        <thead>
          <tr>
            <th scope="col">Событие</th>
            <th scope="col">Дата</th>
            <th scope="col">Время</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const proof = timeProof(p, row.evidence, row.at);
            const [date, clock] = row.at.split('T');
            const zone = clock?.match(/(Z|[+-]\d\d(?::?\d\d)?)$/)?.[0] ?? '';
            return (
              <tr key={row.name}>
                <th scope="row">
                  {proof ? (
                    <button
                      className="text-button"
                      type="button"
                      onClick={() =>
                        onEvidence(
                          proof.source,
                          [proof.quote, ...(p.latest_validation?.resolved_spans ?? [])],
                          proof.quote,
                        )
                      }
                    >
                      {row.name} <span aria-hidden="true">↗</span>
                    </button>
                  ) : (
                    row.name
                  )}
                </th>
                <td>{date?.split('-').reverse().join('.')}</td>
                <td>
                  <time dateTime={row.at}>
                    <b>{clock?.slice(0, zone ? -zone.length : undefined)}</b>
                    <span> {zone}</span>
                  </time>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p>
        Порядок определяют операция в журнале и получение отказа. Последняя отметка относится к
        уведомлению пассажира.
      </p>
    </section>
  );
}
