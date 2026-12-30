"""Structured blocking issues and source-bound evidence; never an approval decision."""

from dataclasses import dataclass
from typing import Literal

type FieldPath = tuple[str | int, ...]
type IssueCode = Literal[
    "case_id_mismatch",
    "fact_keys_mismatch",
    "invalid_fact_value",
    "known_fact_without_evidence",
    "source_not_visible",
    "empty_fragment",
    "fragment_not_literal",
    "ambiguous_fragment",
    "wrong_time_role",
    "invalid_or_naive_time",
    "time_not_in_fragments",
    "timeline_not_sorted",
    "duplicate_events",
    "duplicate_requirements",
    "unexpected_followup_payload",
    "empty_requirements",
    "ask_user_has_locator",
    "locator_not_authorized",
    "wrong_lookup_kind",
    "repeated_snapshot_lookup",
    "premature_readiness",
    "missing_followup",
    "acceptance_fact_event_conflict",
    "hotel_room_conditions",
    "hotel_guest_declined",
    "hotel_guest_proof_missing",
    "hotel_room_proof_missing",
    "hotel_missing_condition",
    "hotel_acceptance_unsupported",
    "departure_consent_missing",
    "departure_event_unsupported",
    "departure_reply_already_received",
    "send_header_missing_from_send",
    "reply_text_missing_from_send",
    "receipt_record_missing_from_receipt",
    "required_timeline_event_missing",
    "receipt_time_used_as_sending",
    "support_form_send_missing",
    "support_form_send_conflict",
    "support_form_receipt_conflict",
    "notification_time_used_as_cancellation",
    "document_time_used_as_cancellation",
    "authorization_open_used_as_release",
    "authorization_release_unverified",
    "authorization_release_event_unverified",
    "authorization_open_used_as_capture",
    "withdrawal_timing_without_original",
    "withdrawal_message_mismatch",
    "withdrawal_order_mismatch",
    "withdrawal_order_equal",
    "withdrawal_order_unverified",
    "withdrawal_message_unverified",
    "withdrawal_proof_request_incomplete",
    "withdrawal_refusal_text_missing",
    "follow_up_out_of_scope",
    "follow_up_already_covered",
    "reviewed_refund_sources_unavailable",
    "refund_settlement_link_missing",
    "refund_booking_mismatch",
    "refund_booking_unverified",
    "refund_event_evidence_missing",
    "refund_posting_time_mismatch",
    "refund_fact_event_conflict",
    "release_not_refund",
    "release_not_settlement_event",
]

