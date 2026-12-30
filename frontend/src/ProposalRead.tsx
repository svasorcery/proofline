import { Fragment, useMemo, useState, type ReactNode } from 'react';
import type {
  ProposalView,
  RelocationStepView,
  RelocationView,
  RunView,
  SpanView,
  SnapshotSource,
} from './api-types';
import { citationTitle, indexCitations, sameCitation, type Citation } from './citations';
import { label } from './labels';
import { bookingIssue, type RefundPair } from './refundEvidence';
import { deliveryIssue } from './DeliveryComparison';
import { WithdrawalOrder } from './WithdrawalOrder';
import { CancellationTimes } from './CancellationTimes';
import { RelocationWork, type RelocationCommand } from './RelocationWork';
import { StayClosure } from './StayClosure';
import { JsonDetails, Status, timestamp } from './shared';

export type OpenEvidence = (source: SnapshotSource, spans: SpanView[], focus?: SpanView) => void;

export function ProposalRead({
  proposal: p,
  relocation,
  history = [],
  onStep,
  onTransfer,
  onGuestMessage,
  disabled,
  onEvidence,
  activeSpan,
  comparison,
  corrections,
  originRun,
}: {
  proposal: ProposalView;
  relocation?: RelocationView | null;
  history?: RelocationStepView[];
  onStep: (command: RelocationCommand) => Promise<void>;
  onTransfer: () => Promise<void>;
  onGuestMessage?: (text: string, version: number) => Promise<void>;
  disabled: boolean;
  onEvidence: OpenEvidence;
  activeSpan?: SpanView;
  comparison?: RefundPair | null;
  corrections?: ReactNode;
  originRun?: RunView;
}) {
  const [copyStatus, setCopyStatus] = useState('');
  const citations = useMemo(
    () => indexCitations(p.body, p.snapshot.catalog, p.latest_validation?.resolved_spans ?? []),
    [p],
  );
  const received = p.confirmed_room_conditions ?? [];
  const transferredHere = relocation?.proposal_revision_id === p.id;
  const approved = p.decision_current && p.decision?.kind === 'approve';
  const refusal = p.hotel_refusal;
  const declined = !!p.room_decline_source_id;
  const staying = !!p.stay_source_id;
  const closedWithoutMove = history.at(-1)?.action === 'close_without_relocation';
  const streetAllowed = !!p.street_consent_source_id;
  const needsQuietRoom = streetAllowed && !refusal && !received.includes('quiet_room');
  const withdrawal = p.body.facts.find((f) => f.key === 'withdrawal_timing');
  const consentBlocked = p.blocking_issues.some(
    (issue) => issue.code === 'departure_consent_missing',
  );
  const ownership = bookingIssue(p);
  const roomProblem = p.blocking_issues.find((i) => i.code.startsWith('hotel_'));
  const refundConflict = p.blocking_issues.find((i) => i.code === 'refund_fact_event_conflict');
  const blockedRequest = roomProblem || refundConflict;
  const releaseProblem = p.blocking_issues.find(
    (i) =>
      i.code.startsWith('authorization_release_') ||
      i.code === 'authorization_open_used_as_release',
  );
  const deliveryProblem = deliveryIssue(p);
  const timingProblem = p.blocking_issues.some(
    (i) =>
      i.code.startsWith('withdrawal_order_') ||
      i.code === 'notification_time_used_as_cancellation' ||
      i.code === 'document_time_used_as_cancellation',
  );
  const settlementBlocked =
    !!ownership ||
    p.blocking_issues.some(
      (issue) =>
        issue.code === 'refund_settlement_link_missing' || issue.code === 'release_not_refund',
    );
  const replyReceived = p.blocking_issues.find(
    (i) => i.code === 'departure_reply_already_received',
  );
  const postingTime = p.blocking_issues.find((i) => i.code === 'refund_posting_time_mismatch');
  const needsReply =
    !replyReceived &&
    p.body.follow_up.action === 'ask_user' &&
    p.body.follow_up.requirements.includes('original_acceptance_reply');
  const delivered = p.body.timeline.find((e) => e.event_type === 'customer_withdrawal');
  const cancellation = p.body.timeline.find((e) => e.event_type === 'supplier_cancelled');
  return (
    <>
      <div className="section-heading">
        <div>
          <p className="eyebrow">
            {p.origin === 'operator'
              ? 'Правка оператора'
              : originRun?.generation_profile.authored_test
                ? 'Учебный пример'
                : 'Ответ модели'}
          </p>
          <h2>Разбор обращения</h2>
        </div>
        <Status status={p.status} />
      </div>
      {originRun ? (
        <p className="subtle">
          {p.origin === 'operator' ? 'Основа правки: ' : 'Происхождение: '}
          {originRun.mode === 'live' ? 'Live · новый вызов модели' : 'Replay · сохранённая запись'}
          {' · '}
          {originRun.mode === 'live' && originRun.generation_profile.provider
            ? `${label(String(originRun.generation_profile.provider))} · `
            : ''}
          {String(originRun.generation_profile.model ?? '')}
          {originRun.mode === 'replay' && originRun.generation_profile.recorded_on
            ? ` · ${String(originRun.generation_profile.recorded_on)}`
            : ''}
        </p>
      ) : null}
      {(p.withdrawal_original_id || p.withdrawal_receipt_id) && (
        <section className="notice" aria-label="Проверка доставки">
          <strong>
            {delivered
              ? withdrawal?.value === 'unconfirmed'
                ? 'Время совпадает. Порядок событий не установлен'
                : withdrawal?.value === 'before_supplier_cancel'
                  ? 'Отказ получен до отмены'
                  : 'Отказ получен после отмены'
              : p.withdrawal_original_id
                ? 'Оригинал проверен. Нужна квитанция о доставке'
                : 'Квитанция проверена. Нужен оригинал письма'}
          </strong>
          {delivered ? (
            <p>
              Письмо получено поставщиком <b>{delivered.time.value}</b>. Отмена бронирования{' '}
              <b>{cancellation?.time.value}</b>.
            </p>
          ) : (
            <p>
              {p.withdrawal_original_id
                ? 'Дата отправки письма не подтверждает время его получения.'
                : 'Без текста письма нельзя установить, что клиент отказался от поездки.'}
            </p>
          )}
          <p>Документы учтены без нового вызова модели.</p>
        </section>
      )}
      {staying && (
        <section
          className={p.active && closedWithoutMove ? 'notice consent-valid' : 'notice'}
          aria-label="Решение гостя"
        >
          <strong>Гость остаётся в исходном номере</strong>
          <p>
            Подбор завершён по просьбе гостя. Переселение не оформлялось. Исходная бронь сохранена.
          </p>
          {p.active && !p.stale && !p.decision && (
            <p>
              Сверьте окончательный ответ гостя и подтвердите разбор. До отдельного закрытия
              обращение остаётся открытым.
            </p>
          )}
        </section>
      )}
      {declined && !staying && (
        <section className="notice warning" aria-label="Отказ гостя">
          <strong>
            Гость отказался от переселения{p.room_number ? ' в № ' + p.room_number : ''}
          </strong>
          <p>
            Оформление остановлено. {p.active && !closedWithoutMove ? 'Обращение открыто. ' : ''}
            Исходная бронь не изменена.
          </p>
          {p.active && !p.stale && !p.decision && (
            <p>Сверьте цитату гостя и зафиксируйте решение по отказу.</p>
          )}
        </section>
      )}
      {streetAllowed && (
        <section className="notice" aria-label="Уточнение гостя">
          <strong>Гость допускает окна на улицу</strong>
          <p>Окна во двор больше не обязательны. Требование о тишине сохраняется.</p>
          {needsQuietRoom && (
            <p>Нужно подтверждение тишины для нового номера. Оформлять переселение пока нельзя.</p>
          )}
        </section>
      )}
      {refusal ? (
        <section className="notice warning" aria-label="Ответ отеля">
          <strong>Подходящих номеров нет</strong>
          <p>
            Отель не может предложить{' '}
            {streetAllowed ? 'тихий номер' : 'тихий номер с окнами во двор'}. Условия гостя остаются
            в силе. Передача на переселение недоступна.
          </p>
          <p>{p.reason}</p>
          {p.active && !p.stale && !p.decision ? (
            <p>Проверьте письмо и подтвердите разбор. Обращение останется открытым.</p>
          ) : null}
        </section>
      ) : received.length ? (
        <section className={p.room_consent_valid ? 'notice consent-valid' : 'notice'}>
          {p.room_number ? <p className="eyebrow">Номер № {p.room_number}</p> : null}
          <strong>{p.room_consent_valid ? 'Согласие действительно' : 'Подтверждения отеля'}</strong>
          {p.room_consent_valid ? (
            <p>
              {streetAllowed
                ? 'Отель подтвердил тишину для предложенного номера. Гость разрешил окна на улицу.'
                : 'Выполнены оба условия гостя для предложенного номера.'}
            </p>
          ) : null}
          <ul className="requirements">
            {received.map((key) => (
              <li key={key}>{label(key)}</li>
            ))}
          </ul>
          {!streetAllowed && !p.room_consent_valid && received.length < 2 ? (
            <p>
              Осталось подтвердить {received.includes('quiet_room') ? 'окна во двор' : 'тишину'}
              {p.room_number ? ' для № ' + p.room_number : ''}.
            </p>
          ) : null}
          {!p.room_consent_valid ? <p>{p.reason}</p> : null}
        </section>
      ) : null}
      {refusal && <HotelNextAction proposal={p} step={refusal.next_step} approved={approved} />}
      {declined && !staying && (
        <HotelNextAction proposal={p} step="clarify_after_decline" approved={approved} />
      )}
      {staying &&
        approved &&
        p.active &&
        !p.stale &&
        p.body.follow_up.action === 'none' &&
        relocation?.return_revision_id &&
        history.at(-1)?.action === 'return' && (
          <StayClosure proposal={p} handoffId={relocation.id} disabled={disabled} onStep={onStep} />
        )}
      {needsQuietRoom && (
        <HotelNextAction proposal={p} step="request_quiet_room" approved={approved} />
      )}
      {relocation &&
      (transferredHere || (p.active && (!relocation.return_revision_id || declined))) ? (
        <RelocationWork
          key={history.at(-1)?.id ?? relocation.id}
          handoff={relocation}
          roomNumber={p.room_number}
          streetAllowed={streetAllowed}
          history={history}
          current={transferredHere && approved && p.room_consent_valid}
          version={p.case_version}
          disabled={disabled}
          onStep={onStep}
          onGuestMessage={onGuestMessage}
        />
      ) : p.room_consent_valid && approved ? (
        <button
          className="transfer-room"
          disabled={disabled}
          onClick={() => void onTransfer().catch(() => {})}
        >
          Передать на оформление переселения
        </button>
      ) : null}
      {p.stale ? (
        <div className="notice warning">
          <strong>Исторический вход</strong>
          <p>
            Источники или обращение изменились. Этот разбор нельзя подтвердить для текущего входа.
          </p>
        </div>
      ) : null}
      {!p.active ? (
        <div className="notice">
          <strong>Открыта версия из истории</strong>
          <p>Эта версия не является активным разбором обращения.</p>
        </div>
      ) : null}
      {!p.validation_current ? (
        <div className="notice warning">Требуется повторная проверка текущим профилем.</div>
      ) : null}
      <section className="analysis-section">
        <h3>Проверяемые факты</h3>
        {p.body.facts.map((fact, i) => (
          <div className="fact-row" key={i}>
            <div className="fact-heading">
              <span>
                {streetAllowed && fact.key === 'alternative_acceptance'
                  ? 'Согласие гостя с учётом уточнения'
                  : (p.room_consent_valid || refusal) && fact.key === 'alternative_acceptance'
                    ? 'Исходный ответ гостя'
                    : label(fact.key)}
              </span>
              {((deliveryProblem || timingProblem) &&
                fact.key === 'withdrawal_timing' &&
                fact.value !== 'unconfirmed') ||
              ((consentBlocked ||
                replyReceived ||
                (roomProblem && roomProblem.code !== 'hotel_missing_condition')) &&
                fact.key === 'alternative_acceptance') ||
              (releaseProblem &&
                fact.key === 'payment_outcome' &&
                fact.value === 'authorization_release') ||
              (fact.key === 'payment_outcome' &&
                (refundConflict || (settlementBlocked && fact.value === 'refund_settled'))) ? (
                <strong className="fact-value value-unconfirmed">Нужна проверка</strong>
              ) : (
                <strong className={`fact-value value-${fact.value}`}>{label(fact.value)}</strong>
              )}
            </div>
            {fact.key === 'payment_outcome' &&
              (releaseProblem || (p.release_review && fact.value === 'unconfirmed')) && (
                <div
                  className={releaseProblem ? 'notice error' : 'notice'}
                  role={releaseProblem ? 'alert' : undefined}
                >
                  <strong>
                    {releaseProblem ? 'Снятие резерва не подтверждено' : 'Нужна сверка с банком'}
                  </strong>
                  {p.release_review ? (
                    <>
                      <p>
                        Плановый срок ·{' '}
                        <time dateTime={p.release_review.scheduled_at}>
                          {p.release_review.scheduled_at
                            .split('T')[0]!
                            .split('-')
                            .reverse()
                            .join('.')}
                        </time>
                      </p>
                      <p>{p.release_review.status}</p>
                      <p>Для подтверждения нужна запись банка о фактическом снятии резерва.</p>
                    </>
                  ) : (
                    <p>{releaseProblem?.message}</p>
                  )}
                </div>
              )}
            {fact.key === 'alternative_acceptance' && p.hotel_review && (
              <div
                className={roomProblem ? 'notice error' : 'notice'}
                role={roomProblem ? 'alert' : undefined}
              >
                <strong>
                  {roomProblem
                    ? roomProblem.code === 'hotel_missing_condition'
                      ? 'Исправьте запрос к гостю'
                      : 'Переселение не согласовано'
                    : p.hotel_review.value === 'not_accepted'
                      ? 'Гость отклонил предложение'
                      : 'Условия переселения'}
                </strong>
                <p>{p.hotel_review.summary}</p>
              </div>
            )}
            {ownership && fact.key === 'payment_outcome' && fact.value === 'refund_settled' && (
              <div className="notice error" role="alert">
                <strong>Зачисление по этой брони не подтверждено</strong>
                <p>{ownership.message}</p>
                <p>
                  Проверьте реестр по нужной брони. Исправьте результат платежа и хронологию или
                  отклоните разбор.
                </p>
              </div>
            )}
            {fact.key === 'withdrawal_timing' && p.cancellation_review && (
              <CancellationTimes proposal={p} onEvidence={onEvidence} />
            )}
            {fact.key === 'withdrawal_timing' && !deliveryProblem && !p.cancellation_review && (
              <WithdrawalOrder proposal={p} onEvidence={onEvidence} />
            )}
            {deliveryProblem && fact.key === 'withdrawal_timing' && (
              <div className="notice error" role="alert">
                <strong>Доставка отказа не подтверждена</strong>
                <p>{deliveryProblem.message}</p>
                {deliveryProblem.path[0] !== 'timeline' && (
                  <p>
                    Совпадения темы и номера заказа недостаточно. Уберите неподтверждённое получение
                    отказа, оставьте его время неизвестным и запросите квитанцию к оригиналу.
                  </p>
                )}
              </div>
            )}
            {consentBlocked && fact.key === 'alternative_acceptance' && (
              <div className="notice error" role="alert">
                <strong>Согласие на перенос не подтверждено</strong>
                <p>
                  В разборе выбрано «Подтверждено», но нет прямого согласия на предложенное время.
                  Проверьте последнее письмо целиком. Если ответ неоднозначный, нажмите «Исправить
                  разбор» и подготовьте запрос уточнения.
                </p>
              </div>
            )}
            {replyReceived && fact.key === 'alternative_acceptance' && (
              <div className="notice error" role="alert">
                <strong>Повторный запрос не нужен</strong>
                <p>{replyReceived.message}</p>
              </div>
            )}
            {fact.key === 'alternative_acceptance' &&
              fact.value === 'confirmed' &&
              p.validation_current &&
              !p.stale &&
              !p.blocking_issues.length &&
              fact.evidence.some((e) =>
                e.fragments.some((f) => f.includes('In-Reply-To: предложение выезда')),
              ) && (
                <p className="subtle">
                  Письмо подтверждает выбор нового времени. Для проверки переоформления нужен новый
                  билет или запись перевозчика.
                </p>
              )}
            {needsReply && fact.key === 'alternative_acceptance' && fact.value !== 'confirmed' && (
              <div className="notice warning">
                <strong>Нужен прямой ответ клиента</strong>
                <p>
                  Уточните, согласен ли клиент на предложенное время и можно ли оформить перенос.
                  Когда ответ придёт, добавьте его в «Обращение и источники».
                </p>
              </div>
            )}
            {refundConflict && fact.key === 'payment_outcome' && (
              <p className="notice error">{refundConflict.message}</p>
            )}
            {!refundConflict &&
              fact.key === 'payment_outcome' &&
              fact.value === 'refund_pending' &&
              p.body.timeline.some((event) => event.event_type === 'refund_initiated') &&
              p.body.follow_up.requirements.includes('bank_settlement_document') && (
                <div className="notice warning">
                  <strong>Нужна выписка о зачислении</strong>
                  <p>
                    Запрос передан в банк. Сверьте номер трассы в журнале и выписке, затем проверьте
                    дату проводки по карте получателя. Пока можно подтвердить только статус «Возврат
                    в обработке».
                  </p>
                </div>
              )}
            {postingTime && fact.key === 'payment_outcome' && (
              <div className="notice error" role="alert">
                <strong>Проверьте время зачисления</strong>
                <p>{postingTime.message}</p>
              </div>
            )}
            {!postingTime &&
              p.blocking_issues.some(
                (issue) =>
                  issue.code === 'refund_settlement_link_missing' &&
                  issue.path[0] === 'facts' &&
                  issue.path[1] === i,
              ) && (
                <div className="notice error" role="alert">
                  <strong>Зачисление возврата не подтверждено</strong>
                  <p>
                    В разборе выбрано «Возврат зачислен». Запись return.submit подтверждает только
                    передачу запроса в банк. Если нет подтверждённой проводки, нажмите «Исправить
                    разбор» и выберите «Возврат в обработке».
                  </p>
                </div>
              )}
            {p.blocking_issues.some(
              (issue) =>
                issue.code === 'release_not_refund' &&
                issue.path[0] === 'facts' &&
                issue.path[1] === i,
            ) && (
              <div className="notice error" role="alert">
                <strong>Зачисление возврата не подтверждено</strong>
                <p>
                  Запись auth.reverse означает снятие резерва. Проверьте цитаты и исправьте
                  результат платежа перед подтверждением.
                </p>
              </div>
            )}
            <EvidenceList
              citations={citations.facts[i]!}
              proposal={p}
              onEvidence={onEvidence}
              activeSpan={activeSpan}
              comparison={comparison}
            />
          </div>
        ))}
        {p.body.facts.length === 0 ? (
          <p className="subtle">Факты не выделены. Проверьте полноту вручную.</p>
        ) : null}
      </section>
      <section className="analysis-section">
        <h3>Хронология</h3>
        <ol className="timeline">
          {p.body.timeline.map((event, i) => {
            const issues = p.blocking_issues.filter(
              (issue) => issue.path[0] === 'timeline' && issue.path[1] === i,
            );
            const codes = issues.map((issue) => issue.code);
            const wrongTime = issues.find(
              (issue) =>
                issue.code === 'notification_time_used_as_cancellation' ||
                issue.code === 'document_time_used_as_cancellation',
            );
            const type = event.event_type;
            let role = label(event.time.role);
            let title = label(type);
            if (
              codes.includes('withdrawal_order_unverified') ||
              codes.includes('withdrawal_message_unverified')
            ) {
              role = 'Нужна проверка';
              title =
                type === 'supplier_cancelled'
                  ? 'Проверьте выбранную отмену'
                  : 'Проверьте получателя';
            } else if (type === 'supplier_cancelled' && wrongTime) {
              role = 'Нужна проверка';
              title =
                wrongTime.code === 'document_time_used_as_cancellation'
                  ? 'Сформирован документ'
                  : 'Уведомление об отмене';
            } else if (
              type === 'authorization_released' &&
              (codes.includes('authorization_release_event_unverified') ||
                codes.includes('authorization_open_used_as_release'))
            ) {
              role = 'Не подтверждено';
              title = 'Снятие резерва не подтверждено';
            } else if (type === 'alternative_accepted' && roomProblem) {
              title = 'Принятие не подтверждено';
            } else if (type === 'customer_replied' || type === 'customer_message_received') {
              const fragments = event.evidence.flatMap((item) => item.fragments);
              if (type === 'customer_replied') {
                if (event.evidence.some((item) => item.source_id === p.withdrawal_original_id))
                  title = 'Клиент отправил письмо об отказе';
                else if (
                  fragments.some((f) =>
                    /^(?:Отправлено клиентом через форму|На устройстве нажали (?:«Отправить»|"Отправить")):/i.test(
                      f,
                    ),
                  )
                )
                  title = 'Клиент отправил обращение через форму';
              } else if (
                fragments.some((f) =>
                  /(?:Получено службой поддержки|Карточка создана в поддержке):/i.test(f),
                )
              )
                title = 'Поддержка получила форму';
            }
            return (
              <li key={i}>
                <div className="timeline-time">
                  <time>{event.time.value}</time>
                  <span>{role}</span>
                </div>
                <div>
                  <strong>{title}</strong>
                  {event.event_type === 'customer_withdrawal' && deliveryProblem && (
                    <p className="notice error">Время получения отказа не подтверждено.</p>
                  )}
                  {type === 'refund_settled' && codes.includes('refund_posting_time_mismatch') && (
                    <p className="notice error">
                      Время не совпадает с отметкой зачисления в справке.
                    </p>
                  )}
                  {type === 'refund_settled' &&
                    codes.some((code) => code.startsWith('refund_booking_')) && (
                      <p className="notice error">Связь проводки с бронью не подтверждена.</p>
                    )}
                  {type === 'refund_settled' && codes.includes('refund_event_evidence_missing') && (
                    <div className="notice error" role="alert">
                      <strong>Проводка не подтверждена</strong>
                      <p>
                        Укажите время зачисления из выписки по этой операции. Если в журнале есть
                        только return.submit, оставьте событие «Возврат начат».
                      </p>
                    </div>
                  )}
                  {codes.includes('departure_event_unsupported') && (
                    <p className="notice error">
                      Принятие альтернативы не подтверждено этим письмом.
                    </p>
                  )}
                  {wrongTime && (
                    <div className="notice error" role="alert">
                      <strong>Время отмены не подтверждено</strong>
                      <p>{wrongTime.message}</p>
                    </div>
                  )}
                  <EvidenceList
                    citations={citations.timeline[i]!}
                    proposal={p}
                    onEvidence={onEvidence}
                    activeSpan={activeSpan}
                    comparison={comparison}
                  />
                </div>
              </li>
            );
          })}
        </ol>
        {p.body.timeline.length === 0 ? <p className="subtle">События не выделены.</p> : null}
      </section>
      {((!refusal && !declined) || p.body.follow_up.action !== 'none') && (
        <section className="analysis-section">
          <h3>
            {p.room_consent_valid
              ? 'Условия размещения'
              : p.body.follow_up.action === 'none' || refundConflict
                ? 'Следующий шаг'
                : 'Что требуется уточнить'}
          </h3>
          {p.body.readiness !== 'human_review' || !p.decision ? (
            <p className="subtle">
              {p.origin === 'operator' ? 'Оценка оператора' : 'Предложение модели о готовности'}:{' '}
              <strong>{label(p.body.readiness)}</strong>.
              {p.origin === 'model' ? ' Оно не заменяет решение оператора.' : null}
            </p>
          ) : null}
          <p>
            {refundConflict
              ? 'Сверьте журнал и приложенную выписку. Исправьте статус возврата и хронологию.'
              : p.release_review
                ? 'Сверьте с банком, снята ли блокировка и когда восстановлен доступный лимит.'
                : roomProblem
                  ? 'Сначала исправьте разбор. Переселение и запрос условий по этой версии недоступны.'
                  : replyReceived
                    ? 'Повторный запрос оригинала заблокирован. Сверьте письмо в хронологии.'
                    : p.withdrawal_original_id &&
                        p.withdrawal_receipt_id &&
                        p.body.follow_up.action === 'none'
                      ? approved
                        ? 'Решение по письму и квитанции сохранено.'
                        : 'Сверьте время получения с отменой и зафиксируйте решение по разбору.'
                      : p.room_consent_valid
                        ? 'Дополнительные подтверждения по номеру не требуются.'
                        : needsQuietRoom && p.body.follow_up.action === 'ask_user'
                          ? 'Попросить гостя переслать ответ отеля'
                          : label(p.body.follow_up.action)}
          </p>
          {blockedRequest ? null : p.body.follow_up.requirements.length ? (
            <ul className="requirements">
              {p.body.follow_up.requirements.map((r) => (
                <li key={r}>{label(r)}</li>
              ))}
            </ul>
          ) : !received.length && !p.withdrawal_original_id ? (
            <p className="subtle">Дополнительные подтверждения в ответе не указаны.</p>
          ) : null}
          {!blockedRequest && p.body.follow_up.locator ? (
            <p className="subtle">
              Источник следующего шага: <code>{p.body.follow_up.locator}</code>
            </p>
          ) : null}
          {!blockedRequest && p.body.follow_up.requirements.length ? (
            <button
              className="secondary"
              onClick={async () => {
                try {
                  await navigator.clipboard.writeText(
                    p.body.follow_up.requirements.map(label).join('\n'),
                  );
                  setCopyStatus('Требования скопированы');
                } catch {
                  setCopyStatus('Не удалось скопировать. Выделите текст требований вручную.');
                }
              }}
            >
              Скопировать требования
            </button>
          ) : null}
          <p role="status" className="subtle">
            {copyStatus}
          </p>
        </section>
      )}
      <section className="checks analysis-section">
        <h3>
          {corrections ? 'Замечания к разбору' : 'Проверки кода'}{' '}
          <span className="count">{p.blocking_issues.length}</span>
        </h3>
        {corrections ??
          (p.blocking_issues.length ? (
            <ul className="issue-list">
              {p.blocking_issues.map((issue, i) => (
                <li key={i}>
                  <strong>Замечание {i + 1}</strong>
                  <p>{issue.message}</p>
                  <details>
                    <summary>Поле и код проверки</summary>
                    <small>
                      {issue.path.join(' → ')} · {issue.code}
                    </small>
                  </details>
                </li>
              ))}
            </ul>
          ) : (
            <div className="notice">
              <strong>Блокирующих ошибок нет</strong>
              <p>
                Буквальность и согласованность проверены. Полноту событий и смысл доказательств
                проверяет оператор.
              </p>
            </div>
          ))}
      </section>
      {p.decision ? (
        <section className="analysis-section">
          <h3>{p.decision_current ? 'Решение оператора' : 'Историческое решение'}</h3>
          <Status status={p.decision.kind === 'approve' ? 'approved' : 'rejected'} />
          <p>{p.decision.reason}</p>
          <small className="subtle">
            {p.decision.actor} · {timestamp(p.decision.created_at)}
            {p.decision_current ? '' : ' · неприменимо к текущему состоянию'}
          </small>
        </section>
      ) : null}
      <JsonDetails
        title="Версия, снимок и проверки"
        value={{
          id: p.id,
          created_at: p.created_at,
          reason: p.reason,
          source_bindings: p.source_bindings,
          snapshot: p.snapshot,
          validations: p.validations,
          decision: p.decision,
        }}
      />
      <JsonDetails title="Исходный JSON этой версии" value={p.body} />
    </>
  );
}

