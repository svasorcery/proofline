import { useEffect, useRef, useState } from 'react';
import { api, ApiError, command, newKey } from './api';
import type { Capabilities, CaseSummary, ReplayOption, RunCreate } from './api-types';
import { ErrorNotice, Loading } from './shared';

type Attempt = { path: string; body: RunCreate; key: string };

// Only a deliberate action in this panel can start Live from the queue.
export function QueuePreparation({
  cases,
  onStarted,
}: {
  cases: CaseSummary[];
  onStarted: () => void;
}) {
  const [id, setId] = useState(cases[0]?.id ?? '');
  const selected = cases.find((c) => c.id === id);
  const base = '/cases/' + encodeURIComponent(id);
  const [mode, setMode] = useState<'replay' | 'live'>('replay');
  const [choice, setChoice] = useState('');
  const [available, setAvailable] = useState<{
    version: number;
    options: ReplayOption[];
    caps: Capabilities;
  } | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState<Attempt | null>(null);
  const [busy, setBusy] = useState(false);
  const saving = useRef(false);
  const version = selected?.version;
  useEffect(() => {
    if (!version || pending) return;
    const ac = new AbortController();
    const opts = { signal: ac.signal };
    Promise.all([
      api<ReplayOption[]>(base + '/replay-options', opts),
      api<Capabilities>(base + '/capabilities', opts),
    ])
      .then(([options, caps]) => {
        if (!ac.signal.aborted) setAvailable({ version, options, caps });
      })
      .catch((e: unknown) => {
        if (!ac.signal.aborted) setError(e);
      });
    return () => ac.abort();
  }, [base, version, pending]);
  async function submit(attempt: Attempt) {
    if (saving.current) return;
    saving.current = true;
    setBusy(true);
    setError(null);
    try {
      await command(attempt.path, 'POST', attempt.body, attempt.key);
      onStarted();
    } catch (e) {
      setError(e);
      setPending(e instanceof ApiError && e.outcomeUnknown ? attempt : null);
    } finally {
      saving.current = false;
      setBusy(false);
    }
  }
  const replay = available?.options.find((o) => o.replay_id === choice) ?? available?.options[0];
  return (
    <section className="form-surface stack" aria-label="Подготовка в фоне">
      <h2>Подготовка в фоне</h2>
      {pending ? (
        <>
          <p>Проверьте результат предыдущего запуска с тем же ключом.</p>
          <button disabled={busy} onClick={() => void submit(pending)}>
            Проверить результат запроса
          </button>
        </>
      ) : !cases.length ? (
        <p>На этой странице нет обращений без разбора.</p>
      ) : (
        <>
          <label>
            Обращение без разбора
            <select
              value={selected?.id ?? ''}
              disabled={busy}
              onChange={(event) => {
                setId(event.target.value);
                setChoice('');
                setAvailable(null);
                setMode('replay');
                setError(null);
              }}
            >
              {!selected && <option value="">Выберите обращение</option>}
              {cases.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.title}
                </option>
              ))}
            </select>
          </label>
          {selected && available?.version === selected.version ? (
            <>
              <label>
                Режим подготовки
                <select
                  value={mode}
                  disabled={busy}
                  onChange={(event) => setMode(event.target.value as 'replay' | 'live')}
                >
                  <option value="replay">Replay — сохранённая запись</option>
                  <option value="live" disabled={!available.caps.live_available}>
                    Live — новый вызов
                  </option>
                </select>
              </label>
              {mode === 'replay' && replay && (
                <label>
                  Запись Replay
                  <select
                    value={replay.replay_id}
                    disabled={busy}
                    onChange={(event) => setChoice(event.target.value)}
                  >
                    {available.options.map((o) => (
                      <option key={o.replay_id} value={o.replay_id}>
                        {o.condition} · {o.model}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <p>
                {mode === 'live'
                  ? 'Один новый запрос к провайдеру. Перед запуском проверьте состав источников и бюджет.'
                  : replay
                    ? 'Используем сохранённую запись без вызова модели. Решение останется за оператором.'
                    : 'Для этих материалов нет совместимой записи Replay. Проверьте источники в карточке.'}
              </p>
              <button
                disabled={busy || (mode === 'live' ? !available.caps.live_available : !replay)}
                onClick={() =>
                  void submit({
                    path: base + '/runs',
                    key: newKey(),
                    body: {
                      mode,
                      expected_case_version: selected.version,
                      ...(mode === 'replay' ? { replay_id: replay!.replay_id } : {}),
                    },
                  })
                }
              >
                {mode === 'live' ? 'Запустить Live в фоне' : 'Запустить Replay в фоне'}
              </button>
            </>
          ) : selected && !error ? (
            <Loading />
          ) : null}
        </>
      )}
      {error ? <ErrorNotice error={error} /> : null}
    </section>
  );
}
