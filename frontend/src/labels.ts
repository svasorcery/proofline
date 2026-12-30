import type { Money, RelocationStepView } from './api-types';

export function relocationStage(history: RelocationStepView[]) {
  const last = history.at(-1);
  if (!last) return 'Ожидает исполнителя';
  if (last.action === 'close_without_relocation') return 'Закрыто без переселения';
  if (last.action === 'return') return 'Возвращено оператору';
  if (last.action === 'close') return 'Обращение закрыто';
  if (last.action === 'claim') return 'В работе';
  if (last.action === 'arrange') return 'Ожидает результата';
  return last.outcome === 'completed' ? 'Готово к закрытию' : 'Требуется сверка';
}

export const statusLabels: Record<string, string> = {
  closed: 'Закрыто',
  unanalysed: 'Без разбора',
  stale: 'Входные данные изменились',
  needs_revalidation: 'Требуется повторная проверка',
  approved: 'Разбор подтверждён',
  rejected: 'Разбор отклонён',
  blocked_for_approval: 'Есть блокирующие замечания',
  needs_operator_review: 'Ожидает проверки оператора',
};

const labels: Record<string, string> = {
  ANALYSIS_QUEUE_FULL: 'Все места в очереди заняты. Повторите запуск позже.',
  ...statusLabels,
  alternative_acceptance: 'Согласие на альтернативу',
  payment_outcome: 'Результат платежа',
  withdrawal_timing: 'Момент отказа клиента',
  cancellation_status: 'Статус отмены',
  confirmed: 'Подтверждено',
  conditional: 'Согласие с условиями',
  not_accepted: 'Не принято',
  unconfirmed: 'Не подтверждено',
  refund_settled: 'Возврат зачислен',
  refund_pending: 'Возврат в обработке',
  authorization_release: 'Снята блокировка средств',
  before_supplier_cancel: 'До отмены поставщиком',
  after_supplier_cancel: 'После отмены поставщиком',
  alternative_offered: 'Предложена альтернатива',
  customer_replied: 'Клиент отправил ответ',
  customer_message_received: 'Получено сообщение клиента',
  alternative_accepted: 'Альтернатива принята',
  customer_withdrawal: 'Отказ клиента',
  supplier_cancelled: 'Отмена поставщиком',
  payment_captured: 'Платёж списан',
  refund_initiated: 'Возврат начат',
  authorization_released: 'Снята блокировка средств',
  sent: 'Отправлено',
  received: 'Получено',
  occurred: 'Произошло',
  ready_for_rules: 'Модель предлагает готовность данных',
  request_evidence: 'Нужны подтверждения',
  human_review: 'Нужна проверка человека',
  none: 'Следующий шаг не предложен',
  ask_user: 'Запросить у клиента',
  find_alternative: 'Подобрать другой вариант на тех же условиях',
  consult_guest: 'Уточнить у гостя, как поступить',
  request_quiet_room: 'Получить подтверждение тишины от отеля',
  clarify_after_decline: 'Уточнить дальнейшие пожелания гостя',
  close_without_relocation: 'Закрыть обращение без переселения',
  STAY_NOT_READY: 'Проверьте окончательный ответ гостя и подтвердите актуальную версию разбора.',
  STAY_VERIFICATION_REQUIRED: 'Подтвердите, что гость остаётся в исходном номере.',
  guest_message: 'Ответ гостя',
  read_source: 'Прочитать источник',
  query_provider: 'Запросить у поставщика',
  query_payment: 'Запросить платёжные данные',
  original_customer_message: 'Оригинал сообщения клиента',
  delivery_receipt: 'Подтверждение доставки сообщения',
  quiet_room: 'Подтверждение тихого номера',
  courtyard_windows: 'Подтверждение окон во двор',
  original_acceptance_reply: 'Оригинал безусловного согласия',
  bank_settlement_document: 'Банковский документ о зачислении',
  document: 'Документ',
  provider_log: 'Журнал поставщика',
  payment_ledger: 'Платёжный журнал',
  synthetic: 'Учебные данные',
  replay: 'Записанный ответ',
  live: 'Новый вызов модели',
  model: 'Ответ модели',
  operator: 'Правка оператора',
  running: 'Анализ выполняется',
  succeeded: 'Анализ завершён',
  failed: 'Анализ завершился ошибкой',
  approve: 'Подтверждено',
  reject: 'Отклонено',
  CASE_VERSION_CONFLICT:
    'Обращение изменилось в другой вкладке. Обновите данные и сравните их с правкой.',
  PROPOSAL_STALE: 'Входные данные изменились. Для них нужен новый анализ.',
  PROPOSAL_NOT_ACTIVE: 'Сначала сделайте эту версию активной.',
  VALIDATION_PROFILE_CHANGED: 'Правила проверки изменились. Выполните повторную проверку.',
  VALIDATION_BLOCKED: 'Исправьте блокирующие замечания перед подтверждением.',
  ALREADY_REVIEWED: 'По этой версии уже принято решение. Для пересмотра создайте новую версию.',
  REPLY_NOT_APPLICABLE: 'Условия продолжения изменились. Обновите обращение и проверьте источники.',
  CONDITION_NOT_REQUESTED: 'Выберите только недостающие подтверждения по номеру.',
  INVALID_REPLY_SOURCE: 'Выберите новую версию ответа из текущих источников.',
  INVALID_DEPARTURE_REPLY:
    'Сверьте последнее письмо с предложением. Нужны Date, Received by supplier и In-Reply-To с новым и прежним временем выезда. Проверьте порядок дат и часовые пояса.',
  INVALID_WITHDRAWAL_ORIGINAL:
    'Проверьте оригинал письма. Нужны текст отказа и одна строка Date с датой, временем и часовым поясом в формате ISO 8601.',
  INVALID_DELIVERY_RECEIPT:
    'Нужна одна отметка «Получено поставщиком» с датой, временем и часовым поясом в формате ISO 8601. Дата отправки не подходит.',
  WITHDRAWAL_MESSAGE_MISMATCH:
    'Для отдельных письма и квитанции нужен один и тот же Message-ID. Проверьте заголовки.',
  WITHDRAWAL_DATE_CONFLICT:
    'Получение указано раньше отправки. Сверьте письмо, квитанцию и часовые пояса.',
  WITHDRAWAL_PROOF_CONFLICT:
    'Изменение противоречит проверенным документам. Сверьте источники и оставьте подтверждённые события без изменений.',
  INVALID_REPLY_QUOTE: 'Проверьте, что цитата встречается в выбранном источнике ровно один раз.',
  ALREADY_TRANSFERRED: 'Обращение уже передано на переселение. Обновите данные.',
  RELOCATION_REVIEW_REQUIRED: 'Сверьте обращение с версией, переданной на переселение.',
  RELOCATION_RETURNED: 'Оформление остановлено. Обращение уже возвращено оператору.',
  DECLINE_REQUIRED: 'Сверьте отказ гостя с переданным предложением.',
  RELOCATION_ALREADY_ARRANGED:
    'Переселение уже оформлено. Нужна отдельная сверка по номеру оформления.',
  INVALID_RELOCATION_STEP: 'Этот шаг сейчас недоступен. Обновите обращение.',
  NOT_ASSIGNEE: 'Обращение уже взял другой исполнитель.',
  ROOM_CHECK_REQUIRED: 'Сверьте тишину и направление окон с письмом отеля.',
  ROOM_NUMBER_MISMATCH: 'Проверьте номер комнаты в цитате и связь с выбранным предложением.',
  CASE_CLOSED: 'Обращение уже закрыто. Обновите данные для просмотра результата.',
  RELOCATION_NOT_READY:
    'Для передачи нужны оба подтверждения отеля и актуальное решение оператора.',
  REPLAY_INPUT_MISMATCH: 'Для текущего набора данных нет совместимой записи replay.',
  REPLAY_NOT_FOUND: 'Эта запись replay не найдена.',
  LIVE_NOT_CONFIGURED: 'Live-режим ещё не настроен. Выберите совместимую запись replay.',
  LIVE_DISABLED: 'Live выключен на сервере. Replay доступен без API-ключа.',
  LIVE_KEY_MISSING: 'На сервере не задан API-ключ для Live. Replay доступен без ключа.',
  LIVE_MODEL_MISSING: 'На сервере не выбрана API-модель для Live.',
  GUEST_LIVE_INPUT_NOT_SUPPORTED:
    'Гостевой Live доступен только для полного V06 с исходными данными.',
  openai: 'OpenAI',
  groq: 'Groq',
  deepseek: 'DeepSeek',
  anthropic: 'Anthropic',
  PROVIDER_ACCESS_DENIED:
    'Провайдер отклонил доступ. Проверьте API-ключ и доступ к выбранной модели.',
  PROVIDER_PAYMENT_REQUIRED: 'Провайдер сообщил о недостаточном балансе или необходимости оплаты.',
  PROVIDER_RATE_LIMITED:
    'Достигнут лимит запросов или квота провайдера. Автоматического повтора нет.',
  PROVIDER_REQUEST_REJECTED:
    'Провайдер отклонил параметры запроса. Проверьте модель и совместимость схемы.',
  ANALYSIS_ALREADY_RUNNING: 'Анализ этого обращения уже выполняется. Проверьте историю запусков.',
  IDEMPOTENCY_CONFLICT:
    'Этот ключ уже относится к другому запросу. Проверьте сохранённый результат.',
  SOURCE_TEXT_REQUIRED: 'Сначала добавьте текст источника, затем включите его в анализ.',
  SOURCE_LOCATOR_CONFLICT: 'Источник с такой ссылкой уже зарегистрирован.',
  INPUT_LIMIT_EXCEEDED: 'Превышен лимит входных данных. Сократите текст или состав источников.',
  VALIDATION_ERROR: 'Проверьте заполнение полей и допустимые значения.',
  INVALID_REQUEST: 'Проверьте данные запроса.',
  DATABASE_UNAVAILABLE:
    'База данных пока недоступна. Проверьте состояние перед повторным действием.',
  NETWORK_ERROR: 'Нет связи с сервером.',
  INTERNAL_ERROR: 'Сервер не смог завершить запрос.',
  INVALID_RESPONSE: 'Ответ сервера не удалось прочитать. Проверьте сохранённое состояние.',
  PROCESS_INTERRUPTED: 'Процесс анализа был прерван. Новая попытка запускается явно.',
  RUN_INTERRUPTED: 'Сохранение завершения было прервано. Новая попытка запускается явно.',
  MODEL_TIMEOUT: 'Время ожидания анализа истекло.',
  PROVIDER_ERROR: 'Провайдер вернул ошибку.',
  INVALID_MODEL_OUTPUT: 'Ответ не соответствует контракту разбора.',
  MODEL_REFUSAL: 'Модель отказалась формировать разбор.',
  MODEL_OUTPUT_INCOMPLETE: 'Ответ модели не завершён.',
  CASE_NOT_FOUND: 'Обращение не найдено.',
  SOURCE_NOT_FOUND: 'Источник не найден.',
  SOURCE_VERSION_NOT_FOUND: 'Версия источника не найдена.',
  PROPOSAL_NOT_FOUND: 'Версия разбора не найдена.',
  RUN_NOT_FOUND: 'Запуск анализа не найден.',
  HTTP_404: 'Запрошенные данные не найдены.',
};

export function label(value: string): string {
  return labels[value] ?? value;
}

/** Format integer minor units; never infer a refund amount or use model text. */
export function formatMoney(money: Money | null | undefined): string {
  if (!money) return 'Не указано';
  if (!Number.isSafeInteger(money.amount_minor)) return 'Сумма вне безопасного диапазона';
  const minor = BigInt(money.amount_minor);
  const absolute = minor < 0n ? -minor : minor;
  return `${minor < 0n ? '-' : ''}${absolute / 100n}.${String(absolute % 100n).padStart(2, '0')} USD`;
}

export function formatDate(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.valueOf())
    ? value
    : new Intl.DateTimeFormat('ru-RU', {
        day: '2-digit',
        month: 'short',
        year: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      }).format(date);
}
