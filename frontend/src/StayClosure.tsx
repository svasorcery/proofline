import { useState } from 'react';
import type { ProposalView } from './api-types';
import type { RelocationCommand } from './RelocationWork';

export function StayClosure({
  proposal,
  handoffId,
  disabled,
  onStep,
}: {
  proposal: ProposalView;
  handoffId: string;
  disabled: boolean;
  onStep: (command: RelocationCommand) => Promise<void>;
}) {
  const [version] = useState(proposal.case_version);
  const [verified, setVerified] = useState(false);
  const [note, setNote] = useState('');
  const [failed, setFailed] = useState(false);
  const changed = version !== proposal.case_version;
  const canClose = !disabled && !changed && verified && !!note.trim();
  return (
    <form
      className="decision-panel stack"
      aria-label="Закрытие без переселения"
      onSubmit={async (event) => {
        event.preventDefault();
        if (!canClose) return;
        setFailed(false);
        try {
          await onStep({
            action: 'close_without_relocation',
            handoff_id: handoffId,
            proposal_revision_id: proposal.id,
            expected_case_version: version,
            original_room_verified: true,
            note: note.trim(),
          });
        } catch {
          setFailed(true);
        }
      }}
    >
      <h3>Завершить обращение</h3>
      <label className="check">
        <input
          type="checkbox"
          checked={verified}
          disabled={disabled || changed}
          onChange={(e) => setVerified(e.target.checked)}
        />
        Проверил решение гостя. Исходный номер сохраняется, переселение не оформлено.
      </label>
      <label>
        Итог обращения
        <textarea
          value={note}
          rows={3}
          maxLength={2000}
          required
          disabled={disabled || changed}
          onChange={(e) => setNote(e.target.value)}
        />
      </label>
      <p className="subtle">
        После закрытия история останется доступна только для чтения. Бронь не изменится.
      </p>
      {changed && (
        <p role="alert">
          Обращение изменилось. Откройте актуальную версию и проверьте решение заново.
        </p>
      )}
      {failed && <p role="alert">Закрытие не подтверждено. Проверьте историю обращения.</p>}
      <button type="submit" disabled={!canClose}>
        Закрыть обращение без переселения
      </button>
    </form>
  );
}
