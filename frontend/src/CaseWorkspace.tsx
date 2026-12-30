import { useEffect, useMemo, useRef, useState } from 'react';
import { api, ApiError, command, newKey } from './api';
import type {
  AssemblyOutput,
  CaseDetail,
  Capabilities,
  ProposalView,
  ReplayOption,
  RunView,
  SnapshotSource,
  SpanView,
  SourceView,
  SourceVersionView,
} from './api-types';
import { CaseInput, CustomerQuestion } from './CaseInput';
import { citationTitle } from './citations';
import { DecisionForm } from './DecisionForm';
import { DeliveryComparison } from './DeliveryComparison';
import { DepartureReplyForm } from './DepartureReplyForm';
import { GuestReplyForm } from './GuestReplyForm';
import { ReviewCorrections, type ReviewDraft } from './ReviewCorrections';
import {
  cancellationReview,
  formReview,
  hotelReview,
  orderReview,
  releaseProof,
  releaseReview,
  timeProof,
} from './reviewFixes';
import { reviewSource } from './reviewSource';
import { HotelReplyForm } from './HotelReplyForm';
import { ProposalEditor } from './ProposalEditor';
import { ProposalRead } from './ProposalRead';
import { RefundDialog, RefundReader } from './RefundComparison';
import { refundPair } from './refundEvidence';
import { ReturnRelocationForm } from './ReturnRelocationForm';
import { SourceReader } from './SourceReader';
import { WithdrawalEvidenceForm } from './WithdrawalEvidenceForm';
import type { ReaderDocument } from './SourceReader';
import { formatMoney, label } from './labels';
import { ErrorNotice, JsonDetails, Loading, Status, timestamp } from './shared';

interface Workspace {
  data: CaseDetail;
  options: ReplayOption[];
  proposals: ProposalView[];
  runs: RunView[];
  capabilities: Capabilities;
}
type Editor =
  | { revisionId: string; kind: 'revision' | 'withdrawal-evidence' }
  | {
      revisionId: string;
      kind: 'departure-replies' | 'guest-replies' | 'hotel-replies' | 'return';
      reply: ReaderDocument;
    };

interface PendingWrite {
  path: string;
  method: 'POST' | 'PATCH';
  body: unknown;
  key: string;
}

const guestLimits: Record<string, string | undefined> = {
  busy: 'На стенде уже выполняется живой разбор.',
  cooldown: 'После последней попытки нужна пауза.',
  guest_day: 'Дневной лимит гостя исчерпан.',
  shared_day: 'Дневной лимит стенда исчерпан.',
};

async function readWorkspace(base: string, signal: AbortSignal): Promise<Workspace> {
  const get = <T,>(path: string) => api<T>(path, { signal });
  const [data, options, proposals, runs, capabilities] = await Promise.all([
    get<CaseDetail>(base),
    get<ReplayOption[]>(`${base}/replay-options`),
    get<ProposalView[]>(`${base}/proposals`),
    get<RunView[]>(`${base}/runs`),
    get<Capabilities>(`${base}/capabilities`),
  ]);
  // A background commit can fall between the three independent reads.
  const differentRevision =
    data.current_proposal_revision_id &&
    !proposals.some((p) => p.id === data.current_proposal_revision_id && p.active);
  if (!data.analysis_running && (differentRevision || runs.at(-1)?.status === 'running')) {
    const [current, history] = await Promise.all([
      get<ProposalView[]>(`${base}/proposals`),
      get<RunView[]>(`${base}/runs`),
    ]);
    return { data, options, proposals: current, runs: history, capabilities };
  }
  return { data, options, proposals, runs, capabilities };
}

