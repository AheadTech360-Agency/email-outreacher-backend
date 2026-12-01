"""Spintax for Coldbrew's own email steps (specs/004-sequence-variants US1, research R1): `{Hi|Hello}` picks one option
for each email; groups nest (`{Quick {idea|thought}|One question}`).

What is never spintax, so existing text keeps its exact bytes (FR-021):
- `{{variable}}` and `{{variable|fallback}}` (filled in afterwards by own_mail.render);
- braces with no bar at their own level: `{name}`, a lone `{` or `}`, `{}`;
- a bar outside braces, and `\\{ \\| \\}` (written as plain `{ | }`).

The only mistake is a `{` that holds a bar but is never closed. Pure: no database, no I/O.
"""

import random
from dataclasses import dataclass

VERSIONS_CAP = 10_000


class SpintaxError(ValueError):
    pass


@dataclass
class _Group:
    options: list[list]  # each option: a list of str and _Group


def _parse(text: str, i: int, inside: bool) -> tuple[list, int, str | None]:
    """Items until the end of the text, or (inside a group) until a `|` or `}` at this level, which is returned."""
    items: list = []
    buf: list[str] = []
    n = len(text)

    def flush() -> None:
        if buf:
            items.append("".join(buf))
            buf.clear()

    while i < n:
        if text.startswith("{{", i):
            end = text.find("}}", i + 2)
            if end != -1:
                buf.append(text[i : end + 2])
                i = end + 2
                continue
        c = text[i]
        if c == "\\" and i + 1 < n and text[i + 1] in "{|}":
            buf.append(text[i + 1])
            i += 2
            continue
        if c == "{":
            flush()
            group, i = _parse_group(text, i + 1)
            items.extend(group)
            continue
        if inside and c in "|}":
            flush()
            return items, i, c
        buf.append(c)
        i += 1
    flush()
    return items, n, None


def _parse_group(text: str, start: int) -> tuple[list, int]:
    """After a `{`: a group if it has a bar at its own level, else the braces are plain text."""
    options: list[list] = []
    i, bar = start, False
    while True:
        items, i, end = _parse(text, i, inside=True)
        options.append(items)
        if end == "|":
            bar, i = True, i + 1
            continue
        if end == "}":
            i += 1
            break
        if bar:  # the text ended inside a group that has options
            near = text[max(0, start - 1) : start + 30].split("\n")[0]
            raise SpintaxError(f"A {{ is never closed (at '{near}').")
        return ["{", *options[0]], i
    if not bar:
        return ["{", *options[0], "}"], i
    return [_Group(options)], i


def parse(text: str) -> list:
    """The text as plain strings and groups; SpintaxError when a group is never closed."""
    items, _, _ = _parse(text or "", 0, inside=False)
    return items


def check(text: str) -> str | None:
    """The mistake in this text's spintax, as a sentence, or None when it's fine (FR-002)."""
    try:
        parse(text)
    except SpintaxError as exc:
        return str(exc)
    return None


def _count(items: list, cap: int) -> int:
    total = 1
    for item in items:
        if isinstance(item, _Group):
            total *= min(cap, sum(_count(option, cap) for option in item.options))
            total = min(total, cap)
    return total


def versions(text: str, cap: int = VERSIONS_CAP) -> int:
    """How many different texts it can produce, at most `cap` (the editor shows "10,000+")."""
    return _count(parse(text), cap)


def _spin(items: list, rng: random.Random) -> str:
    out = []
    for item in items:
        out.append(_spin(rng.choice(item.options), rng) if isinstance(item, _Group) else item)
    return "".join(out)


def spin(text: str, rng: random.Random | None = None) -> str:
    """One version: an option picked for each group, escapes written out plainly (FR-001, FR-005)."""
    return _spin(parse(text), rng or random.Random())