function HotelNextAction({
  proposal,
  step,
  approved,
}: {
  proposal: ProposalView;
  step:
    | NonNullable<ProposalView['hotel_refusal']>['next_step']
    | 'request_quiet_room'
    | 'clarify_after_decline';
  approved: boolean;
}) {
  const [copyStatus, setCopyStatus] = useState('');
  const consult = step === 'consult_guest';
  const quiet = step === 'request_quiet_room';
  const declined = step === 'clarify_after_decline';
  const guestDraft = consult || quiet || declined;
  const draft = declined
    ? 'Мы остановили оформление переселения' +
      (proposal.room_number ? ' в номер № ' + proposal.room_number : '') +
      ' по вашей просьбе. Подскажите, пожалуйста, хотите ли вы рассмотреть другое размещение или больше не планируете переселяться?'
    : quiet
      ? 'Спасибо за уточнение! Мы учли, что окна могут выходить на улицу. Пожалуйста, перешлите новое предложение отеля, где указано, что предложенный по этой брони номер тихий. Если известен номер комнаты, попросите указать его в ответе.'
      : consult
        ? 'Здравствуйте! Отель сообщил, что ' +
          (proposal.street_consent_source_id ? 'тихих номеров' : 'тихих номеров с окнами во двор') +
          ' больше нет. Мы не будем оформлять переселение без вашего согласия. Подскажите, пожалуйста, искать другой вариант с теми же условиями или вы готовы обсудить другие варианты?'
        : 'Подобрать другой вариант размещения той же категории. ' +
          (proposal.street_consent_source_id
            ? 'Нужен тихий номер. Окна могут выходить на улицу.'
            : 'Нужен тихий номер с окнами во двор.') +
          ' Проверить условия для одного предложения и согласовать его с гостем.';
  const current = proposal.active && !proposal.stale && proposal.status !== 'rejected';
  return (
    <section className="analysis-section">
      <h3>{current ? 'Следующий шаг оператора' : 'Шаг из этой версии'}</h3>
      <strong>{label(step)}</strong>
      {current && approved ? (
        <div className="notice">
          <strong>{guestDraft ? 'Черновик для гостя' : 'Задание на подбор'}</strong>
          <p>{draft}</p>
          <button
            type="button"
            className="secondary"
            onClick={async () => {
              try {
                await navigator.clipboard.writeText(draft);
                setCopyStatus('Текст скопирован');
              } catch {
                setCopyStatus('Скопируйте текст вручную.');
              }
            }}
          >
            {guestDraft ? 'Скопировать черновик' : 'Скопировать задание'}
          </button>
          <p className="subtle" role="status">
            {copyStatus}
          </p>
          <p className="subtle">
            Proofline ничего не отправляет.{' '}
            {declined
              ? 'Если гость решит остаться в исходном номере, добавьте его сообщение как «Ответ гостя».'
              : consult
                ? 'Если гость согласится на окна на улицу при условии тишины, добавьте источник типа «Ответ гостя».'
                : 'Когда появится новое предложение отеля, добавьте его отдельным документом и проверьте условия заново.'}
          </p>
        </div>
      ) : null}
    </section>
  );
}

