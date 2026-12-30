import { useState } from 'react';
import type { HotelReplyCreate, ProposalView } from './api-types';
import type { ReaderDocument } from './SourceReader';
import { label } from './labels';

type Condition = HotelReplyCreate['confirmed'][number];
const conditions: Condition[] = ['quiet_room', 'courtyard_windows'];

// Preview only. The server independently checks the selected literal passage.
function rooms(text: string) {
  const marker =
    /(?:№|(?<![\p{L}\p{N}_])(?:номер(?:а|е|у|ом)?|комнат[аыуе]))\s*([0-9]+)(?![\p{L}\p{N}_])/giu;
  return [...new Set(Array.from(text.matchAll(marker), (match) => match[1]))];
}

export function HotelReplyForm({
  proposal,
  reply,
  busy,
  onSave,
  onCancel,
}: {
  proposal: ProposalView;
  reply: ReaderDocument;
  busy: boolean;
  onSave: (command: HotelReplyCreate) => Promise<void>;
  onCancel: () => void;
}) {
  const [version] = useState(proposal.case_version);
  const [confirmed, setConfirmed] = useState<Condition[]>([]);
  const [unavailable, setUnavailable] = useState(false);
  const [step, setStep] = useState<HotelReplyCreate['next_step']>(null);
  const [fragment, setFragment] = useState(reply.text);
  const [continueOffer, setContinueOffer] = useState(false);
  const [reason, setReason] = useState('');
  const [error, setError] = useState('');
  const changed = version !== proposal.case_version;
  const quote = fragment.trim();
  const numbers = rooms(quote);
  const room = numbers.length === 1 ? numbers[0] : null;
  const previous = proposal.room_number;
  const allRooms = rooms(reply.text);
  const ambiguous =
    numbers.length > 1 ||
    (allRooms.length > 0 && !room) ||
    (!!room && !allRooms.includes(room)) ||
    (room?.length ?? 0) > 10;
  const prior = proposal.confirmed_room_conditions ?? [];
  const streetAllowed = !!proposal.street_consent_source_id;
  const canContinue = !streetAllowed && !!room && room === previous && prior.length === 1;
  const same = canContinue && continueOffer;
  const requested = conditions.filter(
    (key) => (!streetAllowed || key !== 'courtyard_windows') && (!same || !prior.includes(key)),
  );
  const other = proposal.body.follow_up.requirements.filter(
    (key) => key !== 'quiet_room' && key !== 'courtyard_windows',
  );
  const remaining = [...other, ...requested.filter((key) => !confirmed.includes(key))];
  const unique =
    quote.length > 0 &&
    reply.text.indexOf(quote) >= 0 &&
    reply.text.indexOf(quote) === reply.text.lastIndexOf(quote);
  const canSave =
    !busy &&
    !changed &&
    unique &&
    !!reason.trim() &&
    (unavailable ? !!step : !ambiguous && confirmed.length > 0);

  return (
    <form
      aria-label="Продолжение разбора"
      className="stack proposal-editor"
      onSubmit={async (event) => {
        event.preventDefault();
        if (!canSave) return;
        setError('');
        try {
          await onSave({
            expected_case_version: version,
            source_id: reply.source_id,
            source_version_id: reply.version_id,
            outcome: unavailable ? 'unavailable' : 'conditions',
            next_step: unavailable ? step : null,
            room_number: unavailable ? null : room,
            same_offer: !unavailable && same,
            confirmed: unavailable ? [] : confirmed,
            fragment: quote,
            reason: reason.trim(),
          });
        } catch {
          setError('Сохранение не подтверждено. Проверьте сообщение над карточкой.');
        }
      }}
    >
      <div>
        <p className="eyebrow">Продолжение разбора</p>
        <h2>Ответ отеля</h2>
        <p className="subtle">{reply.title}</p>
        {streetAllowed && <p>Гость допускает окна на улицу. Проверьте тишину для нового номера.</p>}
      </div>
      <label>
        Что ответил отель?
        <select
          value={unavailable ? 'unavailable' : 'conditions'}
          disabled={busy}
          onChange={(e) => {
            setUnavailable(e.target.value === 'unavailable');
            setConfirmed([]);
            setContinueOffer(false);
            setStep(null);
            setReason('');
          }}
        >
          <option value="conditions">Подтвердил условия по номеру</option>
          <option value="unavailable">Подходящих номеров нет</option>
        </select>
      </label>
      <p className="subtle">
        {unavailable
          ? 'Убедитесь, что отель прямо сообщил об отсутствии подходящих номеров. Если наличие ещё уточняют, оставьте запрос открытым.'
          : 'Оставьте цитату об одном варианте размещения. Если известен номер комнаты, включите его в цитату.'}
      </p>
      <label>
        Дословная цитата из ответа
        <textarea
          value={fragment}
          onChange={(e) => {
            setFragment(e.target.value);
            setContinueOffer(false);
            setConfirmed([]);
            setStep(null);
          }}
          rows={5}
          required
        />
      </label>
      {!unique ? (
        <p role="alert">Оставьте фрагмент, который встречается в письме ровно один раз.</p>
      ) : null}
      {unavailable ? (
        <>
          <div className="notice warning" role="status">
            <strong>Переселение по этому предложению недоступно</strong>
            <p>
              Условия гостя сохраняются. Прежние подтверждения{previous ? ' по № ' + previous : ''}{' '}
              останутся в истории.
            </p>
            <p>Повторно запрашивать подтверждения по этому варианту не нужно.</p>
          </div>
          <label>
            Следующий шаг оператора
            <select
              value={step ?? ''}
              required
              disabled={busy}
              onChange={(e) => {
                const value = e.target.value;
                setStep(value === 'consult_guest' || value === 'find_alternative' ? value : null);
              }}
            >
              <option value="">Выберите действие</option>
              <option value="find_alternative">{label('find_alternative')}</option>
              <option value="consult_guest">{label('consult_guest')}</option>
            </select>
          </label>
        </>
      ) : (
        <>
          {unique && ambiguous ? (
            <div className="notice warning" role="alert">
              <strong>Уточните, о какой комнате идёт речь</strong>
              <p>Оставьте в цитате один номер комнаты и относящиеся к нему условия.</p>
            </div>
          ) : unique ? (
            <div className={prior.length && !same ? 'notice warning' : 'notice'}>
              <strong>{room ? 'Номер № ' + room : 'Комната без номера в цитате'}</strong>
              {canContinue ? (
                <label className="check">
                  <input
                    type="checkbox"
                    checked={same}
                    onChange={(e) => {
                      setContinueOffer(e.target.checked);
                      setConfirmed([]);
                    }}
                  />
                  Это то же предложение по той же брони и в том же корпусе
                </label>
              ) : null}
              {same ? (
                <p>
                  Уже проверено для № {room} — {prior.map(label).join(', ').toLowerCase()}.
                </p>
              ) : prior.length ? (
                <p>
                  Начинаем проверку заново. Прежние подтверждения
                  {previous ? ' по № ' + previous : ''} останутся в истории.
                </p>
              ) : !room && !streetAllowed ? (
                <p>Без номера комнаты оба условия нужно подтвердить одной цитатой.</p>
              ) : null}
            </div>
          ) : null}
          <fieldset className="stack" disabled={busy || ambiguous || !unique}>
            <legend>Что подтверждает эта цитата?</legend>
            {requested.map((key) => {
              return (
                <label key={key} className="check">
                  <input
                    type="checkbox"
                    checked={confirmed.includes(key)}
                    onChange={(event) =>
                      setConfirmed(
                        event.target.checked
                          ? [...confirmed, key]
                          : confirmed.filter((c) => c !== key),
                      )
                    }
                  />
                  {label(key)}
                </label>
              );
            })}
          </fieldset>
          <div className="notice" role="status">
            <strong>
              {remaining.length
                ? 'Осталось запросить у клиента'
                : 'Все запрошенные условия отмечены'}
            </strong>
            {remaining.length ? (
              <ul className="requirements">
                {remaining.map((key) => (
                  <li key={key}>{label(key)}</li>
                ))}
              </ul>
            ) : null}
            <p>
              {remaining.length
                ? 'Отметьте только те условия, которые подтверждает письмо.'
                : streetAllowed
                  ? 'Тишина подтверждена. Передача на переселение доступна после проверки разбора.'
                  : 'Когда подтверждены оба условия, согласие гостя действительно. Передача на переселение доступна после подтверждения разбора.'}
            </p>
          </div>
        </>
      )}
      <label>
        Основание для новой версии
        <textarea
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          maxLength={2000}
          rows={2}
          required
        />
      </label>
      {changed ? (
        <p role="alert">
          Обращение изменилось. Сверьте черновик с новыми данными и откройте форму заново.
        </p>
      ) : null}
      {error ? <p role="alert">{error}</p> : null}
      <div className="inline">
        <button type="submit" disabled={!canSave}>
          Сохранить новую версию
        </button>
        <button type="button" className="secondary" disabled={busy} onClick={onCancel}>
          Отменить
        </button>
      </div>
    </form>
  );
}
