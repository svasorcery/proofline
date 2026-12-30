"""Structured blocking issues and source-bound evidence; never an approval decision."""

from dataclasses import dataclass
from typing import Literal

type FieldPath = tuple[str | int, ...]
type IssueCode = str

# Keep historical messages stable even if the operator UI changes.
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
    "acceptance_fact_event_conflict": (
        "Принятие альтернативы требует подтверждённого безусловного согласия."
    ),
    "departure_consent_missing": (
        "Нужен полный ответ клиента с явным согласием на предложенное время выезда. "
        "Проверьте последнее письмо. Если ответ неоднозначен, запросите уточнение."
    ),
    "departure_event_unsupported": (
        "Удалите принятие альтернативы либо подтвердите его полным ответом клиента "
        "и временем получения этого письма."
    ),
    "support_form_send_missing": (
        "В хронологии нет отправки формы в поддержку. Добавьте её с отметкой из документа."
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
    "refund_settlement_link_missing": (
        "Сверьте трассу запроса return.submit с выпиской. Нужны подтверждение зачисления "
        "на карту и событие с датой проводки из той же выписки."
    ),
    "refund_event_evidence_missing": "Добавьте цитату об этой банковской операции из источника.",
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
