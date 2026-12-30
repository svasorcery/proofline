# Proofline

**По-русски о продукте:** [Proofline: на чём основан ответ](docs/product/proofline.ru.md) – иллюстрированный рассказ об операторе, источниках и проверке разбора; описывает конечный вид проекта. [Версия для чтения одним файлом](docs/product/proofline.ru.html).

Proofline is a personal portfolio project for preparing an operator's review of a customer case: facts, source evidence, a timeline and specific missing confirmations. It does not authorise refunds, execute payments or send messages to customers.

**Current status — Stage 4 live acceptance passed.** All six synthetic cases passed the quality rubric on one closed Groq Free test instance using GPT-OSS 20B. The replay-backed operator workflow is verified. Review facts and chronology beside their sources, correct a proposal as a new revision, and record an explicit human decision. PostgreSQL preserves source versions, analysis runs, validation checks and decision history. Opt-in OpenAI, DeepSeek, Groq and Anthropic adapters are covered by offline SDK/HTTP tests. See the [Stage 4 acceptance report](docs/live-acceptance-stage-4-v05-fact-2026-11-25.md), [earlier six-case series](docs/live-acceptance-stage-4-source-claims-2026-11-25.md) and [public demo review](docs/solution-review-2026-11-18.md).

The default live policy is a v3.2 candidate with [offline verification](docs/v3.2-offline-verification-2026-11-16.md). Its [separate Responses trial](docs/live-acceptance-v3.2-2026-11-16.md) stopped on the first request with `json_validate_failed`, producing no card. A [two-request Groq Chat trial on 17 November](docs/live-acceptance-groq-chat-2026-11-17.md) returned two schema-valid cards. V02 retained a semantic error and V04 had insufficient event evidence.

A [separate Qwen comparison](docs/live-acceptance-qwen-2026-11-17.md) used the same v3.2 instruction and schema for V02/V04. V02 handled the withdrawal uncertainty correctly but omitted a timeline event; V04 was blocked for duplicated facts, a nonliteral fragment and repeated snapshot lookup. Neither model passed the full quality criteria on these two cases.

## Run the local demo

Start Docker with Linux containers and the Compose plugin. The first build downloads the pinned images and dependencies. A fresh checkout needs no API key, host Python or Node installation, local notes or external data. Run these commands from the repository root.

```sh
docker compose -f infrastructure/compose.yml up -d --wait db
docker compose -f infrastructure/compose.yml run --build --rm app migrate
docker compose -f infrastructure/compose.yml run --rm app seed
docker compose -f infrastructure/compose.yml up -d --wait app
```

