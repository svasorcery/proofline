import { useEffect, useState } from 'react';
import { api, command } from './api';
import { QueuePreparation } from './QueuePreparation';
import type { CasePage, CaseDetail, Capabilities, FactKey } from './api-types';
import { label, relocationStage } from './labels';
import { ErrorNotice, Loading, Status, timestamp } from './shared';

const statuses = [
  'unanalysed',
  'needs_operator_review',
  'blocked_for_approval',
  'approved',
  'rejected',
  'stale',
  'needs_revalidation',
  'closed',
];

export function CaseList() {
  const relocationQueue = new URLSearchParams(window.location.search).get('queue') === 'relocation';
  const [status, setStatus] = useState(
    new URLSearchParams(window.location.search).get('status') === 'closed' ? 'closed' : '',
  );
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState<CasePage | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [refresh, setRefresh] = useState(0);
  const [create, setCreate] = useState(false);
  const [prepare, setPrepare] = useState(false);
  const pending = page?.items.filter((c) => c.status === 'unanalysed' && !c.analysis_running) ?? [];
  const running = page?.items.some((c) => c.analysis_running);
  useEffect(() => {
    if (!page || error || relocationQueue) return;
    const timer = window.setTimeout(() => setRefresh((n) => n + 1), running ? 1200 : 10000);
    return () => window.clearTimeout(timer);
  }, [page, error, relocationQueue, running]);
  useEffect(() => {
    const controller = new AbortController();
    const query = new URLSearchParams({ limit: '20', offset: String(offset) });
    if (status) query.set('status', status);
    if (relocationQueue) query.set('relocation_only', 'true');
    api<CasePage>(`/cases?${query}`, {
      signal: controller.signal,
    })
      .then((data) => {
        if (!controller.signal.aborted) {
          setPage(data);
          setError(null);
        }
      })
      .catch((e: unknown) => {
        if (!controller.signal.aborted) setError(e);
      });
    return () => controller.abort();
  }, [status, offset, refresh, relocationQueue]);
  return (
    <main id="main" className="page list-page">
      <div className="page-heading">
        <div>
          <p className="eyebrow">Рабочая очередь</p>
          <h1>{relocationQueue ? 'Оформление переселения' : 'Обращения'}</h1>
          <a href={relocationQueue ? '/' : '/?queue=relocation'}>
            {relocationQueue ? '← Все обращения' : 'Оформление переселения →'}
          </a>
        </div>
        {!relocationQueue ? (
          <div className="inline">
            {(prepare || pending.length > 0) && (
              <button className="secondary" onClick={() => setPrepare(!prepare)}>
                {prepare ? 'Закрыть подготовку' : 'Подготовить разбор'}
              </button>
            )}
            <button onClick={() => setCreate(!create)} className="button">
              {create ? 'Закрыть форму' : '+ Новое обращение'}
            </button>
          </div>
        ) : null}
      </div>
      {create ? <CreateCase /> : null}
      {prepare && (
        <QueuePreparation
          cases={pending}
          onStarted={() => {
            setPrepare(false);
            setRefresh((n) => n + 1);
          }}
        />
      )}
      <div className="list-toolbar">
        <label className="filter-label">
          Статус
          <select
            value={status}
            onChange={(e) => {
              setStatus(e.target.value);
              setOffset(0);
              setPage(null);
            }}
          >
            <option value="">{relocationQueue ? 'Открытые обращения' : 'Все обращения'}</option>
            {statuses.map((s) => (
              <option key={s} value={s}>
                {label(s)}
              </option>
            ))}
          </select>
        </label>
        <button className="secondary" onClick={() => setRefresh((n) => n + 1)}>
          Обновить
        </button>
        <span className="subtle">
          {page ? `Всего обращений — ${page.total}` : 'Загрузка очереди'}
        </span>
      </div>
      {error ? <ErrorNotice error={error} /> : null}
      {!page && !error ? <Loading /> : null}
      {page ? (
        <>
          <div className="case-table" role="table" aria-label="Обращения">
            <div className="case-row table-heading" role="row">
              <span role="columnheader">Обращение</span>
              <span role="columnheader">Статус</span>
              <span role="columnheader">{relocationQueue ? 'Передано' : 'Изменено'}</span>
              <span />
            </div>
            {page.items.map((c) => (
              <a
                href={`/cases/${encodeURIComponent(c.id)}`}
                className="case-row"
                role="row"
                key={c.id}
              >
                <div role="cell">
                  <span className="case-id">
                    {/^[VNH]\d{2}[A-Z]?$/.test(c.id) ? c.id : 'Учебное'}
                  </span>
                  <strong>{c.title}</strong>
                  {c.latest_run_status === 'succeeded' && !c.current_proposal_revision_id && (
                    <p className="queue-hint">Обращение изменилось. Проверьте версию в истории.</p>
                  )}
                  {!relocationQueue && c.review_hint && (
                    <p className="queue-hint">{c.review_hint}</p>
                  )}
                </div>
                <div role="cell">
                  {(!c.analysis_running || c.current_proposal_revision_id) && (
                    <Status status={c.status} />
                  )}
                  {!!c.blocking_issue_count && (
                    <div className="queue-blocked">
                      Замечаний для исправления · {c.blocking_issue_count}
                    </div>
                  )}
                  {!relocationQueue &&
                    c.latest_run_status === 'failed' &&
                    c.status !== 'closed' && (
                      <div className="queue-blocked">Последний запуск не удался</div>
                    )}
                  {c.status === 'closed' &&
                    c.relocation_history?.at(-1)?.action === 'close_without_relocation' && (
                      <div className="subtle">Без переселения · исходный номер сохранён</div>
                    )}
                  {c.hotel_next_step ? (
                    <div className="subtle">{label(c.hotel_next_step)}</div>
                  ) : null}
                  {c.relocation && c.status !== 'closed' ? (
                    <div className="subtle">
                      {c.relocation.return_revision_id
                        ? 'Оформление остановлено · возвращено оператору'
                        : c.relocation.proposal_revision_id === c.current_proposal_revision_id &&
                            c.status === 'approved'
                          ? relocationStage(c.relocation_history ?? [])
                          : 'Передано ранее · нужна сверка'}
                    </div>
                  ) : null}
                  {c.analysis_running ? (
                    <span className="running" role="status">
                      Готовится в фоне
                    </span>
                  ) : null}
                </div>
                <time
                  role="cell"
                  dateTime={
                    relocationQueue && c.relocation ? c.relocation.created_at : c.updated_at
                  }
                >
                  {timestamp(
                    relocationQueue && c.relocation ? c.relocation.created_at : c.updated_at,
                  )}
                </time>
                <span aria-hidden="true" className="row-arrow">
                  ↗
                </span>
              </a>
            ))}
          </div>
          {page.items.length === 0 ? (
            <div className="empty">
              <h2>Здесь пока нет обращений</h2>
              <p>
                {relocationQueue
                  ? 'Проверьте выбранный статус. Завершённые переселения доступны по фильтру «Закрыто».'
                  : 'Выберите другой статус или создайте учебное обращение.'}
              </p>
            </div>
          ) : null}
          <nav className="pagination" aria-label="Страницы">
            <button
              className="secondary"
              disabled={offset === 0}
              onClick={() => {
                setOffset(Math.max(0, offset - 20));
                setPage(null);
              }}
            >
              Назад
            </button>
            <span>
              {offset + 1}–{offset + page.items.length} из {page.total}
            </span>
            <button
              className="secondary"
              disabled={offset + 20 >= page.total}
              onClick={() => {
                setOffset(offset + 20);
                setPage(null);
              }}
            >
              Далее
            </button>
          </nav>
        </>
      ) : null}
    </main>
  );
}

