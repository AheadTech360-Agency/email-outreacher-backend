from uuid import uuid4

import pytest

from tests.conftest import ICP_ID, WORKSPACE_ID

WS = {"X-Workspace-Id": str(WORKSPACE_ID)}


def test_list_icps_without_profile(client) -> None:
    response = client.get("/api/v1/icps", headers=WS)
    assert response.status_code == 200
    [icp] = response.json()
    assert icp["id"] == str(ICP_ID)
    assert icp["searchTerms"] == ["med spa"]
    assert icp["companyCount"] == 1
    assert icp["profile"] is None
    # Every Lead Intel field comes through, camelCased.
    assert (icp["sources"], icp["anyOf"], icp["noneOf"], icp["instagramAnyOf"]) == (
        ["website_text", "instagram_bio"], ["med spa"], ["school"], ["botox"],
    )  # fmt: skip
    assert (icp["requireAll"], icp["minFollowers"], icp["maxFollowers"], icp["requiresWebsite"], icp["minReviews"]) == (
        False, 500, None, True, 10,
    )  # fmt: skip


def test_get_unknown_icp_is_404(client) -> None:
    assert client.get(f"/api/v1/icps/{uuid4()}").status_code == 404


def test_save_profile_then_read_it_back(client) -> None:
    body = {"titles": ["Owner", "Founder"], "offer": "More bookings", "enabledSources": ["instagram"]}
    saved = client.put(f"/api/v1/icps/{ICP_ID}/profile", json=body, headers=WS)
    assert saved.status_code == 200
    assert saved.json()["titles"] == ["Owner", "Founder"]

    profile = client.get(f"/api/v1/icps/{ICP_ID}", headers=WS).json()["profile"]
    assert profile["offer"] == "More bookings"
    assert profile["enabledSources"] == ["instagram"]


def test_profiles_are_per_workspace(client) -> None:
    client.put(f"/api/v1/icps/{ICP_ID}/profile", json={"offer": "x"}, headers=WS)
    assert client.get(f"/api/v1/icps/{ICP_ID}", headers={"X-Workspace-Id": str(uuid4())}).json()["profile"] is None
    assert client.get(f"/api/v1/icps/{ICP_ID}").json()["profile"] is None


def test_save_profile_needs_a_workspace(client) -> None:
    assert client.put(f"/api/v1/icps/{ICP_ID}/profile", json={}).status_code == 400
    other = {"X-Workspace-Id": str(uuid4())}
    assert client.put(f"/api/v1/icps/{ICP_ID}/profile", json={}, headers=other).status_code == 404


def test_save_profile_for_unknown_icp_is_404(client) -> None:
    assert client.put(f"/api/v1/icps/{uuid4()}/profile", json={}, headers=WS).status_code == 404


class FakeIcpWriter:
    def __init__(self) -> None:
        self.added: list[dict] = []
        self.updated, self.deleted, self.businesses = [], [], 0

    async def name_taken(self, name):
        return name.lower() in {"med spas", *(a["name"].lower() for a in self.added)}

    async def add_icp(self, created_by, values):
        from datetime import UTC, datetime

        row = {"id": uuid4(), "created_by": created_by, "created_at": datetime.now(UTC), "updated_at": datetime.now(UTC), **values}
        self.added.append(row)
        return row

    async def update_icp(self, icp_id, values):
        self.updated.append((icp_id, values))
        return {"id": icp_id, "name": "Med spas", **values}

    async def businesses_in(self, icp_id):
        return self.businesses

    async def delete_icp(self, icp_id):
        self.deleted.append(icp_id)
        return True


@pytest.fixture
def writer(client, monkeypatch):
    from config import get_settings
    from dependencies import get_lead_intel_icp_writer
    from main import app

    fake = FakeIcpWriter()
    app.dependency_overrides[get_lead_intel_icp_writer] = lambda: fake
    monkeypatch.setattr(get_settings(), "lead_intel_icp_created_by", uuid4())
    return fake


NEW_ICP = {
    "name": "  Sign shops ",
    "industry": "Printing",
    "priority": 30,
    "sources": ["website_text", "instagram_bio", "website_text"],
    "anyOf": ["sign shop", " Sign Shop ", "", "vinyl signs"],
    "noneOf": ["school"],
    "minFollowers": 100,
    "maxFollowers": 50000,
    "searchTerms": ["sign shop"],
    "places": ["Chicago"],
}


def test_create_icp_with_lead_intel_fields(client, writer) -> None:
    created = client.post("/api/v1/icps", json=NEW_ICP)
    assert created.status_code == 201, created.text
    icp = created.json()
    assert (icp["name"], icp["industry"], icp["priority"], icp["companyCount"], icp["profile"]) == ("Sign shops", "Printing", 30, 0, None)
    assert icp["sources"] == ["website_text", "instagram_bio"]
    assert icp["anyOf"] == ["sign shop", "vinyl signs"]  # trimmed, blanks and repeats dropped
    [row] = writer.added
    assert row["created_by"] is not None and row["min_followers"] == 100


