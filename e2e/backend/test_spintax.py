"""specs/004-sequence-variants US1 (FR-001–FR-005, SC-001): spintax picks one option per group for each email, the
recorded text is what was sent, malformed spintax is refused on save, the preview spins, escapes stay literal."""

import re

from conftest import FIRST_STEP, enrollments, fast_rules, four_mailboxes, make_campaign, many_leads, ok, query, start_campaign
from harness import fixtures, mail

SUBJECT = "{Hi|Hello|Hey} {{firstName}}"
BODY = "{Quick {idea|thought}|One question} for {{company}}.\n\n\\{literal\\} stays."
LEFTOVER = re.compile(r"[{}|]")


def test_each_email_gets_one_option_per_group_and_the_record_matches(api, clock) -> None:
    keys = many_leads(30)
    four_mailboxes(api)
    step = FIRST_STEP | {"subject": SUBJECT, "body": BODY}
    start_campaign(api, clock, keys, steps=[step], rules=fast_rules(), add_mailbox=False, gap_minutes=1)
    greetings, openings = set(), set()
    runs = {r["email"]: r for r in query(
        "select r.subject, r.body, l.email from outreach.eo_step_runs r join outreach.eo_enrollments e on e.id = r.enrollment_id "
        "join outreach.eo_leads l on l.id = e.lead_id where r.status = 'sent'")}  # fmt: skip
    assert len(runs) == 30
    for key in keys:
        address = fixtures.LEADS[key].email
        (got,) = mail.messages(address)
        subject, body = got["Subject"], got.get_content().replace("\r\n", "\n")
        assert subject.endswith(" Pat") and not LEFTOVER.search(subject)
        greetings.add(subject.split(" ")[0])
        first_line = body.split("\n")[0]
        assert not LEFTOVER.search(first_line)
        openings.add(first_line.split(" for ")[0])
        assert "{literal} stays." in body
        assert (runs[address]["subject"], body.startswith(runs[address]["body"])) == (subject, True)
    assert greetings == {"Hi", "Hello", "Hey"}
    assert openings == {"Quick idea", "Quick thought", "One question"}


def test_malformed_spintax_is_refused_on_save(api) -> None:
    bad = FIRST_STEP | {"body": "{Hi|Hello there"}
    res = api.post("/campaigns", json={"name": "Bad spintax", "channel": "email", "steps": [bad]})
    assert res.status_code == 422 and "Email 1" in res.text and "never closed" in res.text


def test_the_check_endpoint_counts_versions_and_explains_mistakes(api) -> None:
    good = ok(api.post("/campaigns/spintax", json={"text": SUBJECT + " " + BODY, "seed": 3}))
    assert good["valid"] is True and good["versions"] == 9 and "{{firstName}}" in good["sample"]
    assert not re.search(r"\{[^{}]*\|", good["sample"].replace("{{firstName}}", "").replace("{{company}}", ""))
    bad = ok(api.post("/campaigns/spintax", json={"text": "Hi {Ana|Ben"}))
    assert bad == {"valid": False, "error": bad["error"], "versions": 0, "sample": ""} and "never closed" in bad["error"]


def test_the_preview_shows_one_spun_version(api, clock) -> None:
    step = FIRST_STEP | {"subject": SUBJECT, "body": BODY}
    campaign = start_campaign(api, clock, ["lead1"], steps=[step], send=False)
    enrollment = enrollments(campaign["id"])[fixtures.LEADS["lead1"].email]
    email1 = ok(api.post(f"/enrollments/{enrollment['id']}/preview"))["emails"][0]
    assert email1["state"] == "ready"
    assert email1["subject"] in ("Hi Mia", "Hello Mia", "Hey Mia")
    assert "{literal} stays." in email1["body"] and not LEFTOVER.search(email1["body"].split("\n")[0])


def test_a_campaign_with_spintax_saves_and_plain_text_is_untouched(api) -> None:
    campaign = make_campaign(api, [FIRST_STEP | {"body": "{{email1Body}}\n\nKeep {this} and a|b."}], activate=False)
    assert campaign["steps"][0]["body"].endswith("Keep {this} and a|b.")