Open [the operator queue](http://127.0.0.1:8000). With a fresh database, six synthetic cases are prepared in the background using recorded Replay answers. Once preparation finishes, four cases await review and two require corrections. Live calls always require an explicit request.

1. Open V03 and select **Сверить документы** to compare the refund request with the bank statement.
2. Open V02 and check the missing form submission against the receipt timestamp.
3. Open V04 and correct the unsupported acceptance and repeated lookup. Review the new revision alongside the original before recording a decision.

See the [operator guide](docs/operator-ui.md) for the follow-up and relocation flows. Re-running seed preserves existing edits. Set `AUTO_PREPARE_REPLAY=false` before starting the app for manual preparation. To stop the demo while keeping its history, run `docker compose -f infrastructure/compose.yml stop`.

The built UI and API share one loopback origin; the application database has no host port. The demo has one local operator and one API process. No model credentials are required. [API documentation](http://127.0.0.1:8000/docs) remains available, and `python examples/replay_walkthrough.py` exercises the correction and review workflow through HTTP. See [API usage and boundaries](docs/api.md) before changing deployment or data.

## Develop and check

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then run from the repository root:

```sh
uv sync --locked
uv run --locked pytest -m "not postgres"
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy src
uv run --locked python -m proofline.schema --check contracts/assembly-output.schema.json
```

Python 3.12 is the local default; the package supports Python 3.12+. Dependencies are recorded in `uv.lock`. PostgreSQL integration and concurrency tests require the dedicated test database; [development instructions](docs/development.md) give the commands. Complete verification includes both pytest groups, the frozen baseline, frontend checks and the browser/Compose walkthrough.

For frontend development, use Node 24.22.3 and the committed npm lockfile:

```sh
npm --prefix frontend ci
npm --prefix frontend run format:check
npm --prefix frontend run lint
npm --prefix frontend run check:api
npm --prefix frontend test
npm --prefix frontend run build
```

The [CI workflow](.github/workflows/checks.yml) checks Python 3.12/3.14 on Linux and Windows, real PostgreSQL on Linux, frontend types and tests, and browser scenarios against the built application. These checks make no model calls.

The public entry point is `validate_assembly(output, context)`. Shape errors raise Pydantic `ValidationError`; semantic inconsistencies return field-specific issues with machine codes and readable messages. Resolved fragments include the source version, SHA256 and Unicode code-point offsets. A result with no blocking issues is always `needs_operator_review`, never an approval. See the [runnable usage example](docs/validation.md).

## Check the recorded baseline

Run from the repository root with Python 3.12+; verified here on Python 3.14.6. No third-party packages, API keys, network access or Codex CLI are required.

```sh
python -B -X utf8 -m unittest discover -s evals/baselines/v3 -p "test_*.py"
python -B -X utf8 evals/baselines/v3/verify.py
```

The suite includes the original 19 regressions and two relocation/integrity tests. The verifier checks exact artifact hashes, reference data, recorded inputs, outputs and scores. It reproduces **7/9 complete passes, 72 literal fragments and 13 correct requested fact values**. V02 retains its missing timeline event; V04 retains its contradiction and is blocked by a separate post-run guard. Successful checks still require operator review.

These commands make no model calls and do not rewrite recorded results. The corrected v3.1 policy is **unmeasured**. All business data is synthetic; reference answers and reviews were AI-produced, with no independent human labelling or demonstrated ROI.

## Repository map

| Location | Purpose |
| --- | --- |
| [docs/spec.md](docs/spec.md) | Current implementation contract |
| [docs/development.md](docs/development.md) | Working with the repository and the next milestone |
| [docs/api.md](docs/api.md) | HTTP workflow, versions, conflicts and local configuration |
| [docs/live-provider.md](docs/live-provider.md) | Opt-in live configuration, failure handling and acceptance results |
| [docs/operator-ui.md](docs/operator-ui.md) | Operator workflow, demonstration stories and version history |
| [docs/guest-demo.md](docs/guest-demo.md) | Closed guest workspaces with separate case copies and Replay history |
| [docs/validation.md](docs/validation.md) | Library usage, validation boundaries and supported timestamp format |
| [docs/research.md](docs/research.md) | Research decisions, evidence and limitations |
| [contracts](contracts/) | Exported output schema |
| [src/proofline](src/proofline/) | Typed library, transactional services and HTTP API |
| [frontend](frontend/) | React/TypeScript UI, generated HTTP types and browser checks |
| [tests](tests/) | Unit, PostgreSQL, HTTP and concurrency checks |
| [infrastructure](infrastructure/) | Pinned container images and local Compose paths |
| [fixtures](fixtures/README.md) | Synthetic cases and recorded replay inputs/outputs |
| [evals/baselines/v3](evals/baselines/v3/README.md) | Frozen measured baseline and offline verification |
| `notes/` | Optional local import archives and working notes; ignored by Git |

The application uses Python/FastAPI/Pydantic, SQLAlchemy, PostgreSQL, the official OpenAI SDK, HTTPX and React/TypeScript/Vite. Select the live provider, model and backend key through `LLM_PROVIDER`, `LLM_MODEL` and `LLM_API_KEY`. Groq Free passed closed acceptance with GPT-OSS 20B and remains subject to account quotas. Live needs a separately approved API model and invocation budget. Routine checks run offline. [Implementation order](docs/spec.md#порядок-реализации).
