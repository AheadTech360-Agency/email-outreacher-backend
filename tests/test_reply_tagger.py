"""services/reply_tagger.py (specs/003-master-inbox research R3): Claude tags a real reply Interested, Not interested or
Neutral; Neutral whenever it fails, declines, can't be read or isn't sure; what it was sent is capped."""

import asyncio
from types import SimpleNamespace

import anthropic
import httpx

from services.reply_tagger import MAX_TEXT, ReplyTag, ReplyTagger, default_tagger


class FakeMessages:
    def __init__(self, result=None, error: Exception | None = None) -> None:
        self.result, self.error, self.calls = result, error, []

    async def parse(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.result


class FakeClient:
    def __init__(self, messages: FakeMessages) -> None:
        self.messages = messages

    async def close(self) -> None:
        pass


def _response(parsed: ReplyTag | None, stop_reason: str = "end_turn"):
    return SimpleNamespace(parsed_output=parsed, stop_reason=stop_reason, usage=SimpleNamespace(input_tokens=900, output_tokens=12))


def _tag(result=None, error=None, reply="Yes please, send times.", answered="Quick idea. Worth a chat?"):
    messages = FakeMessages(result, error)
    tagger = ReplyTagger("key", "claude-haiku-5-5", client=FakeClient(messages))
    return asyncio.run(tagger.tag(reply, answered)), messages


def test_a_sure_answer_is_kept_with_its_tokens() -> None:
    got, messages = _tag(_response(ReplyTag(tag="interested", sure=True)))
    assert (got.tag, got.model, got.input_tokens, got.output_tokens, got.error) == ("interested", "claude-haiku-5-5", 900, 12, None)
    call = messages.calls[0]
    assert call["model"] == "claude-haiku-5-5" and call["output_format"] is ReplyTag
    assert "Yes please, send times." in call["messages"][0]["content"] and "Worth a chat?" in call["messages"][0]["content"]


def test_not_sure_is_neutral() -> None:
    got, _ = _tag(_response(ReplyTag(tag="not_interested", sure=False)))
    assert got.tag == "neutral" and got.error is None and got.input_tokens == 900


def test_a_refusal_or_an_unreadable_answer_is_neutral_with_a_reason() -> None:
    refused, _ = _tag(_response(None, stop_reason="refusal"))
    assert refused.tag == "neutral" and refused.error
    unreadable, _ = _tag(_response(None))
    assert unreadable.tag == "neutral" and unreadable.error


def test_an_api_error_is_neutral_with_the_readable_message() -> None:
    error = anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
    got, _ = _tag(error=error)
    assert got.tag == "neutral" and got.error == "Couldn't reach Claude." and got.input_tokens == 0


def test_what_claude_is_sent_is_capped() -> None:
    _, messages = _tag(_response(ReplyTag(tag="neutral", sure=True)), reply="x" * 20_000, answered="q" * 20_000)
    content = messages.calls[0]["messages"][0]["content"]
    assert content.count("x") == MAX_TEXT and content.count("q") == MAX_TEXT  # neither letter is in the prompt's own words


def test_no_key_no_tagger() -> None:
    assert default_tagger(SimpleNamespace(anthropic_api_key=None, claude_scoring_model="claude-haiku-5-5", anthropic_base_url=None)) is None
    assert default_tagger(SimpleNamespace(anthropic_api_key="  ", claude_scoring_model="claude-haiku-5-5", anthropic_base_url=None)) is None
    tag = default_tagger(SimpleNamespace(anthropic_api_key="sk-test", claude_scoring_model="claude-haiku-5-5", anthropic_base_url=None))
    assert callable(tag)
