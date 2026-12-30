import { useState } from 'react';
import type { GuestReplyCreate, ProposalView } from './api-types';
import type { ReaderDocument } from './SourceReader';

export function GuestReplyForm({
  proposal,
  reply,
  busy,
  onSave,
  onCancel,
}: {
  proposal: ProposalView;
  reply: ReaderDocument;
  busy: boolean;
  onSave: (command: GuestReplyCreate) => Promise<void>;
  onCancel: () => void;
}) {
  const [version] = useState(proposal.case_version);
  const staying = !!proposal.room_decline_source_id;
  const [fragment, setFragment] = useState(reply.text);
  const [agreed, setAgreed] = useState(false);
  const [reason, setReason] = useState('');
  const [error, setError] = useState('');
  const changed = version !== proposal.case_version;
  const quote = fragment.trim();
  const unique =
    !!quote &&
    reply.text.includes(quote) &&
    reply.text.indexOf(quote) === reply.text.lastIndexOf(quote);
  const canSave = unique && agreed && !!reason.trim() && !busy && !changed;
  return (
    <form
      className="stack proposal-editor"
      aria-label="Уточнение условий гостя"
      onSubmit={async (event) => {
        event.preventDefault();
        if (!canSave) return;
        setError('');
        try {
          await onSave({
            expected_case_version: version,
            source_id: reply.source_id,
            source_version_id: reply.version_id,
            fragment: quote,
            consent: staying ? 'stay_original' : 'street_if_quiet',
            reason: reason.trim(),
          });
        } catch {
          setError('Сохранение не подтверждено. Проверьте сообщение над карточкой.');
        }
      }}
    >
      <div>
        <p className="eyebrow">Продолжение разбора</p>
        <h2>{staying ? 'Окончательный выбор гостя' : 'Ответ гостя'}</h2>
        <p>
          {staying
            ? 'Отказ от предложенного номера ещё не завершает обращение. Проверьте, что гость прямо решил остаться в исходном номере и больше не просит переселение.'
            : 'Раньше гость просил тихий номер с окнами во двор. Сверьте, что он прямо разрешил окна на улицу по этой брони.'}
        </p>
      </div>
      <label>
        Дословная цитата из ответа гостя
        <textarea
          value={fragment}
          rows={4}
          required
          onChange={(e) => {
            setFragment(e.target.value);
            setAgreed(false);
          }}
        />
      </label>
      {!unique && (
        <p role="alert">Оставьте фрагмент, который встречается в письме ровно один раз.</p>
      )}
      <label className="check">
        <input
          type="checkbox"
          checked={agreed}
          disabled={!unique || busy || changed}
          onChange={(e) => setAgreed(e.target.checked)}
        />
        {staying
          ? 'Гость решил остаться в исходном номере и прекратить подбор'
          : 'Гость согласен на окна на улицу, если номер тихий'}
      </label>
      <div className="notice" role="status">
        {staying ? (
          <>
            <strong>
              {agreed ? 'Переселение больше не требуется' : 'Нужен явный ответ гостя'}
            </strong>
            <p>
              Сначала сохраните и проверьте новую версию. Закрытие обращения выполняется отдельно,
              бронь сохраняется.
            </p>
          </>
        ) : (
          <>
            <strong>{agreed ? 'Осталось подтвердить тишину' : 'Согласие остаётся условным'}</strong>
            <p>
              Нужно новое предложение отеля с подтверждением тишины. Прежние номера остаются в
              истории.
            </p>
          </>
        )}
      </div>
      <label>
        Основание для новой версии
        <textarea
          required
          maxLength={2000}
          rows={2}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
      </label>
      {changed && (
        <p role="alert">
          Обращение изменилось. Откройте форму заново и проверьте актуальные данные.
        </p>
      )}
      {error && <p role="alert">{error}</p>}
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