export function CaseWorkspace({ caseId }: { caseId: string }) {
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  const [pending, setPending] = useState<PendingWrite | null>(null);
  const [uncertain, setUncertain] = useState(false);
  const refreshAcknowledged = useRef(false);
  const workspaceRequest = useRef<AbortController | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const [replayId, setReplayId] = useState('');
  const [mode, setMode] = useState<'replay' | 'live'>('replay');
  const [repeatOpen, setRepeatOpen] = useState(false);
  const [editor, setEditor] = useState<Editor | null>(null);
  const [reviewDraft, setReviewDraft] = useState<ReviewDraft | null>(null);
  const reply = editor && 'reply' in editor ? editor.reply : null;
  const readerRequest = useRef<AbortController | null>(null);
  const returnPoint = useRef<{ y: number; element: HTMLElement | null; revisionId: string } | null>(
    null,
  );
  const [doc, setDoc] = useState<(ReaderDocument & { revisionId?: string }) | null>(null);
  const [panel, setPanel] = useState('analysis');
  const [comparisonId, setComparisonId] = useState<string | null>(null);
  const proposal = workspace?.proposals.find(
    (p) =>
      p.id ===
      (editor?.revisionId ??
        reviewDraft?.revisionId ??
        selected ??
        workspace.data.current_proposal_revision_id),
  );
  const comparison = useMemo(
    () => (proposal && !editor ? refundPair(proposal) : null),
    [proposal, editor],
  );
  const visibleDoc = doc?.origin === 'snapshot' && doc.revisionId !== proposal?.id ? null : doc;
  const pairedId = (id: string) =>
    comparison?.ledger.source_id === id || comparison?.statement.source_id === id;
  const showPair =
    comparison &&
    (!visibleDoc || (visibleDoc.origin === 'snapshot' && pairedId(visibleDoc.source_id)));
  const activeSpan =
    visibleDoc?.origin === 'snapshot' && !visibleDoc.reviewNote ? visibleDoc.focus : undefined;
  const supportingDocument = useMemo(
    () => (proposal ? reviewSource(proposal.snapshot) : null),
    [proposal],
  );
  const [notice, setNotice] = useState('');
  const base = `/cases/${encodeURIComponent(caseId)}`;

  useEffect(() => () => readerRequest.current?.abort(), []);

  useEffect(() => {
    const ac = new AbortController();
    workspaceRequest.current = ac;
    readWorkspace(base, ac.signal)
      .then((loaded) => {
        if (!ac.signal.aborted) {
          setWorkspace(loaded);
          if (!loaded.capabilities.live_available) setMode('replay');
          if (refreshAcknowledged.current) {
            setUncertain(false);
            refreshAcknowledged.current = false;
          }
        }
      })
      .catch((e: unknown) => {
        if (!ac.signal.aborted) setError(e);
      });
    return () => ac.abort();
  }, [base, refresh]);

  useEffect(() => {
    if (busy || !workspace?.data.analysis_running) return;
    const timer = window.setTimeout(() => setRefresh((n) => n + 1), 1500);
    return () => window.clearTimeout(timer);
  }, [workspace, busy, error]);

  async function perform(request: PendingWrite | (Omit<PendingWrite, 'key'> & { key?: string })) {
    if (busyRef.current) throw new Error('A command is already in progress');
    workspaceRequest.current?.abort();
    busyRef.current = true;
    setBusy(true);
    setError(null);
    setNotice('');
    try {
      await command(request.path, request.method, request.body, request.key);
      if (request.path === `${base}/runs`) setRepeatOpen(false);
      setPending(null);
      if (!editor) setSelected(null);
      workspaceRequest.current?.abort();
      const ac = new AbortController();
      workspaceRequest.current = ac;
      try {
        const loaded = await readWorkspace(base, ac.signal);
        if (!ac.signal.aborted) {
          setWorkspace(loaded);
          if (!loaded.capabilities.live_available) setMode('replay');
        }
      } catch (e) {
        setUncertain(true);
        refreshAcknowledged.current = false;
        throw e;
      }
      setNotice('Запрос сохранён. История обращения обновлена.');
    } catch (e) {
      setError(e);
      if (e instanceof ApiError && e.outcomeUnknown && !request.key) {
        refreshAcknowledged.current = false;
        setUncertain(true);
      }
      if (e instanceof ApiError && e.outcomeUnknown && request.key)
        setPending({ ...request, key: request.key });
      else if (e instanceof ApiError && !e.outcomeUnknown) setPending(null);
      throw e;
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }

  async function write(path: string, method: 'POST' | 'PATCH', body: unknown, idempotent = false) {
    if (pending || uncertain) throw new Error('Resolve the pending command first');
    await perform({ path, method, body, ...(idempotent ? { key: newKey() } : {}) });
  }

  function openEvidence(source: SnapshotSource, spans: SpanView[], focus?: SpanView) {
    readerRequest.current?.abort();
    if (source.text === null || source.version_id === null || source.text_sha256 === null) return;
    setDoc({
      source_id: source.source_id,
      version_id: source.version_id,
      text_sha256: source.text_sha256,
      text: source.text,
      title: citationTitle(source),
      origin: 'snapshot',
      revisionId: proposal?.id,
      spans,
      focus,
    });
    if (proposal && pairedId(source.source_id) && window.matchMedia('(max-width: 780px)').matches) {
      setComparisonId(proposal.id);
      return;
    }
    setPanel('source');
  }

  function rememberReturnPoint() {
    if (!proposal) return;
    returnPoint.current = {
      revisionId: proposal.id,
      y: window.scrollY,
      element: document.activeElement instanceof HTMLElement ? document.activeElement : null,
    };
    requestAnimationFrame(() =>
      document.querySelector('.mobile-panels')?.scrollIntoView({ block: 'start' }),
    );
  }

  function openSupportingDocument(documentToRead: ReaderDocument) {
    if (!proposal) return;
    readerRequest.current?.abort();
    setDoc({ ...documentToRead, revisionId: proposal.id });
    setPanel('source');
    if (window.matchMedia?.('(max-width: 780px)').matches) {
      rememberReturnPoint();
    } else {
      requestAnimationFrame(() =>
        document
          .querySelector('.review-document .source-text')
          ?.scrollIntoView({ block: 'nearest' }),
      );
    }
  }

  function openCitation(source: SnapshotSource, spans: SpanView[], focus?: SpanView) {
    if (
      proposal &&
      !pairedId(source.source_id) &&
      window.matchMedia?.('(max-width: 780px)').matches
    ) {
      rememberReturnPoint();
    }
    openEvidence(source, spans, focus);
  }

  function returnToAnalysis() {
    const point = returnPoint.current;
    returnPoint.current = null;
    setPanel('analysis');
    if (panel === 'source' && point && point.revisionId === proposal?.id) {
      requestAnimationFrame(() => {
        window.scrollTo({ top: point.y, behavior: 'instant' });
        point.element?.focus({ preventScroll: true });
      });
    }
  }

  async function openCurrent(source: SourceView, continueFrom?: ProposalView) {
    returnPoint.current = null;
    readerRequest.current?.abort();
    const ac = new AbortController();
    readerRequest.current = ac;
    let version: SourceVersionView;
    try {
      version = await api<SourceVersionView>(
        `${base}/sources/${encodeURIComponent(source.source_id)}/versions/${encodeURIComponent(source.current_version_id!)}`,
        { signal: ac.signal },
      );
    } catch (e) {
      if (ac.signal.aborted) return;
      throw e;
    }
    if (ac.signal.aborted) return;
    const current: ReaderDocument = {
      source_id: source.source_id,
      version_id: version.id,
      text_sha256: version.text_sha256,
      text: version.text,
      title: source.title,
      origin: 'current',
      spans: [],
    };
    setDoc(current);
    if (continueFrom) {
      const id = source.source_id;
      const kind = continueFrom.return_source_ids?.includes(id)
        ? 'return'
        : continueFrom.departure_reply_source_ids?.includes(id)
          ? 'departure-replies'
          : continueFrom.guest_reply_source_ids?.includes(id)
            ? 'guest-replies'
            : continueFrom.hotel_reply_source_ids?.includes(id)
              ? 'hotel-replies'
              : null;
      if (!kind) return;
      setEditor({ revisionId: continueFrom.id, kind, reply: current });
      setPanel('analysis');
    } else {
      setPanel('source');
    }
  }

  if (!workspace)
    return (
      <main className="page" id="main">
        <a href="/" className="back-link">
          ← Обращения
        </a>
        {error ? (
          <>
            <ErrorNotice error={error} />
            <button
              className="secondary"
              onClick={() => {
                setError(null);
                setRefresh((n) => n + 1);
              }}
            >
              Повторить загрузку
            </button>
          </>
        ) : (
          <Loading />
        )}
      </main>
    );
  const { data, options, proposals, runs, capabilities } = workspace;
  const closed = data.status === 'closed';
  const chosenReplay = options.find((o) => o.replay_id === replayId) ?? options[0];
  const writeDisabled = busy || pending !== null || uncertain || closed;
  const disabled = writeDisabled || !!reviewDraft;
  const currentReview =
    !!proposal?.active &&
    !proposal.stale &&
    !proposal.decision &&
    proposal.validation_current &&
    proposal.status === 'blocked_for_approval' &&
    proposal.case_version === data.version &&
    !closed;
  const inlineReview =
    reviewDraft?.review ??
    (currentReview && proposal
      ? (cancellationReview(proposal) ??
        releaseReview(proposal) ??
        orderReview(proposal) ??
        formReview(proposal) ??
        hotelReview(proposal))
      : null);

  function showReviewEvidence() {
    if (!proposal || !inlineReview) return;
    openEvidence(
      inlineReview.source,
      inlineReview.fixes[0]?.kind === 'submission' ||
        inlineReview.fixes[0]?.kind === 'release' ||
        inlineReview.fixes[0]?.kind === 'cancellation'
        ? [inlineReview.quote, ...(proposal.latest_validation?.resolved_spans ?? [])]
        : (proposal.latest_validation?.resolved_spans ?? []),
      inlineReview.quote,
    );
    setPanel('analysis');
  }

  function finishEditing() {
    setEditor(null);
    setSelected(null);
    setReviewDraft(null);
    setDoc(null);
  }

  async function saveReply(command: unknown) {
    if (!editor || editor.kind === 'revision') throw new Error('Reply is unavailable');
    const returning = editor.kind === 'return';
    const path = returning
      ? `${base}/relocation/steps`
      : `/proposals/${encodeURIComponent(editor.revisionId)}/${editor.kind}`;
    await write(path, 'POST', command, returning);
    finishEditing();
  }

  async function saveRevision(body: AssemblyOutput, reason: string, expectedVersion: number) {
    if (!proposal) throw new Error('Review is unavailable');
    await write(`/proposals/${encodeURIComponent(proposal.id)}/revisions`, 'POST', {
      body,
      reason,
      expected_case_version: expectedVersion,
    });
    finishEditing();
    if (reviewDraft)
      requestAnimationFrame(() =>
        document
          .querySelector(
            reviewDraft.review.fixes[0]?.kind === 'room' ||
              reviewDraft.review.fixes[0]?.kind === 'release'
              ? '.analysis-pane .analysis-section'
              : reviewDraft.review.fixes[0]?.kind === 'order' ||
                  reviewDraft.review.fixes[0]?.kind === 'cancellation'
                ? '.analysis-pane .order-comparison'
                : reviewDraft.review.fixes[0]?.kind === 'submission'
                  ? '.analysis-pane .timeline'
                  : '.analysis-pane .checks',
          )
          ?.scrollIntoView({ block: 'start' }),
      );
  }
  const latestRun = runs.at(-1);
  const liveLimit =
    error instanceof ApiError && error.code === 'GUEST_LIVE_RATE_LIMITED' ? error : null;
  const limit = liveLimit?.details.limit;
  const retrySeconds = liveLimit?.details.retry_after_seconds;
  const providerLimited =
    latestRun?.mode === 'live' &&
    latestRun.generation_profile.guest_live === true &&
    latestRun.error?.code === 'PROVIDER_RATE_LIMITED';
  let origin = proposal;
  const visited = new Set<string>();
  while (origin?.parent_revision_id && !origin.analysis_run_id && !visited.has(origin.id)) {
    visited.add(origin.id);
    origin = proposals.find((p) => p.id === origin?.parent_revision_id);
  }
  const originRun =
    origin?.content_revision === proposal?.content_revision
      ? runs.find((r) => r.id === origin?.analysis_run_id)
      : undefined;
  const guestSources = proposal?.guest_reply_source_ids ?? [];
  const withdrawalSources = proposal?.withdrawal_source_ids ?? [];
  const departureSources = data.sources.filter(
    (s) =>
      s.included &&
      s.current_version_id &&
      proposal?.departure_reply_source_ids?.includes(s.source_id),
  );
  const returns = proposal?.return_source_ids ?? [];
  const replySources = data.sources.filter(
    (s) =>
      (returns.length
        ? returns.includes(s.source_id)
        : guestSources.includes(s.source_id) ||
          proposal?.hotel_reply_source_ids?.includes(s.source_id)) &&
      s.included &&
      s.current_version_id,
  );
  const ReplyForm =
    editor?.kind === 'departure-replies'
      ? DepartureReplyForm
      : editor?.kind === 'guest-replies'
        ? GuestReplyForm
        : HotelReplyForm;
  const replyBusy = disabled || data.version !== proposal?.case_version;
  const prepared = !!data.current_proposal_revision_id || proposals.length > 0;
  const question = proposal?.snapshot.user_text ?? data.user_text;
  const questionChanged = question !== data.user_text;
  const runControls = (
    <div className="run-options">
      <section className="run-toolbar" aria-label="Запуск анализа">
        <label>
          Режим анализа
          <select
            aria-label="Режим анализа"
            value={mode}
            disabled={disabled || data.analysis_running}
            onChange={(e) => setMode(e.target.value as 'replay' | 'live')}
          >
            <option value="replay">Replay — сохранённая запись</option>
            <option value="live" disabled={!capabilities.live_available}>
              Live — новый вызов
            </option>
          </select>
        </label>
        <div className="run-mode">
          <span className="mode-tag">{mode === 'live' ? 'Live' : 'Replay'}</span>
          <strong>
            {mode === 'live'
              ? `${capabilities.live_provider ? `${label(capabilities.live_provider)} · ` : ''}${capabilities.live_model ?? ''}`
              : 'Сохранённая запись'}
          </strong>
          <small>
            {mode === 'live'
              ? 'Один новый запрос к выбранному провайдеру'
              : 'Новых вызовов модели нет'}
          </small>
        </div>
        {mode === 'replay' ? (
          <label className="replay-select">
            Запись для текущего входа
            <select
              aria-label="Запись Replay"
              value={chosenReplay?.replay_id ?? ''}
              disabled={disabled || !options.length}
              onChange={(e) => setReplayId(e.target.value)}
            >
              {options.length ? (
                options.map((o) => (
                  <option key={o.replay_id} value={o.replay_id}>
                    {o.condition} · {o.recorded_on} · {o.model}
                  </option>
                ))
              ) : (
                <option value="">Совместимых записей нет</option>
              )}
            </select>
          </label>
        ) : null}
        <button
          className="button"
          disabled={
            disabled ||
            data.analysis_running ||
            (mode === 'live' ? !capabilities.live_available : !chosenReplay)
          }
          onClick={() => {
            if (mode === 'live' || chosenReplay)
              void write(
                `${base}/runs`,
                'POST',
                {
                  mode,
                  ...(mode === 'replay' ? { replay_id: chosenReplay!.replay_id } : {}),
                  expected_case_version: data.version,
                },
                true,
              ).catch(() => {});
          }}
        >
          {busy ? 'Сохранение…' : mode === 'live' ? 'Запустить Live' : 'Запустить Replay'}
        </button>
        <span className="subtle live-unavailable">
          {capabilities.live_available ? 'Live настроен' : 'Live недоступен'}
        </span>
      </section>
      <p className="subtle">
        {capabilities.live_available
          ? 'Доступ и совместимость модели ещё не проверены live-приёмкой. Проверки кода не подтверждают разбор автоматически.'
          : label(capabilities.live_reason ?? 'LIVE_NOT_CONFIGURED')}
      </p>
    </div>
  );
  return (
    <main className={`page workspace-page${prepared ? ' prepared' : ''}`} id="main">
      <div className="case-navigation">
        <a href="/" className="back-link">
          ← Все обращения
        </a>
        <div className="case-actions">
          <button
            className="secondary refresh-case"
            aria-label="Обновить данные"
            title="Обновить данные"
            disabled={busy}
            onClick={() => {
              setError(null);
              refreshAcknowledged.current = uncertain;
              setRefresh((n) => n + 1);
            }}
          >
            <svg
              width="16"
              height="16"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeLinecap="round"
              strokeLinejoin="round"
              strokeWidth="1.8"
              aria-hidden="true"
            >
              <path d="M20 6v5h-5M4 18v-5h5" />
              <path d="M20 11a8 8 0 0 0-14-4M4 13a8 8 0 0 0 14 4" />
            </svg>
            <span>Обновить данные</span>
          </button>
          {!closed && prepared && (
            <button
              type="button"
              className="secondary repeat-toggle"
              aria-expanded={repeatOpen}
              aria-controls="repeat-settings"
              onClick={() => {
                if (!repeatOpen) setMode('replay');
                setRepeatOpen(!repeatOpen);
              }}
            >
              Повторный анализ
              <svg
                width="15"
                height="15"
                viewBox="0 0 16 16"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.6"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <path d="m3 6 5 5 5-5" />
              </svg>
            </button>
          )}
        </div>
      </div>
      {!closed && prepared && (
        <div id="repeat-settings" hidden={!repeatOpen}>
          {repeatOpen && runControls}
        </div>
      )}
      <div className="case-heading">
        <div>
          <div className="case-caption">
            <p className="eyebrow">
              {/^[VNH]\d{2}[A-Z]?$/.test(caseId) ? `Учебный кейс ${caseId}` : 'Учебное обращение'}
            </p>
            <span className="subtle">Обновлено {timestamp(data.updated_at)}</span>
          </div>
          <h1>{data.title}</h1>
          <div className="inline">
            {(!data.analysis_running || data.current_proposal_revision_id) && (
              <Status status={data.status} />
            )}
            {data.analysis_running ? (
              <span className="running">Разбор готовится в фоне</span>
            ) : null}
          </div>
          {data.money ? (
            <p className="money-context">
              Справочный контекст: <strong>{formatMoney(data.money)}</strong>
              <span> Не является одобренной суммой возврата.</span>
            </p>
          ) : null}
        </div>
        <CustomerQuestion
          key={proposal?.id ?? data.content_revision}
          text={question}
          historical={questionChanged}
        />
      </div>
      {liveLimit ? (
        <div className="notice warning" role="alert">
          <strong>Гостевой Live временно недоступен</strong>
          <p>{(typeof limit === 'string' && guestLimits[limit]) || 'Сработал лимит стенда.'}</p>
          {typeof retrySeconds === 'number' && retrySeconds > 0 ? (
            <p>Повторить попытку можно примерно через {Math.ceil(retrySeconds / 60)} мин.</p>
          ) : null}
        </div>
      ) : error ? (
        <ErrorNotice error={error} />
      ) : null}
      {mode === 'live' && chosenReplay && (liveLimit || providerLimited) ? (
        <button
          className="secondary"
          disabled={disabled}
          onClick={() => {
            setMode('replay');
            setRepeatOpen(true);
            setError(null);
          }}
        >
          Перейти к Replay
        </button>
      ) : null}
      {uncertain ? (
        <div className="notice warning">
          <strong>Проверьте историю перед новым действием</strong>
          <p>
            Ответ на сохранение потерян. Нажмите «Обновить данные» и сравните сохранённую версию с
            черновиком. Повторное сохранение может создать ещё одну версию.
          </p>
        </div>
      ) : null}
      {pending ? (
        <div className="notice warning">
          <strong>Исход запроса неизвестен</strong>
          <p>Проверка повторяет исходную команду с тем же ключом и защищает от дублирования.</p>
          <button
            className="secondary"
            disabled={busy}
            onClick={() => {
              void perform(pending).catch(() => {});
            }}
          >
            Проверить результат запроса
          </button>
        </div>
      ) : null}
      <p className="sr-only" role="status">
        {notice}
      </p>
      {data.analysis_running && (
        <section className="notice" role="status">
          <strong>Можно перейти к другому обращению</strong>
          <p>
            Подготовка продолжится на сервере. Когда разбор будет готов, в очереди появится
            подсказка для проверки.
          </p>
          <a href="/">Вернуться в очередь</a>
        </section>
      )}
      {!editor &&
        proposal?.active &&
        !proposal.stale &&
        !proposal.decision &&
        data.review_hint &&
        proposal.case_version === data.version && (
          <section
            className={`review-focus ${proposal.blocking_issues.length ? 'review-blocked' : ''}`}
            aria-label="Что проверить"
          >
            <div>
              <p className="eyebrow">
                {proposal.blocking_issues.length
                  ? `Нужно исправить · ${proposal.blocking_issues.length}`
                  : 'Что проверить'}
              </p>
              <h2>{data.review_hint}</h2>
              {proposal.blocking_issues.length > 0 && <p>{proposal.blocking_issues[0]?.message}</p>}
            </div>
            <div className="inline">
              <DeliveryComparison key={proposal.id} proposal={proposal} />
              {supportingDocument && (
                <button
                  type="button"
                  className="review-document-link"
                  onClick={() => openSupportingDocument(supportingDocument)}
                >
                  <svg
                    width="16"
                    height="16"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.8"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    aria-hidden="true"
                  >
                    <path d="M5 3h9l5 5v13H5Z M14 3v6h5 M9 13h6 M9 17h4" />
                  </svg>
                  {supportingDocument.title}
                </button>
              )}
              {comparison && (
                <button
                  type="button"
                  aria-haspopup="dialog"
                  onClick={() => setComparisonId(proposal.id)}
                >
                  Сверить документы
                </button>
              )}
              <button
                type="button"
                className="secondary"
                onClick={() => {
                  setPanel('analysis');
                  const spans = proposal.latest_validation?.resolved_spans ?? [];
                  // A repeated request can cite an old shift note as the fact. Open the
                  // received message in the timeline when its receipt is unambiguous.
                  const receipts = proposal.blocking_issues.some(
                    (i) => i.code === 'departure_reply_already_received',
                  )
                    ? spans.filter((s) => {
                        const [group, index] = s.path;
                        if (group !== 'timeline' || typeof index !== 'number') return false;
                        const event = proposal.body.timeline[index];
                        return (
                          event?.event_type === 'customer_message_received' &&
                          s.fragment.includes('Received by supplier: ' + event.time.value)
                        );
                      })
                    : [];
                  const hotel = proposal.hotel_review;
                  const hold = releaseProof(proposal);
                  const times = proposal.cancellation_review;
                  const operation =
                    times && timeProof(proposal, times.operation, times.cancelled_at);
                  const submission = proposal.form_submission?.event;
                  const send =
                    submission?.evidence[0] &&
                    timeProof(proposal, submission.evidence[0], submission.time.value);
                  const extra = hold ?? operation ?? send;
                  const conflict = proposal.blocking_issues.find(
                    (i) =>
                      i.path[0] === 'timeline' &&
                      [
                        'withdrawal_order_unverified',
                        'withdrawal_message_unverified',
                        'notification_time_used_as_cancellation',
                      ].includes(i.code),
                  );
                  const hotelProof =
                    hotel?.requirements.length === 1 ? hotel.hotel[0] : hotel?.guest;
                  const focus =
                    comparison?.statement.operation ??
                    extra?.quote ??
                    spans.find(
                      (s) => conflict && s.path[0] === 'timeline' && s.path[1] === conflict.path[1],
                    ) ??
                    spans.find(
                      (s) =>
                        s.source_id === hotelProof?.source_id &&
                        hotelProof?.fragments.includes(s.fragment),
                    ) ??
                    (receipts.length === 1 ? receipts[0] : undefined) ??
                    spans.find((s) => s.path[0] === 'facts') ??
                    spans[0];
                  const source = proposal.snapshot.catalog.find(
                    (s) => s.source_id === focus?.source_id,
                  );
                  if (source) {
                    openEvidence(source, extra ? [extra.quote, ...spans] : spans, focus);
                    setPanel('analysis');
                    if (comparison && window.matchMedia('(max-width: 780px)').matches) return;
                  }
                  requestAnimationFrame(() =>
                    document
                      .querySelector('.analysis-pane .analysis-section')
                      ?.scrollIntoView({ block: 'start' }),
                  );
                }}
              >
                К доказательствам ↓
              </button>
              {proposal.blocking_issues.length > 0 && (
                <button
                  type="button"
                  onClick={() => {
                    if (inlineReview) showReviewEvidence();
                    setPanel('analysis');
                    requestAnimationFrame(() =>
                      document.querySelector('.checks')?.scrollIntoView({ block: 'start' }),
                    );
                  }}
                >
                  {inlineReview ? 'К замечаниям и правкам ↓' : 'К замечаниям ↓'}
                </button>
              )}
            </div>
          </section>
        )}
      {!closed ? (
        <>
          {!options.length && mode === 'replay' && (!proposal || proposal.stale) ? (
            <div className="notice warning">
              <strong>Для этого входа нет записи Replay</strong>
              <p>
                {replySources.length || withdrawalSources.length || departureSources.length
                  ? 'Новые материалы можно учесть вручную в разделе разбора ниже.'
                  : 'Текст, набор фактов или источники отличаются от сохранённого условия. Выберите исходные версии либо продолжите подготовку данных.'}
              </p>
            </div>
          ) : null}
          {latestRun?.status === 'failed' ? (
            <div className="notice error" role="alert">
              <strong>Анализ завершился ошибкой</strong>
              <p>{label(String(latestRun.error?.code ?? 'PROVIDER_ERROR'))}</p>
              <JsonDetails title="Диагностика запуска" value={latestRun.error} />
            </div>
          ) : null}
        </>
      ) : null}
      <div className="workspace-tools">
        <CaseInput
          data={data}
          showCurrentText={questionChanged}
          busy={disabled || !!reply}
          write={write}
          onRead={openCurrent}
        />
        {!closed && !prepared && runControls}
        <div className="workspace-toolbar">
          <label>
            Версия разбора
            <select
              aria-label="Версия разбора"
              value={proposal?.id ?? ''}
              disabled={!!editor || !!reviewDraft || !proposals.length}
              onChange={(e) => {
                readerRequest.current?.abort();
                setDoc(null);
                setComparisonId(null);
                returnPoint.current = null;
                setPanel('analysis');
                setSelected(e.target.value);
              }}
            >
              {proposals.length ? (
                proposals.map((p, i) => (
                  <option key={p.id} value={p.id}>
                    {i + 1}.{' '}
                    {p.origin === 'operator'
                      ? 'Правка оператора'
                      : runs.some(
                            (r) => r.id === p.analysis_run_id && r.generation_profile.authored_test,
                          )
                        ? 'Учебный пример'
                        : 'Ответ модели'}
                    {p.active ? ' · активная' : ''} · {timestamp(p.created_at)}
                  </option>
                ))
              ) : (
                <option value="">Разбор ещё не создан</option>
              )}
            </select>
          </label>
          <div className="mobile-panels" aria-label="Рабочая панель">
            <button
              className={panel === 'analysis' ? 'selected' : 'secondary'}
              aria-pressed={panel === 'analysis'}
              onClick={returnToAnalysis}
            >
              Разбор
            </button>
            <button
              className={panel === 'source' ? 'selected' : 'secondary'}
              aria-pressed={panel === 'source'}
              onClick={() => setPanel('source')}
            >
              Источник
            </button>
          </div>
        </div>
      </div>
      <div className={`workspace-grid show-${panel}`}>
        <article
          className="analysis-pane"
          aria-label="Разбор"
          data-same-status={proposal?.active && proposal.status === data.status}
        >
          {proposal ? (
            <>
              {editor?.kind === 'withdrawal-evidence' ? (
                <WithdrawalEvidenceForm
                  proposal={proposal}
                  sources={data.sources}
                  busy={replyBusy}
                  onSave={saveReply}
                  onCancel={() => setEditor(null)}
                />
              ) : editor?.kind === 'return' ? (
                <ReturnRelocationForm
                  proposal={proposal}
                  reply={editor.reply}
                  handoffId={data.relocation?.id ?? ''}
                  busy={replyBusy || !data.relocation}
                  onSave={saveReply}
                  onCancel={() => setEditor(null)}
                />
              ) : reply ? (
                <ReplyForm
                  proposal={proposal}
                  reply={reply}
                  busy={replyBusy}
                  onSave={saveReply}
                  onCancel={() => setEditor(null)}
                />
              ) : editor ? (
                <ProposalEditor
                  key={proposal.id}
                  proposal={proposal}
                  onSelectRecord={(line, at) => {
                    const selected = timeProof(proposal, line, at);
                    if (!selected) return;
                    openEvidence(selected.source, [selected.quote], selected.quote);
                    setPanel('analysis');
                  }}
                  busy={disabled}
                  onSave={saveRevision}
                  onCancel={() => setEditor(null)}
                />
              ) : (
                <>
                  {departureSources.length > 0 && (
                    <section className="notice">
                      <strong>Новое письмо о времени выезда</strong>
                      <p>
                        Проверьте ответ на предложение поставщика. Запись о доставке сама по себе не
                        подтверждает согласие.
                      </p>
                      {departureSources.map((source) => (
                        <div key={source.source_id}>
                          <p>{source.title}</p>
                          <button
                            disabled={disabled || proposal.case_version !== data.version}
                            onClick={() => void openCurrent(source, proposal).catch(setError)}
                          >
                            {departureSources.length === 1
                              ? 'Учесть ответ клиента'
                              : `Учесть ответ · ${source.title}`}
                          </button>
                        </div>
                      ))}
                    </section>
                  )}
                  {withdrawalSources.length > 0 && (
                    <section className="notice">
                      <strong>Новые материалы об отказе клиента</strong>
                      <p>
                        Проверьте письмо и квитанцию. Можно учесть их по отдельности без нового
                        запуска модели.
                      </p>
                      <button
                        disabled={disabled || proposal.case_version !== data.version}
                        onClick={() => {
                          setEditor({ revisionId: proposal.id, kind: 'withdrawal-evidence' });
                          setPanel('analysis');
                        }}
                      >
                        Продолжить разбор
                      </button>
                    </section>
                  )}
                  {replySources.length ? (
                    <section className={returns.length ? 'notice warning' : 'notice'}>
                      <strong>
                        {returns.length
                          ? 'Оформление приостановлено'
                          : 'Новые материалы по условиям размещения'}
                      </strong>
                      <p>
                        {returns.length
                          ? 'Поступило сообщение гостя. Сверьте отказ с переданным номером и верните обращение оператору.'
                          : guestSources.length
                            ? proposal.room_decline_source_id
                              ? 'Сверьте окончательное решение гостя с новым сообщением. Одного отказа от номера для закрытия недостаточно.'
                              : 'Проверьте, как изменились требования гостя. Свойства номера подтверждает отель.'
                            : 'Сверьте письмо с условиями гостя. Отметьте подтверждения или укажите, что подходящих номеров нет.'}
                      </p>
                      {replySources.map((source) => (
                        <div key={source.source_id}>
                          <p>{source.title}</p>
                          <button
                            disabled={disabled || proposal.case_version !== data.version}
                            onClick={() => void openCurrent(source, proposal).catch(setError)}
                          >
                            {returns.length
                              ? returns.length === 1
                                ? 'Проверить отказ гостя'
                                : `Проверить отказ · ${source.title}`
                              : source.kind === 'guest_message'
                                ? guestSources.length === 1
                                  ? 'Учесть ответ гостя'
                                  : `Учесть ответ гостя · ${source.title}`
                                : replySources.length === 1
                                  ? 'Продолжить разбор'
                                  : `Продолжить разбор · ${source.title}`}
                          </button>
                        </div>
                      ))}
                    </section>
                  ) : null}
                  <ProposalRead
                    key={`read-${proposal.id}`}
                    proposal={proposal}
                    relocation={data.relocation}
                    history={data.relocation_history}
                    onStep={(step) => write(`${base}/relocation/steps`, 'POST', step, true)}
                    onGuestMessage={(text, version) =>
                      write(`${base}/sources`, 'POST', {
                        expected_case_version: version,
                        kind: 'guest_message',
                        text,
                        included: true,
                        title: proposal.room_number
                          ? 'Гость · переселение в № ' + proposal.room_number
                          : 'Гость · сообщение о переселении',
                        locator: `relocation:${data.relocation?.id}:guest:${version}`,
                      })
                    }
                    onTransfer={() =>
                      write(
                        `/proposals/${encodeURIComponent(proposal.id)}/relocation`,
                        'POST',
                        { expected_case_version: proposal.case_version },
                        true,
                      )
                    }
                    disabled={disabled || data.version !== proposal.case_version}
                    originRun={originRun}
                    corrections={
                      inlineReview && (
                        <ReviewCorrections
                          proposal={proposal}
                          review={inlineReview}
                          draft={reviewDraft}
                          onChange={setReviewDraft}
                          onEvidence={showReviewEvidence}
                          onSave={saveRevision}
                          current={currentReview}
                          busy={writeDisabled}
                        />
                      )
                    }
                    onEvidence={openCitation}
                    comparison={comparison}
                    activeSpan={activeSpan}
                  />
                  {!closed ? (
                    <>
                      <div className="revision-actions">
                        <button
                          className="secondary"
                          disabled={disabled || proposal.stale}
                          onClick={() => {
                            setEditor({ revisionId: proposal.id, kind: 'revision' });
                            requestAnimationFrame(() =>
                              document
                                .querySelector('.proposal-editor')
                                ?.scrollIntoView({ block: 'start' }),
                            );
                          }}
                        >
                          Исправить разбор
                        </button>
                        <button
                          className="secondary"
                          disabled={disabled || proposal.stale}
                          onClick={() => {
                            void write(
                              `/proposals/${encodeURIComponent(proposal.id)}/validate`,
                              'POST',
                              { expected_case_version: data.version },
                            ).catch(() => {});
                          }}
                        >
                          Повторить проверку
                        </button>
                        {!proposal.active ? (
                          <button
                            className="secondary"
                            disabled={disabled || proposal.stale}
                            onClick={() => {
                              void write(`${base}/active-proposal`, 'POST', {
                                proposal_revision_id: proposal.id,
                                expected_case_version: data.version,
                              }).catch(() => {});
                            }}
                          >
                            Сделать активной
                          </button>
                        ) : null}
                      </div>
                      <DecisionForm
                        key={proposal.id}
                        proposal={proposal}
                        disabled={disabled}
                        write={write}
                      />
                    </>
                  ) : null}
                </>
              )}
            </>
          ) : data.analysis_running ? (
            <div className="empty">
              <Loading />
            </div>
          ) : proposals.length > 0 ? (
            <div className="empty">
              <h2>Разбор сохранён в истории</h2>
              <p>
                Во время подготовки обращение изменилось. Выберите версию в списке и сверьте
                исходные данные.
              </p>
            </div>
          ) : (
            <div className="empty">
              <p className="eyebrow">Первый шаг</p>
              <h2>Разбор ещё не создан</h2>
              <p>
                Выберите режим анализа и изучите источники. Replay использует совместимую запись.
                Live требует настроенного API-доступа и создаёт новый запрос.
              </p>
            </div>
          )}
        </article>
        {showPair && comparison && proposal ? (
          <RefundReader
            key={proposal.id}
            pair={comparison}
            focus={activeSpan}
            onExpand={() => setComparisonId(proposal.id)}
          />
        ) : (
          <SourceReader
            document={visibleDoc}
            onCompare={
              comparison
                ? () => {
                    readerRequest.current?.abort();
                    setDoc(null);
                  }
                : undefined
            }
          />
        )}
      </div>
      {comparison && comparisonId === proposal?.id && (
        <RefundDialog
          key={comparisonId}
          pair={comparison}
          focus={activeSpan}
          onDismiss={() => setComparisonId(null)}
        />
      )}
      <details className="run-history">
        <summary>
          История запусков <span className="count">{runs.length}</span>
        </summary>
        {runs.map((run) => (
          <div key={run.id} className="run-history-item">
            <strong>
              {label(run.status)} ·{' '}
              {run.mode === 'replay' ? 'Replay, сохранённый ответ' : 'Live, новый вызов'}
            </strong>
            <span>{String(run.generation_profile.model ?? '')}</span>
            <time>{timestamp(run.started_at)}</time>
            {run.error ? <p>{label(String(run.error.code))}</p> : null}
            <JsonDetails
              title="Происхождение и исходный ответ"
              value={{
                id: run.id,
                generation_profile: run.generation_profile,
                usage: run.usage,
                error: run.error,
                raw_output: run.raw_output,
              }}
            />
          </div>
        ))}
      </details>
    </main>
  );
}
