"""specs/004-sequence-variants T006 (FR-021, SC-006): a campaign without variants, spintax groups or subsequences sends
exactly what it sent before Phase 3. Text with a lone brace, a {placeholder} and a bar outside braces is not spintax.
A regression guard: it passes before and after this phase."""

from conftest import FIRST_STEP, follow_up, query, send_rounds, start_campaign
from harness import fixtures, mail
from harness.ticks import stand_in_text

PS = "P.S. {name} stays as written, so do a|b and a lone { brace."


def test_plain_steps_send_their_text_unchanged(api, clock) -> None:
    step1 = FIRST_STEP | {"body": "{{email1Body}}\n\n" + PS}
    campaign = start_campaign(api, clock, ["lead1", "lead2"], steps=[step1, follow_up(2)])
    clock.advance(days=2)
    send_rounds(clock, 2, campaign_id=campaign["id"])
    for key in ("lead1", "lead2"):
        lead = fixtures.LEADS[key]
        got = mail.messages(lead.email)
        assert len(got) == 2
        first, second = (m.get_content().replace("\r\n", "\n") for m in got)
        subject, body = lead.first_email  # type: ignore[misc]
        assert got[0]["Subject"] == subject
        assert first.startswith(body + "\n\n" + PS)
        assert second.startswith(stand_in_text(2, lead.first_name))
        assert got[1]["Subject"] == f"Re: {subject}"
    runs = query("select body, variant, subsequence_id from outreach.eo_step_runs where status = 'sent' order by ran_at")
    assert len(runs) == 4
    assert all(r["variant"] is None and r["subsequence_id"] is None for r in runs)
    assert sum(PS in r["body"] for r in runs) == 2