def test_creating_an_icp_sets_up_its_own_campaign(client, writer, no_real_sending) -> None:
    """Coldbrew's own campaign is made at once (specs/010-coldbrew-own-sending US2); CheapSequencer isn't called."""
    created = client.post("/api/v1/icps", json=NEW_ICP)
    assert created.status_code == 201, created.text
    assert created.json()["campaignNote"].startswith('Campaign "Sign shops" is ready in Sending')
    assert [r["name"] for r in no_real_sending.own.values()] == ["Sign shops"]


def test_a_campaign_problem_never_undoes_the_icp(client, writer, no_real_sending) -> None:
    no_real_sending.own_fails = True
    created = client.post("/api/v1/icps", json=NEW_ICP)
    assert created.status_code == 201 and len(writer.added) == 1
    assert created.json()["campaignNote"] == "Campaign not set up: RuntimeError. It's made on the next sending pass."


def test_create_icp_validation(client, writer) -> None:
    assert client.post("/api/v1/icps", json={**NEW_ICP, "name": "Med Spas"}).status_code == 409
    assert client.post("/api/v1/icps", json={**NEW_ICP, "industry": "  "}).status_code == 422
    assert client.post("/api/v1/icps", json={**NEW_ICP, "sources": ["tiktok"]}).status_code == 422
    assert client.post("/api/v1/icps", json={**NEW_ICP, "minFollowers": 10, "maxFollowers": 5}).status_code == 422
    assert writer.added == []


def test_create_icp_needs_created_by(client, writer, monkeypatch) -> None:
    from config import get_settings

    monkeypatch.setattr(get_settings(), "lead_intel_icp_created_by", None)
    assert client.post("/api/v1/icps", json=NEW_ICP).status_code == 503


# ---------- Archiving and deleting ----------


@pytest.fixture
def campaign(no_real_sending):
    """The ICP's own campaign (specs/010-coldbrew-own-sending), sending."""
    no_real_sending.own[ICP_ID] = {"name": "Med spas", "status": "active"}
    return no_real_sending.own[ICP_ID]


def test_archiving_turns_the_icp_off_and_pauses_its_campaign(client, writer, campaign) -> None:
    r = client.post(f"/api/v1/icps/{ICP_ID}/archive")
    assert r.status_code == 200, r.text
    assert writer.updated == [(ICP_ID, {"enabled": False})] and campaign["status"] == "paused"
    assert r.json()["campaignNote"] == 'Its campaign "Med spas" was paused.'


def test_restoring_turns_it_on_with_its_campaign_as_a_draft(client, writer, campaign) -> None:
    campaign["status"] = "paused"
    r = client.post(f"/api/v1/icps/{ICP_ID}/restore")
    assert r.status_code == 200, r.text
    assert writer.updated == [(ICP_ID, {"enabled": True})] and campaign["status"] == "draft"
    assert "is back, as a draft" in r.json()["campaignNote"]


def test_deleting_an_unused_icp(client, writer, campaign, no_real_sending) -> None:
    assert client.delete(f"/api/v1/icps/{ICP_ID}").status_code == 204
    assert writer.deleted == [ICP_ID] and campaign["status"] == "archived" and no_real_sending.forgotten == [ICP_ID]


def test_an_icp_with_lead_intel_businesses_is_not_deleted(client, writer, campaign, no_real_sending) -> None:
    writer.businesses = 12
    r = client.delete(f"/api/v1/icps/{ICP_ID}")
    assert r.status_code == 409
    assert r.json()["detail"] == "Med spas has 12 Lead Intel businesses in it, so it can't be deleted. Archive it instead."
    assert writer.deleted == [] and campaign["status"] == "active" and no_real_sending.detached == []


def test_an_icp_with_emails_out_is_not_deleted(client, writer, campaign, no_real_sending) -> None:
    no_real_sending.sending_count = 4
    r = client.delete(f"/api/v1/icps/{ICP_ID}")
    assert r.status_code == 409 and r.json()["detail"].startswith("4 emails for Med spas are queued or sent")
    assert writer.deleted == [] and campaign["status"] == "active"


def test_deleting_an_icp_keeps_its_companies_with_no_icp(client, writer, campaign, no_real_sending) -> None:
    """Companies and people under it in Coldbrew don't stop the delete: they're kept, under "No ICP"."""
    no_real_sending.in_use = {"leads": 3, "companies": 40}
    assert client.delete(f"/api/v1/icps/{ICP_ID}").status_code == 204
    assert writer.deleted == [ICP_ID] and no_real_sending.detached == [ICP_ID]


def test_deleting_needs_a_manager(client, writer) -> None:
    from dependencies import get_current_user
    from main import app
    from services.auth import CurrentUser

    app.dependency_overrides[get_current_user] = lambda: CurrentUser(uuid4(), "s@x.com", "S", "sales", [WORKSPACE_ID])
    assert client.delete(f"/api/v1/icps/{ICP_ID}").status_code == 403
    assert client.post(f"/api/v1/icps/{ICP_ID}/archive").status_code == 403
    assert writer.deleted == [] and writer.updated == []