function EvidenceList({
  citations,
  proposal,
  onEvidence,
  activeSpan,
  comparison,
}: {
  citations: Citation[];
  proposal: ProposalView;
  onEvidence: OpenEvidence;
  activeSpan?: SpanView;
  comparison?: RefundPair | null;
}) {
  const multipleSources = new Set(citations.map((c) => c.sourceId)).size > 1;
  return (
    <div className="evidence-list">
      {citations.map(({ source, sourceId, fragment, span, number, repeat }, index) => {
        const title =
          comparison?.ledger.source_id === sourceId
            ? comparison.ledger.title
            : comparison?.statement.source_id === sourceId
              ? comparison.statement.title
              : source
                ? citationTitle(source)
                : sourceId;
        const id = number ? `citation-${number}` : undefined;
        const role =
          proposal.stay_source_id === sourceId
            ? 'Окончательный выбор · '
            : proposal.street_consent_source_id === sourceId
              ? 'Уточнение гостя · '
              : '';
        const name = role + title;
        const previous = citations[index - 1];
        return (
          <Fragment key={index}>
            {repeat && multipleSources && (!previous?.repeat || previous.sourceId !== sourceId) && (
              <span className="evidence-ref-source">{name}</span>
            )}
            <button
              type="button"
              className={repeat ? 'evidence-ref' : 'evidence'}
              data-citation={number}
              aria-pressed={span ? !!activeSpan && sameCitation(span, activeSpan) : undefined}
              aria-label={repeat ? `Открыть цитату ${number} · ${name}` : undefined}
              aria-describedby={repeat ? id : undefined}
              title={repeat ? `${name}\n${fragment}` : undefined}
              disabled={!source?.text}
              onClick={() => {
                if (source)
                  onEvidence(source, proposal.latest_validation?.resolved_spans ?? [], span);
              }}
            >
              {repeat ? (
                <>
                  Цитата {number}
                  <span aria-hidden="true">↗</span>
                </>
              ) : (
                <>
                  <span id={id} className="evidence-quote">
                    «{fragment}»
                  </span>
                  <span className="evidence-source">
                    {number && <b>Цитата {number}</b>} ↗ {name}
                    {!span && ' · фрагмент не подтверждён'}
                  </span>
                </>
              )}
            </button>
          </Fragment>
        );
      })}
    </div>
  );
}
