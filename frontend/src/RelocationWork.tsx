import { useState } from 'react';
import type { paths, RelocationStepView, RelocationView } from './api-types';
import { relocationStage } from './labels';
import { timestamp } from './shared';

export type RelocationCommand =
  paths['/api/v1/cases/{case_id}/relocation/steps']['post']['requestBody']['content']['application/json'];

type Props = {
  onGuestMessage?: (text: string, version: number) => Promise<void>;
  streetAllowed?: boolean;
  roomNumber?: string | null;
  handoff: RelocationView;
  history: RelocationStepView[];
  current: boolean;
  version: number;
  disabled: boolean;
  onStep: (command: RelocationCommand) => Promise<void>;
};

function stepTitle(step: RelocationStepView) {
  switch (step.action) {
    case 'claim':
      return 'Взято в работу';
    case 'return':
      return 'Оформление остановлено по отказу гостя';
    case 'arrange':
      return 'Переселение оформлено';
    case 'record':
      return step.outcome === 'completed' ? 'Переселение подтверждено' : 'Требуется сверка';
    case 'close':
      return 'Обращение закрыто';
    case 'close_without_relocation':
      return 'Оператор закрыл обращение без переселения';
  }
}

export function RelocationWork({
  handoff,
  history,
  current,
  version,
  disabled,
  onStep,
  roomNumber,
  streetAllowed,
  onGuestMessage,
}: Props) {
  const [message, setMessage] = useState<string | null>(null);
  const [manualDestination, setDestination] = useState('');
  const destination = roomNumber ? 'Номер № ' + roomNumber : manualDestination;
  const [verified, setVerified] = useState(false);
  const [outcome, setOutcome] = useState<NonNullable<RelocationStepView['outcome']> | ''>('');
  const [note, setNote] = useState('');
  const [error, setError] = useState(false);
  const [expected, setExpected] = useState(version);
  const last = history.at(-1);
  const stayed = last?.action === 'close_without_relocation';
  const closed = last?.action === 'close' || stayed;
  const returned = last?.action === 'return';
  const canStop = !last || last.action === 'claim';
  const changed = version !== expected;
  const blocked = disabled || changed || !current;

  async function submit(command: RelocationCommand) {
    if (blocked) return;
    setError(false);
    try {
      await onStep(command);
    } catch {
      setError(true);
    }
  }

  function actions() {
    if (closed || returned) return null;
    if (!current)
      return (
        <p role="alert">
          {canStop
            ? 'Условия передачи изменились. Сверьте обращение с переданной версией.'
            : 'Переселение уже оформлено. Сверьте результат по номеру оформления. Автоматической отмены нет.'}
        </p>
      );
    if (message !== null && onGuestMessage && canStop) {
      return (
        <form
          className="stack"
          onSubmit={async (event) => {
            event.preventDefault();
            if (blocked || !message.trim()) return;
            setError(false);
            try {
              await onGuestMessage(message.trim(), expected);
              setMessage(null);
            } catch {
              setError(true);
            }
          }}
        >
          <label>
            Сообщение гостя
            <textarea
              rows={4}
              value={message}
              required
              disabled={disabled}
              onChange={(event) => setMessage(event.target.value)}
            />
          </label>
          <p>
            Сохраните исходное письмо. После сохранения оформление будет заблокировано до проверки
            отказа.
          </p>
          <div className="inline">
            <button type="submit" disabled={blocked || !message.trim()}>
              Сохранить сообщение гостя
            </button>
            <button
              type="button"
              className="secondary"
              disabled={disabled}
              onClick={() => setMessage(null)}
            >
              Отменить ввод
            </button>
          </div>
        </form>
      );
    }
    if (!last)
      return (
        <button
          disabled={blocked}
          onClick={() => void submit({ action: 'claim', expected_case_version: expected })}
        >
          Взять в работу
        </button>
      );
    if (last.action === 'claim')
      return (
        <form
          className="stack"
          onSubmit={(event) => {
            event.preventDefault();
            if (verified && destination.trim())
              void submit({
                action: 'arrange',
                expected_case_version: expected,
                destination: destination.trim(),
                conditions_verified: verified,
              });
          }}
        >
          <label>
            Куда переселяем гостя
            <input
              value={destination}
              readOnly={!!roomNumber}
              onChange={(e) => setDestination(e.target.value)}
              placeholder="Корпус и номер комнаты"
              maxLength={200}
              disabled={disabled}
              required
            />
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={verified}
              onChange={(e) => setVerified(e.target.checked)}
              disabled={disabled}
              required
            />
            Сверил размещение с ответом отеля.{' '}
            {streetAllowed
              ? 'Номер тихий. Гость допускает окна на улицу.'
              : 'Номер тихий, окна выходят во двор.'}
          </label>
          <p className="subtle">
            Proofline присвоит учебный номер оформления. Бронь в системе отеля не изменится.
          </p>
          <button type="submit" disabled={blocked || !destination.trim() || !verified}>
            Оформить переселение
          </button>
        </form>
      );
    if (last.outcome === 'completed')
      return (
        <>
          <p>
            Проверьте записанный результат. После закрытия история останется доступна для чтения.
          </p>
          <button
            disabled={blocked}
            onClick={() => void submit({ action: 'close', expected_case_version: expected })}
          >
            Закрыть обращение
          </button>
        </>
      );
    return (
      <form
        className="stack"
        onSubmit={(event) => {
          event.preventDefault();
          if (outcome && note.trim())
            void submit({
              action: 'record',
              expected_case_version: expected,
              outcome,
              note: note.trim(),
            });
        }}
      >
        <label>
          Результат переселения
          <select
            value={outcome}
            onChange={(e) => setOutcome(e.target.value as typeof outcome)}
            disabled={disabled}
            required
          >
            <option value="">Выберите результат</option>
            <option value="completed">Переселение подтверждено</option>
            <option value="needs_attention">Требуется сверка</option>
          </select>
        </label>
        <label>
          Комментарий исполнителя
          <textarea
            value={note}
            onChange={(e) => setNote(e.target.value)}
            rows={3}
            maxLength={2000}
            disabled={disabled}
            required
          />
        </label>
        <button type="submit" disabled={blocked || !outcome || !note.trim()}>
          Зафиксировать результат
        </button>
      </form>
    );
  }

  return (
    <section className="relocation-work stack" aria-label="Оформление переселения">
      <div>
        <p className="eyebrow">
          {stayed ? 'История обращения' : 'Передано на оформление переселения'}
        </p>
        <small className="subtle">
          {handoff.actor} · {timestamp(handoff.created_at)}
        </small>
        <h3>{relocationStage(history)}</h3>
      </div>
      {history.length > 0 ? (
        <ol className="relocation-log">
          {history.map((step) => (
            <li key={step.id}>
              <strong>{stepTitle(step)}</strong>
              <small>
                {step.actor} · {timestamp(step.created_at)}
              </small>
              {step.reference ? (
                <p>
                  {step.destination} · <code>{step.reference}</code>
                </p>
              ) : null}
              {step.note ? <p>{step.note}</p> : null}
            </li>
          ))}
        </ol>
      ) : null}
      {actions()}
      {canStop && current && onGuestMessage && message === null && (
        <button
          type="button"
          className="secondary"
          disabled={blocked}
          onClick={() => {
            setVerified(false);
            setMessage('');
          }}
        >
          Гость отказался от переселения
        </button>
      )}
      {changed && !closed && current ? (
        <button className="secondary" disabled={disabled} onClick={() => setExpected(version)}>
          Сверил обновлённые данные
        </button>
      ) : null}
      {error ? <p role="alert">Проверьте состояние обращения и сообщение над карточкой.</p> : null}
      {stayed ? (
        <a href="/?status=closed">Закрытые обращения →</a>
      ) : returned ? (
        <a href="/">Открыть очередь оператора →</a>
      ) : (
        <a href={closed ? '/?queue=relocation&status=closed' : '/?queue=relocation'}>
          {closed ? 'Закрытые обращения →' : 'Открыть очередь переселений →'}
        </a>
      )}
    </section>
  );
}
