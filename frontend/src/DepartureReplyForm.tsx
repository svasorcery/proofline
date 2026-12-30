import { useState } from 'react';
import { ApiError } from './api';
import type { DepartureReplyCreate, ProposalView } from './api-types';
import { label } from './labels';
import type { ReaderDocument } from './SourceReader';

type Assessment = DepartureReplyCreate['assessment'];

export function DepartureReplyForm({
  proposal,
  reply,
  busy,
  onSave,
  onCancel,
}: {
  proposal: ProposalView;
  reply: ReaderDocument;
  busy: boolean;
  onSave: (command: DepartureReplyCreate) => Promise<void>;
  onCancel: () => void;
}) {
  const [version] = useState(proposal.case_version);
  const [assessment, setAssessment] = useState<Assessment | ''>('');
  const [reason, setReason] = useState('');
  const [error, setError] = useState('');
  const changed = proposal.case_version !== version;
  const offered = proposal.body.timeline.find((e) => e.event_type === 'alternative_offered');
  return (
    <form
      className="stack proposal-editor"
      aria-label="Ответ о переносе выезда"
      onSubmit={async (e) => {
        e.preventDefault();
        if (!assessment || !reason.trim() || busy || changed) return;
        setError('');
        try {
          await onSave({
            expected_case_version: version,
            source_id: reply.source_id,
            source_version_id: reply.version_id,
            assessment,
            reason: reason.trim(),
          });
        } catch (e) {
          setError(
            e instanceof ApiError
              ? label(e.code)
              : 'Не удалось сохранить ответ. Проверьте состояние обращения.',
          );
        }
      }}
    >
      <div>
        <p className="eyebrow">Продолжение без вызова модели</p>
        <h2>Ответ о переносе выезда</h2>
        <p>
          Проверьте отправителя, бронь и время выезда. Прочитайте ответ целиком, включая оговорки.
        </p>
      </div>
      {offered && (
        <div>
          <strong>Предложение поставщика</strong>
          <p>{offered.evidence.flatMap((item) => item.fragments).join(' ')}</p>
        </div>
      )}
      <div className="notice">
        <strong>{reply.title}</strong>
        <pre>{reply.text}</pre>
      </div>
      <label>
        Как ответил клиент
        <select
          value={assessment}
          required
          disabled={busy || changed}
          onChange={(e) => {
            setAssessment(e.target.value as Assessment | '');
            setError('');
          }}
        >
          <option value="">Выберите результат проверки</option>
          <option value="unconfirmed">Ответ неоднозначный</option>
          <option value="conditional">Согласен при условии</option>
          <option value="not_accepted">Отказался от переноса</option>
          <option value="confirmed">Явно согласен на новое время</option>
        </select>
      </label>
      {assessment && (
        <p className="subtle" role="status">
          {assessment === 'confirmed'
            ? 'Нужен прямой ответ с предложенным временем выезда. Если в ответе есть оговорки, подтвердить согласие не получится.'
            : assessment === 'not_accepted'
              ? 'Проверьте, что клиент прямо отказался от предложенного варианта.'
              : 'Согласие останется неподтверждённым. Следующий шаг — уточнить у клиента, согласен ли он на предложенное время.'}
        </p>
      )}
      <label>
        Основание для новой версии
        <textarea
          rows={2}
          maxLength={2000}
          required
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
      </label>
      {changed && <p role="alert">Обращение изменилось. Откройте ответ заново.</p>}
      {error && <p role="alert">{error}</p>}
      <div className="inline">
        <button disabled={busy || !assessment || !reason.trim() || changed}>
          Сохранить новую версию
        </button>
        <button type="button" className="secondary" disabled={busy} onClick={onCancel}>
          Отменить
        </button>
      </div>
    </form>
  );
}
