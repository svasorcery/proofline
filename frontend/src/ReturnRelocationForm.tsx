import { useState } from 'react';
import type { ProposalView, ReturnRelocation } from './api-types';
import type { ReaderDocument } from './SourceReader';

export function ReturnRelocationForm({
  proposal,
  reply,
  handoffId,
  busy,
  onSave,
  onCancel,
}: {
  proposal: ProposalView;
  reply: ReaderDocument;
  handoffId: string;
  busy: boolean;
  onSave: (command: ReturnRelocation) => Promise<void>;
  onCancel: () => void;
}) {
  const [version] = useState(proposal.case_version);
  const [text, setText] = useState(reply.text);
  const [note, setNote] = useState('');
  const [checked, setChecked] = useState(false);
  const [failed, setFailed] = useState(false);
  const fragment = text.trim();
  const unique =
    !!fragment &&
    reply.text.includes(fragment) &&
    reply.text.indexOf(fragment) === reply.text.lastIndexOf(fragment);
  const changed =
    version !== proposal.case_version || !proposal.return_source_ids?.includes(reply.source_id);
  const canSave = !busy && !changed && unique && checked && !!note.trim();
  const room = proposal.room_number;
  return (
    <form
      aria-label="Возврат оператору"
      className="stack proposal-editor"
      onSubmit={async (event) => {
        event.preventDefault();
        if (!canSave) return;
        setFailed(false);
        try {
          await onSave({
            action: 'return',
            expected_case_version: version,
            handoff_id: handoffId,
            source_id: reply.source_id,
            source_version_id: reply.version_id,
            fragment,
            guest_declined: true,
            note: note.trim(),
          });
        } catch {
          setFailed(true);
        }
      }}
    >
      <div>
        <p className="eyebrow">Проверка сообщения гостя</p>
        <h2>Остановить оформление{room ? ' в № ' + room : ''}</h2>
        <p>Проверьте бронь и предложение. Отказ от этого номера не означает отмену всей брони.</p>
      </div>
      <label>
        Цитата с отказом гостя
        <textarea
          value={text}
          rows={4}
          required
          onChange={(e) => {
            setText(e.target.value);
            setChecked(false);
          }}
        />
      </label>
      {!unique && (
        <p role="alert">Оставьте фрагмент, который встречается в письме ровно один раз.</p>
      )}
      {room && (
        <p className="subtle">Включите в цитату обозначение комнаты, например «№ {room}».</p>
      )}
      <label className="check">
        <input
          type="checkbox"
          checked={checked}
          disabled={busy || changed || !unique}
          onChange={(e) => setChecked(e.target.checked)}
        />
        Гость отказался от переселения{room ? ' в № ' + room : ' по переданному предложению'}
      </label>
      <label>
        Причина возврата оператору
        <textarea
          rows={3}
          value={note}
          maxLength={2000}
          required
          onChange={(e) => setNote(e.target.value)}
        />
      </label>
      <div className="notice warning">
        Задание уйдёт из очереди переселений. Оператор получит новую версию на проверку. Обращение
        останется открытым.
      </div>
      {changed && (
        <p role="alert">
          Данные изменились. Откройте актуальное сообщение и сверьте отказ ещё раз.
        </p>
      )}
      {failed && <p role="alert">Возврат не подтверждён. Проверьте сообщение над карточкой.</p>}
      <div className="inline">
        <button type="submit" disabled={!canSave}>
          Остановить оформление и вернуть оператору
        </button>
        <button type="button" className="secondary" disabled={busy} onClick={onCancel}>
          Назад
        </button>
      </div>
    </form>
  );
}