function CreateCase() {
  const [caps, setCaps] = useState<Capabilities | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [facts, setFacts] = useState<FactKey[]>([]);
  useEffect(() => {
    const ac = new AbortController();
    api<Capabilities>('/capabilities', { signal: ac.signal })
      .then(setCaps)
      .catch((e: unknown) => {
        if (!ac.signal.aborted) setError(e);
      });
    return () => ac.abort();
  }, []);
  return (
    <form
      className="form-surface stack"
      onSubmit={async (e) => {
        e.preventDefault();
        if (busy) return;
        setBusy(true);
        const data = new FormData(e.currentTarget);
        try {
          const c = await command<CaseDetail>('/cases', 'POST', {
            title: data.get('title'),
            user_text: data.get('user_text'),
            requested_fact_keys: facts,
          });
          window.location.assign(`/cases/${encodeURIComponent(c.id)}`);
        } catch (err) {
          setError(err);
          setBusy(false);
        }
      }}
    >
      <h2>Новое учебное обращение</h2>
      <p className="subtle">Для произвольного текста может не быть совместимой записи Replay.</p>
      <label>
        Название
        <input name="title" required maxLength={200} />
      </label>
      <label>
        Текст обращения
        <textarea
          name="user_text"
          required
          maxLength={caps?.limits.user_characters ?? 8000}
          rows={4}
        />
      </label>
      <fieldset>
        <legend>Проверяемые факты</legend>
        {caps?.fact_keys.map((key) => (
          <label className="checkbox" key={key}>
            <input
              type="checkbox"
              checked={facts.includes(key)}
              onChange={(e) =>
                setFacts(e.target.checked ? [...facts, key] : facts.filter((f) => f !== key))
              }
            />
            {label(key)}
          </label>
        ))}
      </fieldset>
      {error ? <ErrorNotice error={error} /> : null}
      <button className="button" disabled={busy || !caps}>
        {busy ? 'Создание…' : 'Создать обращение'}
      </button>
    </form>
  );
}