_MESSAGES: dict[IssueCode, str] = {
    "case_id_mismatch": "Разбор относится к другому обращению.",
    "fact_keys_mismatch": (
        "Укажите все запрошенные факты ровно один раз, без дополнительных фактов."
    ),
    "invalid_fact_value": "Это значение недопустимо для выбранного факта.",
    "known_fact_without_evidence": "Добавьте доказательства установленного факта.",
    "source_not_visible": "Источник не включён в этот снимок анализа.",
    "empty_fragment": "Выберите непустой фрагмент источника.",
    "fragment_not_literal": "Фрагмент не найден в этой версии источника.",
    "ambiguous_fragment": "Фрагмент встречается несколько раз; выберите более длинную цитату.",
    "wrong_time_role": "Роль времени не соответствует типу события.",
    "invalid_or_naive_time": "Укажите корректное время ISO8601 с часовым смещением.",
    "time_not_in_fragments": "Время события должно дословно присутствовать в его доказательствах.",
    "timeline_not_sorted": "Расположите события по времени с учётом часовых смещений.",
    "duplicate_events": "Удалите повтор одного события с тем же временем и ролью.",
    "duplicate_requirements": "Укажите каждое требование к подтверждениям один раз.",
    "unexpected_followup_payload": (
        "При отсутствии следующего действия ссылка и требования должны быть пустыми."
    ),
    "empty_requirements": "Укажите конкретные недостающие подтверждения.",
    "ask_user_has_locator": "Вопрос пользователю не должен содержать ссылку для чтения источника.",
    "locator_not_authorized": "Выберите доступную ссылку из каталога этого обращения.",
    "wrong_lookup_kind": "Выбранный способ получения не соответствует типу источника.",
    "repeated_snapshot_lookup": "Повторное чтение этого снимка не даст нового подтверждения.",
    "premature_readiness": (
        "Неподтверждённые факты или нерешённые условия исключают готовность данных."
    ),
    "missing_followup": "Для запроса доказательств нужен конкретный следующий шаг.",
    "hotel_room_conditions": "Проверьте оба условия гостя для одного номера.",
    "hotel_guest_declined": "Гость отказался от предложенного номера.",
    "hotel_guest_proof_missing": "Подкрепите вывод полным ответом самого гостя. "
    "Запись отеля о выдаче ключа не подтверждает согласие.",
    "hotel_room_proof_missing": "Добавьте цитату отеля о подтверждённом условии "
    "именно для выбранного номера.",
    "hotel_missing_condition": "Запросите недостающие подтверждения для одного номера.",
    "hotel_acceptance_unsupported": "Уберите событие принятия. В материалах нет "
    "безусловного согласия гостя на переселение.",
    "acceptance_fact_event_conflict": (
        "Принятие альтернативы требует подтверждённого безусловного согласия."
    ),
    "departure_consent_missing": (
        "Нужен полный ответ клиента с явным согласием на предложенное время выезда. "
        "Проверьте последнее письмо. Если ответ неоднозначен, запросите уточнение."
    ),
    "departure_reply_already_received": (
        "В хронологии уже есть полный ответ с прямым согласием на предложенное время. "
        "Сверьте последнее письмо и уберите повторный запрос оригинала."
    ),
    "departure_event_unsupported": (
        "Удалите принятие альтернативы либо подтвердите его полным ответом клиента "
        "и временем получения этого письма."
    ),
    "send_header_missing_from_send": "Добавьте заголовок письма со временем отправки.",
    "reply_text_missing_from_send": "Добавьте к событию отправки цитату из ответа клиента.",
    "receipt_record_missing_from_receipt": "Приведите строку журнала о получении.",
    "required_timeline_event_missing": "В хронологии пропущено подтверждённое событие.",
    "receipt_time_used_as_sending": "Добавьте отдельную цитату со временем отправки.",
    "support_form_send_missing": (
        "В хронологии нет отправки формы в поддержку. Добавьте её с отметкой из документа."
    ),
    "support_form_receipt_conflict": (
        "Сверьте создание карточки с приёмом формы в поддержку. Это отдельное событие, "
        "которое не подтверждает доставку исходного письма об отказе."
    ),
    "support_form_send_conflict": (
        "Сверьте время отправки формы и приведите строку отправки из исходного документа. "
        "Получение формы — отдельное событие."
    ),
    "notification_time_used_as_cancellation": (
        "Время отправки уведомления не подтверждает время отмены. "
        "Укажите время операции поставщика по журналу."
    ),
    "document_time_used_as_cancellation": (
        "Время формирования документа не подтверждает время отмены. "
        "Укажите время операции поставщика и приведите подтверждающую цитату."
    ),
    "authorization_open_used_as_release": "Укажите время снятия резерва по записи auth.reverse.",
    "authorization_release_unverified": (
        "Снятие резерва не подтверждено. Плановый срок и отмена брони не доказывают "
        "разблокировку. Нужна полная строка о выполненной операции auth.reverse."
    ),
    "authorization_release_event_unverified": (
        "Сверьте время снятия с фактической операцией auth.reverse в платёжном журнале. "
        "Если есть только ожидаемый срок, уберите событие снятия из хронологии."
    ),
    "authorization_open_used_as_capture": (
        "Открытие резерва не подтверждает списание. Приведите отдельную запись о списании."
    ),
    "withdrawal_timing_without_original": (
        "Для вывода о времени отказа нужны исходное письмо и отметка о его получении."
    ),
    "withdrawal_message_mismatch": "Квитанция относится к другому письму.",
    "withdrawal_order_mismatch": "Вывод о порядке событий противоречит отметкам времени.",
    "withdrawal_order_equal": (
        "Отказ получен одновременно с отменой. Порядок не установлен. "
        "Выберите «Не подтверждено» и передайте на ручную проверку."
    ),
    "withdrawal_order_unverified": (
        "Для сравнения нужны однозначные отметки получения отказа и фактической отмены. "
        "Время отправки письма не подтверждает его получение."
    ),
    "withdrawal_message_unverified": (
        "Не удалось связать отказ с доставкой. Проверьте оригинал и квитанцию "
        "с одним и тем же Message-ID."
    ),
    "withdrawal_proof_request_incomplete": "Запросите исходное письмо и отметку о его получении.",
    "withdrawal_refusal_text_missing": "Добавьте к факту текст отказа из исходного письма.",
    "follow_up_out_of_scope": "Этот вопрос не относится к запрошенным фактам.",
    "follow_up_already_covered": "Оригинал ответа уже есть в выбранных источниках.",
    "reviewed_refund_sources_unavailable": "Сверьте подтверждение возврата с текущими источниками.",
    "refund_settlement_link_missing": (
        "Сверьте трассу запроса return.submit с выпиской. Нужны подтверждение зачисления "
        "на карту и событие с датой проводки из той же выписки."
    ),
    "refund_booking_mismatch": "Зачисление относится к другой брони или операции.",
    "refund_booking_unverified": (
        "Не удалось связать зачисление с одной бронью и операцией. "
        "Сверьте номер брони, операцию в реестре и выписку."
    ),
    "refund_posting_time_mismatch": (
        "Сверьте время зачисления на карту. Дата выдачи справки не подтверждает дату операции."
    ),
    "refund_event_evidence_missing": "Добавьте цитату об этой банковской операции из источника.",
    "refund_fact_event_conflict": (
        "Выписка подтверждает зачисление возврата, а факт указывает другой исход платежа."
    ),
    "release_not_refund": (
        "Снятие резерва не подтверждает зачисление возврата. "
        "Если списания не было, выберите «Снята блокировка средств». "
        "Для возврата нужны отдельная банковская проводка и её подтверждение в хронологии."
    ),
    "release_not_settlement_event": (
        "Событие «Возврат зачислен» требует отдельной проводки из выписки по этой оплате. "
        "Проверьте время операции и цитату. Запись auth.reverse означает снятие резерва."
    ),
}


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    code: IssueCode
    path: FieldPath
    detail: str | None = None

    @property
    def message(self) -> str:
        return self.detail or _MESSAGES[self.code]


@dataclass(frozen=True, slots=True)
class ResolvedFragment:
    source_id: str
    source_version_id: str
    source_sha256: str
    start_cp: int
    end_cp: int
    fragment: str
    path: FieldPath


@dataclass(frozen=True, slots=True)
class ValidationResult:
    issues: tuple[ValidationIssue, ...] = ()
    fragments: tuple[ResolvedFragment, ...] = ()

    @property
    def state(self) -> Literal["blocked_for_approval", "needs_operator_review"]:
        return "blocked_for_approval" if self.issues else "needs_operator_review"
