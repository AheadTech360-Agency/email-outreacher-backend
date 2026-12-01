"""specs/002-sending-rules US3 (FR-012–FR-017): the one-click unsubscribe link and headers.

Links point at the harness dashboard (APP_URL = http://localhost:3100); the one-click request is made the way a mail
provider makes it (RFC 8058): a POST with the body `List-Unsubscribe=One-Click`, no sign-in, no cookies."""

import re

import httpx

from conftest import FIRST_STEP, add_sender, blacklist, enroll, enrollments, follow_up, make_campaign, ok, query, send_rounds
from harness import fixtures, mail

SENDER = "send1@coldbrew.test"
APP = "http://localhost:3100"
LINK = re.compile(r"^(?P<text>.+): (?P<url>http://localhost:3100/unsubscribe/(?P<token>[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+))\s*$", re.M)


def _sent(api, clock, rules: dict, steps: list | None = None, emails: int = 1, key: str = "lead1"):
    add_sender(api, SENDER)
    campaign = make_campaign(api, steps or [FIRST_STEP, follow_up(2)], rules=rules)
    enroll(api, campaign["id"], [key])
    for _ in range(emails):
        send_rounds(clock, 1, campaign_id=campaign["id"])
    return campaign, mail.messages(fixtures.LEADS[key].email)


def _link(msg) -> re.Match | None:
    return LINK.search(msg.get_content())


def _one_click(url: str) -> httpx.Response:
    return httpx.post(f"{url}/one-click", content=b"List-Unsubscribe=One-Click",
                      headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=30)  # fmt: skip


def test_every_email_carries_the_link_and_the_one_click_headers(api, clock) -> None:
    _, inbox = _sent(api, clock, {"unsubscribeLink": "all", "unsubscribeText": "Unsubscribe"}, emails=2)
    assert len(inbox) == 2
    for msg in inbox:
        found = _link(msg)
        assert found and found["text"].strip().endswith("Unsubscribe"), msg.get_content()
        header = msg["List-Unsubscribe"]
        assert f"<{found['url']}/one-click>" in header and "<mailto:send1@coldbrew.test?subject=unsubscribe>" in header
        assert msg["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    assert _link(inbox[0])["token"] == _link(inbox[1])["token"]  # one link per lead in a campaign


def test_first_email_only(api, clock) -> None:
    _, inbox = _sent(api, clock, {"unsubscribeLink": "first"}, emails=2)
    assert _link(inbox[0]) and not _link(inbox[1])
    assert inbox[1]["List-Unsubscribe-Post"] is None


def test_link_off_keeps_todays_header_only(api, clock) -> None:
    _, inbox = _sent(api, clock, {"unsubscribeLink": "off"})
    assert not _link(inbox[0])
    assert inbox[0]["List-Unsubscribe"] == "<mailto:send1@coldbrew.test?subject=unsubscribe>"
    assert inbox[0]["List-Unsubscribe-Post"] is None


def test_one_click_unsubscribes_the_lead_without_signing_in(api, clock) -> None:
    campaign, inbox = _sent(api, clock, {"unsubscribeLink": "all"})
    url = _link(inbox[0])["url"]
    address = fixtures.LEADS["lead1"].email

    # Opening the page (what a link scanner does) changes nothing.
    page = httpx.get(url, timeout=30)
    assert page.status_code == 200
    assert query("select count(*) as n from outreach.eo_inbound_events")[0]["n"] == 0

    res = _one_click(url)
    assert res.status_code == 200, res.text
    row = enrollments(campaign["id"])[address]
    assert (row["status"], row["stop_reason"]) == ("stopped", "unsubscribed")
    entry = next(e for e in blacklist(api) if e["keyValue"] == address)
    assert (entry["reason"], entry["source"]) == ("unsubscribed", "unsubscribe_link")

    # The same link again: still fine, nothing recorded twice.
    assert _one_click(url).status_code == 200
    assert query("select count(*) as n from outreach.eo_inbound_events where type = 'unsubscribe'")[0]["n"] == 1
    assert len([e for e in blacklist(api) if e["keyValue"] == address]) == 1


def test_an_altered_link_does_nothing_and_says_nothing(api, clock) -> None:
    _, inbox = _sent(api, clock, {"unsubscribeLink": "all"})
    url = _link(inbox[0])["url"]
    altered = url[:-1] + ("A" if url[-1] != "A" else "B")
    res = _one_click(altered)
    assert res.status_code == 404
    assert "isn't valid" in res.text and fixtures.LEADS["lead1"].email not in res.text
    assert query("select count(*) as n from outreach.eo_inbound_events")[0]["n"] == 0


def test_changed_settings_apply_to_emails_not_yet_sent_and_old_links_still_work(api, clock) -> None:
    campaign, inbox = _sent(api, clock, {"unsubscribeLink": "all", "unsubscribeText": "Unsubscribe"})
    old_url = _link(inbox[0])["url"]
    current = ok(api.get(f"/campaigns/{campaign['id']}"))
    body = {"name": current["name"], "channel": "email", "schedule": current["schedule"],
            "steps": [{k: s[k] for k in ("delayDays", "action", "threadMode", "subject", "body")} for s in current["steps"]],
            "rules": current["rules"] | {"unsubscribeText": "Stop these emails"}}  # fmt: skip
    ok(api.patch(f"/campaigns/{campaign['id']}/status", json={"status": "paused"}))  # editing needs a pause (US7)
    ok(api.put(f"/campaigns/{campaign['id']}", json=body))
    ok(api.patch(f"/campaigns/{campaign['id']}/status", json={"status": "active"}))
    send_rounds(clock, 1, campaign_id=campaign["id"])
    second = mail.messages(fixtures.LEADS["lead1"].email)[1]
    assert _link(second)["text"].strip().endswith("Stop these emails")
    assert _one_click(old_url).status_code == 200
