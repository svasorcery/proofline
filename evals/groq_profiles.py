"""Rebuild the v6–v11 Groq experiments locally, without credentials or network access."""

import json
from dataclasses import replace
from pathlib import Path

import httpx

from proofline.config import Settings
from proofline.domain.assembly import AssemblyOutput
from proofline.domain.inputs import AnalysisInput, canonical_json, json_digest
from proofline.domain.present_confirmations import IncludedAcceptanceReply
from proofline.providers import live_prompt_v33
from proofline.providers.groq_chat import GroqChatCompletionsProvider, prepare_chat_request
from proofline.providers.live import LivePrompt, PreparedLive
from proofline.providers.live_profile import INSTRUCTIONS, POLICY
from proofline.providers.model_choices import INSTRUCTION, model_choices
from proofline.schema import generated_schema

ARCHIVES = Path(__file__).resolve().parent / "live"
PLAIN = "v3.3-test"
CHOICES = "v3.3-choices-test"
CONFIRMATIONS = "v3.3-confirmations-test"

_BASE = LivePrompt(
    live_prompt_v33.PROMPT_VERSION,
    live_prompt_v33.POLICY_VERSION,
    live_prompt_v33.POLICY,
    INSTRUCTIONS.removesuffix(POLICY) + live_prompt_v33.POLICY,
)
_CHOICES = replace(
    _BASE,
    prompt_version=_BASE.prompt_version + "-choices-v1",
    instructions=_BASE.instructions + INSTRUCTION,
)
_WITH_EXAMPLE = replace(
    _CHOICES,
    prompt_version=_CHOICES.prompt_version + "-confirmations-example-v1",
    instructions=_CHOICES.instructions + live_prompt_v33.SINGLE_DOCUMENT_TIMELINE_EXAMPLE,
)


def _offline(request: httpx.Request) -> httpx.Response:
    raise RuntimeError("Only recorded responses are available in this experiment")


class HistoricalGroq(GroqChatCompletionsProvider):
    """The original Qwen settings are fixed. SDK tests can supply an in-memory reply."""

    def __init__(
        self,
        *,
        groq_prompt_profile: str,
        groq_test_lookup_sources: dict[str, tuple[str, ...]] | None = None,
        groq_test_acceptance_replies: dict[str, dict] | None = None,
        transport: httpx.MockTransport | None = None,
        include_example: bool = True,
    ) -> None:
        if groq_prompt_profile not in (PLAIN, CHOICES, CONFIRMATIONS):
            raise ValueError("Unknown historical Groq profile")
        if groq_prompt_profile == PLAIN and groq_test_lookup_sources:
            raise ValueError("GROQ_TEST_LOOKUP_SOURCES requires a choices experiment")
        if groq_prompt_profile != CONFIRMATIONS and groq_test_acceptance_replies:
            raise ValueError("GROQ_TEST_ACCEPTANCE_REPLIES requires the confirmations experiment")
        if transport is not None and not isinstance(transport, httpx.MockTransport):
            raise TypeError("Historical experiments require httpx.MockTransport")
        self.profile = groq_prompt_profile
        self.lookups = groq_test_lookup_sources or {}
        self.replies = {
            cid: IncludedAcceptanceReply.model_validate(binding)
            for cid, binding in (groq_test_acceptance_replies or {}).items()
        }
        self.include_example = include_example
        settings = Settings(
            _env_file=None,
            database_url="postgresql+psycopg://unused/offline",
            guest_mode=False,
            live_enabled=True,
            llm_provider="groq",
            llm_api_key="offline",
            llm_model="qwen/qwen3.8-27b",
            groq_prompt_profile="v3.2",
            groq_reasoning_effort="medium",
            model_max_output_tokens=4096,
            model_timeout_seconds=90,
        )
        super().__init__(settings, transport=transport or httpx.MockTransport(_offline))

    def prepare(self, input_data: AnalysisInput) -> PreparedLive:
        if self.profile == PLAIN:
            prepared = prepare_chat_request(
                self._settings,
                _BASE,
                generated_schema(),
                "assembly_output",
                canonical_json(input_data.model_dump(mode="json")),
            )
            prepared.generation_profile["request_profile"] = "groq-chat_completions-v33-test-v1"
            return prepared

        reply = self.replies.get(input_data.case_id)
        included = reply is not None and reply.matches(input_data)
        choices = model_choices(
            input_data,
            self.lookups.get(input_data.case_id, ()),
            reply_already_included=included,
            citations=None,
        )
        confirmations = self.profile == CONFIRMATIONS
        # The v10 schema already filtered confirmations. Its prompt acquired the example in v11.
        prompt = _WITH_EXAMPLE if confirmations and self.include_example else _CHOICES
        prepared = prepare_chat_request(
            self._settings, prompt, choices.schema, "assembly_choices", choices.input_json
        )
        profile = prepared.generation_profile
        profile.update(
            request_profile="groq-chat_completions-v33-choices-test-v1",
            provider_schema_version="assembly-choices-v1",
            assembly_schema_sha256=json_digest(generated_schema()),
            provider_lookup_source_ids=list(choices.lookup_source_ids),
        )
        if confirmations:
            profile.update(
                request_profile="groq-chat_completions-v33-confirmations-test-v1",
                provider_covered_requirements=["original_acceptance_reply"] if included else [],
            )
            if included and reply is not None:
                profile["provider_reply_evidence"] = reply.model_dump(
                    mode="json", exclude={"fragment", "event_evidence"}
                )
        return replace(prepared, decode_output=choices.decode)


