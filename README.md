# Proofline

**Proofline helps travel support agents verify AI-generated case summaries.** Agents can trace a claim to the customer's message or a transaction record, correct the timeline and decide what evidence to request next.

In the hotel demo, a guest agrees to move **only if the room is quiet and overlooks the courtyard**. The model lists both conditions but marks the offer as accepted. Proofline blocks approval and shows the guest's words alongside the disputed event.

[Run the demo](#run-the-local-demo) · [Review the hotel case](#review-the-hotel-case) · [По-русски о продукте](docs/product/proofline.ru.md) · [Инструкция для оператора](docs/operator-ui.md)

## Run the local demo

You need **Docker with Linux containers and the Compose plugin**. The first build downloads the images and dependencies. You can run the demo without an API key or a local installation of Python or Node.js.

Clone or unzip the repository, then run these commands from its root.

```sh
docker compose -f infrastructure/compose.yml up -d --wait db
docker compose -f infrastructure/compose.yml run --build --rm app migrate
docker compose -f infrastructure/compose.yml run --rm app seed
docker compose -f infrastructure/compose.yml up -d --wait app
```

Open **[the case queue](http://127.0.0.1:8000/)**. The interface is in Russian. On a fresh database, six synthetic cases load in the background. Once ready, four await review and two need corrections (V02 and V04).

**Replay** uses recorded responses without contacting a model. Decisions stay local. The demo sends no messages and makes no bookings or payments.

## Review the hotel case

Open **[V04 · Переписка о корпусе](http://127.0.0.1:8000/cases/V04)** and select **К замечаниям и правкам** (review issues). The two findings appear beside the highlighted hotel correspondence. Approval is disabled.

![The hotel case in Proofline. Two corrections on the left refer to the guest's highlighted conditions in the supplier log on the right.](docs/assets/review-v04.png)

1. Select **Убрать ошибочное принятие**. This removes the false acceptance while keeping the record of when the hotel received the message.
2. Select **Запросить ответ у гостя**. The log has already been checked. The revised draft asks the guest to forward the hotel's confirmation of both conditions for one room.
3. Enter a reason in **Причина исправления**, for example *The hotel has yet to confirm both conditions.* Select **Сохранить новую версию**. Proofline checks the revision again.
4. When **Блокирующих ошибок нет** (no blocking issues) appears, enter a comment in **Комментарий к решению** and select **Подтвердить разбор**. The review is now approved. The hotel still needs to confirm both conditions.

Compare both versions in **Версия разбора** (review history). Re-running `seed` preserves your edits.

### Two more cases to try

- **[V03 · Refund](http://127.0.0.1:8000/cases/V03).** Select **Сверить документы** to see when the payment service submitted the request and when the bank credited the card.
- **[V02 · Missing event](http://127.0.0.1:8000/cases/V02).** Select **К замечаниям и правкам**. The timeline shows receipt at 12:10:00 but omits the customer's submission at 12:09:55. Select **Добавить отправку в хронологию** to add it with the supporting quote.

To stop the demo and retain its history, run `docker compose -f infrastructure/compose.yml stop`. To resume it, run `docker compose -f infrastructure/compose.yml start`.

## How the review works

| Responsibility | Implementation |
| --- | --- |
| The model extracts facts and flags gaps. | A [Pydantic contract](src/proofline/domain/assembly.py) defines the [structured response](contracts/assembly-output.schema.json). Each claim can cite several separate passages. |
| The server checks the evidence. | [Python validators](src/proofline/validation/) locate exact quotes in the selected document versions, distinguish sending from receipt and flag contradictions. |
| The agent checks meaning and completeness. | The [React and TypeScript workspace](frontend/src/CaseWorkspace.tsx) shows the original text, lets the agent revise a claim and requires an explicit decision. |
| The system preserves history. | [FastAPI and PostgreSQL](docs/api.md) keep the input snapshot, model output, revisions, checks and decisions separate. A late result cannot overwrite a newer decision. |

### Architecture decisions

- [Why send all selected evidence in one request?](docs/adr/0001-full-context.md) The six-case comparison and the trade-off between fewer calls and fewer edits.
- [Why does approval stay with the agent?](docs/adr/0002-human-approval.md) How a valid model response can still contain a contradiction.
- [What happens if the evidence changes after approval?](docs/adr/0003-review-history.md) How revisions preserve past decisions and prevent late results from replacing them.

## What the experiments showed

In a [scripted comparison on six cases](docs/research/operator-study-v2.md), filling in a blank form took **160 actions**. Reviewing and correcting a draft prepared from all available documents took **33**. Both workflows opened the same 15 primary documents. The study did not measure human review time.

A [separate live trial](docs/live-acceptance-stage-4-v05-fact-2026-11-25.md) passed the rubric on six synthetic cases with GPT-OSS 20B on Groq. This result applies to that test configuration. [Research notes](docs/research.md) cover the recorded baseline, harder cases and remaining errors.

## Develop and check

- [Development guide](docs/development.md) — prerequisites, tests, builds and the browser walkthrough.
- [API reference](http://127.0.0.1:8000/docs) — interactive endpoints while the demo is running.
- [Validation example](docs/validation.md) and [implementation spec](docs/spec.md) — the library interface and review rules.
- [Live provider setup](docs/live-provider.md) and [guest workspaces](docs/guest-demo.md) — optional modes with separate controls.
- [Recorded baseline](evals/baselines/v3/README.md) and [CI workflow](.github/workflows/checks.yml) — reproducible checks and their scope.
