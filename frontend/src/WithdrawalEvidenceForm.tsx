import { useEffect, useState } from 'react';
import { api, ApiError } from './api';
import type {
  ProposalView,
  SourceView,
  SourceVersionView,
  WithdrawalEvidenceCreate,
} from './api-types';
import { label } from './labels';
import { ErrorNotice, Loading } from './shared';

type Document = { id: string; version: string; title: string; text: string };

export function WithdrawalEvidenceForm({
  proposal,
  sources,
  busy,
  onSave,
  onCancel,
}: {
  proposal: ProposalView;
  sources: SourceView[];
  busy: boolean;
  onSave: (command: WithdrawalEvidenceCreate) => Promise<void>;
  onCancel: () => void;
}) {
  const [version] = useState(proposal.case_version);
  const [documents, setDocuments] = useState<Document[] | null>(null);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [original, setOriginal] = useState('');
  const [receipt, setReceipt] = useState('');
  const [verified, setVerified] = useState(false);
  const [reason, setReason] = useState('');
  const [error, setError] = useState('');
  const changed = version !== proposal.case_version;
  const hasLetter = !!(original || proposal.withdrawal_original_id);
  const hasReceipt = !!(receipt || proposal.withdrawal_receipt_id);
  const complete = hasLetter && hasReceipt;
  const canSave = (original || receipt) && verified && reason.trim() && !busy && !changed;
  const cancellation = proposal.body.timeline.find((e) => e.event_type === 'supplier_cancelled');
  useEffect(() => {
    const ac = new AbortController();
    const available = sources.filter(
      (s) =>
        proposal.withdrawal_source_ids?.includes(s.source_id) && s.included && s.current_version_id,
    );
    Promise.all(
      available.map(async (s) => {
        const file = await api<SourceVersionView>(
          `/cases/${encodeURIComponent(proposal.case_id)}/sources/${encodeURIComponent(s.source_id)}/versions/${encodeURIComponent(s.current_version_id!)}`,
          { signal: ac.signal },
        );
        return { id: s.source_id, title: s.title, version: file.id, text: file.text };
      }),
    )
      .then((files) => {
        if (!ac.signal.aborted) setDocuments(files);
      })
      .catch((e: unknown) => {
        if (!ac.signal.aborted) setLoadError(e);
      });
    return () => ac.abort();
  }, [proposal, sources]);

  function field(
    title: string,
    previous: string | null | undefined,
    id: string,
    select: (id: string) => void,
  ) {
    const saved = proposal.snapshot.catalog.find((s) => s.source_id === previous);
    const file = saved ?? documents?.find((d) => d.id === id);
    return (
      <div className="stack">
        {saved ? (
          <strong>{title} · проверено ранее</strong>
        ) : (
          <label>
            {title}
            <select
              value={id}
              disabled={changed || busy}
              onChange={(e) => {
                select(e.target.value);
                setVerified(false);
                setError('');
              }}
            >
              <option value="">Пока нет подтверждения</option>
              {documents?.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.title}
                </option>
              ))}
            </select>
          </label>
        )}
        {file && (
          <div className="notice">
            <strong>{file.title}</strong>
            <pre>{file.text}</pre>
          </div>
        )}
      </div>
    );
  }
  function reference(id: string) {
    const file = documents?.find((d) => d.id === id);
    return file ? { source_id: file.id, source_version_id: file.version } : null;
  }

  return (
    <form
      className="stack proposal-editor"
      aria-label="Проверка отказа клиента"
      onSubmit={async (e) => {
        e.preventDefault();
        if (!canSave) return;
        setError('');
        try {
          await onSave({
            expected_case_version: version,
            original: reference(original),
            receipt: reference(receipt),
            verified,
            reason: reason.trim(),
          });
        } catch (e) {
          setError(
            e instanceof ApiError
              ? label(e.code)
              : 'Не удалось сохранить версию. Проверьте состояние обращения.',
          );
        }
      }}
    >
      <div>
        <p className="eyebrow">Продолжение без вызова модели</p>
        <h2>Письмо клиента и доставка</h2>
        <p>
          Поставщик отменил бронирование <strong>{cancellation?.time.value}</strong>. Сверьте текст
          отказа и время получения письма поставщиком. Можно сохранить один документ и вернуться
          позже.
        </p>
      </div>
      {loadError ? (
        <ErrorNotice error={loadError} />
      ) : !documents ? (
        <Loading />
      ) : (
        <>
          {field('Оригинал письма', proposal.withdrawal_original_id, original, setOriginal)}
          {field('Подтверждение доставки', proposal.withdrawal_receipt_id, receipt, setReceipt)}
          <p className="subtle">
            В письме нужны строка Date и текст отказа. В квитанции найдите строку «Получено
            поставщиком» или «Received by supplier». Обе отметки должны содержать дату, время и
            часовой пояс в формате ISO 8601. Для двух документов нужен одинаковый Message-ID. Если
            обе отметки в одном документе, выберите его в обоих полях.
          </p>
          <label className="check">
            <input
              type="checkbox"
              checked={verified}
              disabled={(!original && !receipt) || busy || changed}
              onChange={(e) => setVerified(e.target.checked)}
            />
            {complete
              ? 'Клиент явно отказался от этой поездки. Квитанция подтверждает получение именно этого письма поставщиком.'
              : hasReceipt
                ? 'Квитанция подтверждает доставку поставщику по этой брони. Содержание письма ещё не проверено.'
                : 'В оригинале клиент явно отказался от поездки по этой брони.'}
          </label>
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
        </>
      )}
      {changed && <p role="alert">Обращение изменилось. Откройте форму заново.</p>}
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
