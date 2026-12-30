import { useState } from 'react';
import type { AssemblyOutput, ProposalView } from './api-types';
import { ApiError } from './api';
import { correctReview, type ReviewFix, type InlineReview } from './reviewFixes';
import { label } from './labels';
import './review-corrections.css';

export interface ReviewDraft {
  revisionId: string;
  version: number;
  checkId: string;
  review: InlineReview;
  choices: ReviewFix['kind'][];
  reason: string;
}

export function ReviewCorrections({
  proposal,
  review,
  draft,
  onChange,
  onSave,
  onEvidence,
  busy,
  current,
}: {
  proposal: ProposalView;
  review: InlineReview;
  draft: ReviewDraft | null;
  onChange: (draft: ReviewDraft | null) => void;
  onSave: (body: AssemblyOutput, reason: string, version: number) => Promise<void>;
  onEvidence: () => void;
  busy: boolean;
  current: boolean;
}) {
  const form = review.fixes[0]?.kind === 'submission';
  const order = review.fixes[0]?.kind === 'order';
  const cancellation = review.fixes[0]?.kind === 'cancellation';
  const room = review.fixes[0]?.kind === 'room';
  const release = review.fixes[0]?.kind === 'release';
  const [error, setError] = useState('');
  const state: ReviewDraft = draft ?? {
    revisionId: proposal.id,
    version: proposal.case_version,
    checkId: proposal.latest_validation!.id,
    review,
    choices: [],
    reason: '',
  };
  const { choices, reason } = state;
  const changed =
    !current ||
    state.version !== proposal.case_version ||
    state.checkId !== proposal.latest_validation?.id;
  const selected = review.fixes.filter((f) => choices.includes(f.kind));
  const canSave = !busy && !changed && !!reason.trim() && selected.length > 0;
  function change(next: ReviewDraft) {
    setError('');
    onChange(next.choices.length || next.reason ? next : null);
  }
  function toggle(kind: ReviewFix['kind']) {
    change({
      ...state,
      choices: choices.includes(kind) ? choices.filter((key) => key !== kind) : [...choices, kind],
    });
  }
  return (
    <form
      className="review-corrections"
      aria-label="Исправления по замечаниям"
      onSubmit={async (e) => {
        e.preventDefault();
        if (!canSave) return;
        setError('');
        try {
          await onSave(correctReview(proposal.body, selected), reason.trim(), state.version);
        } catch (err) {
          setError(
            err instanceof ApiError && err.code === 'CASE_VERSION_CONFLICT'
              ? 'Обращение изменилось. Обновите данные и сверьте новую версию. Правки сохранены в черновике.'
              : 'Сохранение не подтверждено. Проверьте историю версий перед повтором.',
          );
        }
      }}
    >
      <div className="correction-overview">
        <span role="status">
          {selected.length
            ? `В черновике · ${selected.length} из ${review.fixes.length}`
            : release
              ? 'Сверьте статус резерва'
              : form || order || cancellation
                ? 'Сверьте отметки времени'
                : room
                  ? 'Сверьте ответ гостя и сведения отеля'
                  : 'Проверьте условие гостя'}
        </span>
        <button type="button" className="text-button correction-evidence" onClick={onEvidence}>
          {cancellation
            ? 'Открыть операцию в журнале ↗'
            : release
              ? 'Открыть журнал банка ↗'
              : order
                ? 'Открыть отметку получения ↗'
                : form
                  ? 'Открыть форму ↗'
                  : 'Открыть ответ гостя ↗'}
        </button>
      </div>
      <details className="correction-quote">
        <summary>
          {cancellation
            ? 'Запись об отмене'
            : release
              ? 'Статус авторизации'
              : order
                ? 'Отметка получения'
                : form
                  ? 'Текст формы'
                  : 'Ответ гостя'}
        </summary>
        <blockquote>{form ? review.source.text : review.quote.fragment}</blockquote>
      </details>
      {review.fixes.map((fix) => {
        const staged = choices.includes(fix.kind);
        if (fix.kind === 'cancellation') {
          const t = fix.timing;
          const stamp = (value: string) => value.replace('T', ' ');
          return (
            <section
              key={fix.kind}
              className="correction-item"
              data-staged={staged}
              aria-label="Время отмены"
            >
              <div className="correction-kicker">Заказ {t.booking_id}</div>
              <h4>
                {staged ? 'В черновике' : 'По журналу'} · {label(t.value)}
              </h4>
              <p>
                Поставщик отменил бронь <b>{stamp(t.cancelled_at)}</b>. Отказ получен{' '}
                <b>{stamp(t.received_at)}</b>.
              </p>
              <p>
                Письмо отправили {stamp(t.notified_at)}. Заменим время отмены и её доказательство,
                обновим хронологию и вывод о порядке событий.
              </p>
              <button
                type="button"
                className={staged ? 'text-button' : 'secondary'}
                disabled={busy || changed}
                onClick={() => toggle(fix.kind)}
              >
                {staged ? 'Отменить правку' : 'Исправить по журналу'}
              </button>
            </section>
          );
        }
        if (fix.kind === 'release') {
          return (
            <section
              key={fix.kind}
              className="correction-item"
              data-staged={staged}
              aria-label="Снятие резерва"
            >
              <div className="correction-kicker">Результат платежа</div>
              <h4>{staged ? 'В черновике · ' : ''}Снятие не подтверждено</h4>
              <p>{fix.review.status}</p>
              {fix.review.bank?.fragments.map((text) => (
                <blockquote key={text}>{text}</blockquote>
              ))}
              <p>
                {fix.eventIndex >= 0
                  ? 'Уберём плановую дату из хронологии выполненных операций. '
                  : ''}
                Сохраним доказательства и оставим платёж на ручную сверку с банком. Остальные факты
                не изменятся.
              </p>
              <button
                type="button"
                className={staged ? 'text-button' : 'secondary'}
                disabled={busy || changed}
                onClick={() => toggle(fix.kind)}
              >
                {staged ? 'Отменить правку' : 'Оставить снятие неподтверждённым'}
              </button>
            </section>
          );
        }
        if (fix.kind === 'room') {
          const item = fix.review;
          const declined = item.value === 'not_accepted';
          const title = fix.stepOnly
            ? 'Уточнить только тишину'
            : declined
              ? 'Учесть отказ гостя'
              : 'Оставить согласие условным';
          return (
            <section
              key={fix.kind}
              className="correction-item"
              data-staged={staged}
              aria-label="Проверка переселения"
            >
              <div className="correction-kicker">
                {fix.stepOnly ? 'Следующий шаг' : 'Решение гостя'}
              </div>
              <h4>
                {staged ? 'В черновике · ' : ''}
                {title}
              </h4>
              <p>{item.summary}</p>
              {item.hotel.flatMap((doc) =>
                doc.fragments.map((f) => <blockquote key={doc.source_id + f}>{f}</blockquote>),
              )}
              <p>
                {fix.stepOnly
                  ? 'Изменится только запрос. Согласие и доказательства сохранятся.'
                  : 'Обновим вывод и цитаты по ответу гостя и данным отеля. Уберём ошибочное принятие из хронологии. Отправка и получение письма сохранятся.'}
              </p>
              <button
                type="button"
                className={staged ? 'text-button' : 'secondary'}
                disabled={busy || changed}
                onClick={() => toggle(fix.kind)}
              >
                {staged
                  ? 'Отменить правку'
                  : fix.stepOnly
                    ? 'Исправить запрос'
                    : 'Исправить разбор по ответу гостя'}
              </button>
            </section>
          );
        }
        if (fix.kind === 'order') {
          return (
            <section
              key={fix.kind}
              className="correction-item"
              data-staged={staged}
              aria-label="Порядок событий"
            >
              <div className="correction-kicker">Момент отказа клиента</div>
              <h4>
                {staged ? 'В черновике' : 'По времени UTC'} · {label(fix.value)}
              </h4>
              <p>{fix.issue.message}</p>
              <p>
                В исходном разборе выбрано «{label(proposal.body.facts[fix.factIndex]!.value)}».
                Исправится только вывод. Время и цитаты сохранятся.
              </p>
              <button
                type="button"
                className={staged ? 'text-button' : 'secondary'}
                disabled={busy || changed}
                onClick={() => toggle(fix.kind)}
              >
                {staged ? 'Отменить правку порядка' : 'Исправить порядок событий'}
              </button>
            </section>
          );
        }
        if (fix.kind === 'submission') {
          const { event, received_at } = fix.submission;
          return (
            <section
              className="correction-item"
              key={fix.kind}
              data-staged={staged}
              aria-label="Отправка формы"
            >
              <div className="correction-kicker">Хронология · {event.time.value.slice(0, 10)}</div>
              <h4>{staged ? 'Отправка добавлена в черновик' : 'Пропущена отправка формы'}</h4>
              <div className="form-times">
                <div>
                  <time>{event.time.value.slice(11, 19)}</time>Клиент отправил форму
                </div>
                <div>
                  <time>{received_at.slice(11, 19)}</time>Поддержка получила форму
                </div>
              </div>
              <blockquote>{review.quote.fragment}</blockquote>
              <p>
                Эта отметка относится к форме в поддержку. Она не устанавливает время отказа от
                бронирования.
              </p>
              <div className="correction-controls">
                <button
                  type="button"
                  className={staged ? 'text-button' : 'secondary'}
                  disabled={busy || changed}
                  onClick={() => toggle(fix.kind)}
                >
                  {staged ? 'Отменить добавление' : 'Добавить отправку в хронологию'}
                </button>
              </div>
            </section>
          );
        }
        const event =
          fix.kind === 'acceptance' ? proposal.body.timeline[fix.eventIndex] : undefined;
        const eventFix = fix.kind === 'acceptance';
        const title = eventFix
          ? `Событие ${fix.eventIndex + 1} · ${event?.time.value.slice(11, 16)}`
          : 'Следующий шаг';
        const action = eventFix ? 'Убрать ошибочное принятие' : 'Запросить ответ у гостя';
        const undo = eventFix ? 'Отменить правку события' : 'Отменить смену шага';
        return (
          <section
            className="correction-item"
            key={fix.kind}
            data-staged={staged}
            aria-label={title}
          >
            <div className="correction-kicker">{title}</div>
            <h4>
              {eventFix
                ? staged
                  ? 'Останется получение сообщения'
                  : 'Альтернатива принята'
                : staged
                  ? 'Запросить у клиента'
                  : label(proposal.body.follow_up.action)}
            </h4>
            <p>
              {eventFix
                ? staged
                  ? 'Уберём только принятие. Ответ гостя и оба условия сохранятся.'
                  : 'Гость согласился только при двух условиях. Получение письма не означает согласие на переселение.'
                : staged
                  ? 'Попросим гостя переслать ответ отеля о тишине и окнах во двор для одного номера.'
                  : 'Этот журнал уже проверен. Нужен ответ отеля о тишине и окнах во двор для одного номера.'}
            </p>
            <div className="correction-controls">
              <button
                type="button"
                className={staged ? 'text-button' : 'secondary'}
                disabled={busy || changed}
                onClick={() => toggle(fix.kind)}
              >
                {staged ? undo : action}
              </button>
              <details>
                <summary>Проверка</summary>
                <p>{fix.issue.message}</p>
                <code>{fix.issue.code}</code>
              </details>
            </div>
          </section>
        );
      })}
      {draft && (
        <div className="correction-save">
          <label>
            Причина исправления
            <textarea
              maxLength={2000}
              rows={2}
              required
              disabled={busy}
              value={reason}
              onChange={(e) => change({ ...state, reason: e.target.value })}
            />
          </label>
          {changed ? (
            <p role="alert">
              Версия изменилась. Сбросьте черновик и проверьте актуальные замечания.
            </p>
          ) : (
            <p className="subtle">
              {selected.length < review.fixes.length ? 'Остались неисправленные замечания. ' : ''}
              {order || cancellation
                ? 'Сохраним новую версию и повторим проверки. Решение останется за вами.'
                : form
                  ? 'Сохраним новую версию с цитатой и повторим проверки. Решение останется за вами.'
                  : 'Сохраним новую версию и повторим проверки. Сообщение гостю не отправится.'}
            </p>
          )}
          {error && <p role="alert">{error}</p>}
          <div className="inline">
            <button type="submit" disabled={!canSave}>
              Сохранить новую версию
            </button>
            <button
              type="button"
              className="text-button"
              disabled={busy}
              onClick={() => {
                setError('');
                onChange(null);
              }}
            >
              Сбросить правки
            </button>
          </div>
        </div>
      )}
    </form>
  );
}
