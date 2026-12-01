"""The Master Inbox's reply tags (specs/003-master-inbox FR-011, research R3): Claude reads a lead's real reply, with
the email it answers, and says Interested, Not interested or Neutral. Anything else (an error, a refusal, an answer that
can't be read, or Claude not being sure) is Neutral. The inbox reader calls it after a pass has recorded every
mailbox's mail, so tagging never delays a reply showing up, and records each call on the usage ledger.

The cheaper model Coldbrew already uses for scoring (CLAUDE_SCORING_MODEL); about a tenth of a cent per reply."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal

import anthropic
from pydantic import BaseModel, Field

from services.claude import error_message

MAX_TEXT = 4_000  # characters of the reply, and of the email it answers, Claude is sent
MAX_TOKENS = 200

SYSTEM = """You sort replies to cold sales emails for a sales team's shared inbox.

Read the lead's reply (and the email of ours it answers) and pick one tag:
- interested: they want to talk, ask for a time, pricing, details or a demo, or say yes in any way.
- not_interested: they decline, say no, not now, not a fit, already have a solution, or ask to stop.
- neutral: anything else: a question that isn't buying interest, a referral to someone else, a short thanks, or unclear.

Set sure to false when the reply could reasonably be read two ways."""


class ReplyTag(BaseModel):
    tag: Literal["interested", "not_interested", "neutral"]
    sure: bool = Field(description="False when the reply could reasonably be read two ways.")


@dataclass
class TagResult:
    tag: str  # interested | not_interested | neutral
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    error: str | None = None  # why Claude gave no tag (the tag is then neutral)


Tagger = Callable[[str, str], Awaitable[TagResult]]


class ReplyTagger:
    def __init__(self, api_key: str, model: str, client: Any = None, base_url: str | None = None) -> None:
        self._client = client or anthropic.AsyncAnthropic(api_key=api_key, base_url=base_url, max_retries=2, timeout=20.0)
        self._model = model

    async def aclose(self) -> None:
        await self._client.close()

    async def tag(self, reply_text: str, answered_text: str) -> TagResult:
        content = (f"The lead's reply:\n<reply>\n{reply_text.strip()[:MAX_TEXT]}\n</reply>\n\n"
                   f"Our email it answers:\n<email>\n{answered_text.strip()[:MAX_TEXT]}\n</email>")  # fmt: skip
        try:
            response = await self._client.messages.parse(
                model=self._model,
                max_tokens=MAX_TOKENS,
                system=SYSTEM,
                output_config={"effort": "low"},
                output_format=ReplyTag,
                messages=[{"role": "user", "content": content}],
            )
        except anthropic.APIError as exc:
            return TagResult("neutral", self._model, error=error_message(exc))
        tokens = {"input_tokens": response.usage.input_tokens, "output_tokens": response.usage.output_tokens}
        if response.stop_reason == "refusal":
            return TagResult("neutral", self._model, error="Claude declined to tag this reply.", **tokens)
        parsed = response.parsed_output
        if parsed is None:
            return TagResult("neutral", self._model, error="Claude's answer couldn't be read.", **tokens)
        return TagResult(parsed.tag if parsed.sure else "neutral", self._model, **tokens)


def default_tagger(settings: Any) -> Tagger | None:
    """The real tagger when the workspace's Claude key is set (ANTHROPIC_API_KEY), else None: replies stay Neutral."""
    key = (settings.anthropic_api_key or "").strip()
    if not key:
        return None
    tagger = ReplyTagger(key, settings.claude_scoring_model, base_url=getattr(settings, "anthropic_base_url", None))
    return tagger.tag