def verify() -> dict:
    """Compare request bodies and decoded cards to the original records, including the 429."""
    trials = {}
    for version, mode in [
        (6, PLAIN),
        (7, CHOICES),
        (8, CHOICES),
        (9, CHOICES),
        (10, CONFIRMATIONS),
        (11, CONFIRMATIONS),
    ]:
        (folder,) = ARCHIVES.glob(f"v{version}-*")
        preflight = json.loads((folder / "preflight.json").read_bytes())
        for path in sorted(folder.glob("*/run.json")):
            key = f"v{version}/{path.parent.name}"
            run = json.loads(path.read_bytes())
            saved = run["generation_profile"]
            snapshot = AnalysisInput.model_validate_json(json.dumps(run["snapshot"]))
            trial = HistoricalGroq(
                groq_prompt_profile=mode,
                groq_test_lookup_sources={
                    snapshot.case_id: tuple(saved["provider_lookup_source_ids"])
                }
                if saved.get("provider_lookup_source_ids")
                else None,
                groq_test_acceptance_replies={snapshot.case_id: preflight["reply_binding"]}
                if mode == CONFIRMATIONS
                else None,
                include_example=version != 10,
            )
            prepared = trial.prepare(snapshot)
            for field in (
                "request_profile",
                "request_sha256",
                "schema_sha256",
                "prompt_sha256",
                "policy_sha256",
                "provider_schema_version",
                "provider_covered_requirements",
                "provider_reply_evidence",
                "provider_lookup_source_ids",
            ):
                if prepared.generation_profile.get(field) != saved.get(field):
                    raise ValueError(f"{key}: {field} changed")
            if key == "v8/full-V04":
                if run["status"] != "failed" or run["error"]["code"] != "PROVIDER_RATE_LIMITED":
                    raise ValueError(f"{key}: missing recorded rate limit")
                trials[key] = "recorded HTTP 429"
                continue
            raw = run["raw_output"]
            card = (
                prepared.decode_output(raw)
                if prepared.decode_output
                else AssemblyOutput.model_validate_json(raw)
            )
            proposal = json.loads((path.parent / "proposal.json").read_bytes())
            if card.model_dump(mode="json") != proposal["body"]:
                raise ValueError(f"{key}: card changed")
            trials[key] = "matched"
    if len(trials) != 8:
        raise ValueError("Expected eight original attempts")
    return {"new_model_calls": 0, "trials": trials}


if __name__ == "__main__":
    print(json.dumps(verify(), indent=2))
