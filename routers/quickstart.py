"""Quick Start: one ICP from a Google Maps search to drafts waiting for review, run in the background
(services/quickstart.py). Starting, stopping and resuming spend budget, so they're for Management and admins;
anyone in the workspace can watch a run and approve its drafts (on Review's endpoints)."""

from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from crud import IcpProfileRepo, ProductRepo, QuickstartRepo, SettingsRepo
from services.access import Scope
from dependencies import (
    get_scope,
    get_current_user, get_icp_profile_repo, get_lead_intel_repo, get_product_repo, get_quickstart_queue, get_quickstart_repo,
    get_settings_repo, require_runner, require_workspace_id,
)  # fmt: skip
from lead_intel import LeadIntelRepo
from models import QuickstartRun
from routers.emails import NO_OFFER, has_offer
from schemas import (
    QuickstartBriefOut, QuickstartCompanyOut, QuickstartCompanyRowOut, QuickstartDetailOut, QuickstartDraftOut, QuickstartIn, QuickstartLeadOut, QuickstartLimitsOut,
    QuickstartPersonOut, QuickstartRunOut,
    QuickstartStep,
)  # fmt: skip
from schemas import permissions_of
from services.auth import CurrentUser
from services.quickstart import steps_for

router = APIRouter(prefix="/quickstart", tags=["quickstart"])

NO_QUEUE = "The background worker's queue (Redis) can't be reached, so the run didn't start."


def _camel(key: str) -> str:
    head, *rest = key.split("_")
    return head + "".join(w.title() for w in rest)


def _out(run: QuickstartRun, icp_name: str) -> dict:
    # Settings are stored as the engine reads them (search_terms); the page reads them as the API speaks (searchTerms).
    settings = {_camel(k): v for k, v in run.settings.items()}
    return {
        "id": run.id, "icp_id": run.icp_id, "icp_name": icp_name, "status": run.status, "step": run.step, "settings": settings,
        "steps": {s: QuickstartStep(**(run.progress.get(s) or {})) for s in _order(run)},
        "step_order": _order(run),
        "spent_usd": float(run.spent_usd), "spend_limit_usd": float(run.spend_limit_usd), "detail": run.detail,
        "created_at": run.created_at, "finished_at": run.finished_at,
    }  # fmt: skip


def _order(run: QuickstartRun) -> list[str]:
    """The run's steps. A run that started before a step existed doesn't show it."""
    order = steps_for(run.settings)
    if run.status in ("done", "stopped", "failed", "cancelled"):
        order = [s for s in order if s in run.progress or s not in ("website", "profiles")]
    return order


async def _name(lead_intel: LeadIntelRepo, icp_id: UUID) -> str:
    icp = await lead_intel.get_icp(icp_id)
    return icp["name"] if icp else "Deleted ICP"


# What the LinkedIn option can cost at most, per unit (the start form's PRICE, app/quickstart/page.tsx). Brave search is
# free; a Prospector can't choose Google.
LINKEDIN_PRICES = {"search": 0.004, "verify": 0.004, "people_lookup": 0.02, "person": 0.003, "person_email": 0.012,
                   "profile": 0.004, "post": 0.002, "brief": 0.002, "verify_site": 0.001}  # fmt: skip


def worst_case(body: QuickstartIn, posts_allowed: bool = True) -> float:
    """The most a run with these settings can spend, LinkedIn or Google (see linkedin_worst_case)."""
    if body.source == "linkedin":
        return linkedin_worst_case(body, posts_allowed)
    p, n = LINKEDIN_PRICES, body.companies
    if body.source == "web" or not body.linkedin_people:
        # Websites only, no Apify: Claude's fit score and the analysis (the searches are free or Google Maps').
        maps = body.google_requests * 0.035 if body.source == "google_maps" else 0
        return round(maps + n * (p["verify_site"] + p["brief"]), 4)
    people = n * body.people_per_company
    leads = min(body.leads, people)
    return round(body.google_requests * 0.035 + n * (p["verify"] + p["people_lookup"] + p["brief"])
                 + people * (p["person_email"] if body.find_emails else p["person"])
                 + (leads * body.posts_per_lead * p["post"] if posts_allowed else 0), 4)  # fmt: skip


def linkedin_worst_case(body: QuickstartIn, posts_allowed: bool = True) -> float:
    """The most a LinkedIn run with these settings can spend: every company found qualifies, every person is found and
    has posts. The spend limit is checked between steps, so a Prospector's run must fit under their cap from the
    start (one step could otherwise go past it)."""
    p, n = LINKEDIN_PRICES, body.companies
    searched = n + max(3, min(n // 2, 25))  # routers/pipeline.find_on_linkedin asks for a few extra
    people = n * body.people_per_company
    leads = min(body.leads, people)
    return round(searched * p["search"] + n * (p["verify"] + p["people_lookup"] + p["brief"])
                 + people * ((p["person_email"] if body.find_emails else p["person"]) + p["profile"])
                 + (leads * body.posts_per_lead * p["post"] if posts_allowed else 0), 4)  # fmt: skip


async def _run(runs: QuickstartRepo, workspace_id: UUID, run_id: UUID, user: CurrentUser) -> QuickstartRun:
    """The run. A Prospector sees only the runs they started: anyone else's reads as not found."""
    run = await runs.get(workspace_id, run_id)
    if run is None or (user.is_prospector and not _theirs(run, user)):
        raise HTTPException(status_code=404, detail="Quick Start run not found")
    return run


async def _approved_since(runs: QuickstartRepo, run: QuickstartRun) -> bool:
    """Whether a finished run has qualified companies it hasn't looked for people at (approved after it ended)."""
    searched = set(run.progress.get("_searched", []))
    return any(c.status == "qualified" and str(c.id) not in searched for c in await runs.companies(list(run.company_ids), brief=True))


def _theirs(run: QuickstartRun, user: CurrentUser) -> bool:
    return run.created_by == user.id


@router.post("/runs", response_model=QuickstartRunOut, status_code=201)
async def start_run(
    body: QuickstartIn,
    workspace_id: UUID = Depends(require_workspace_id),
    user: CurrentUser = Depends(require_runner),
    runs: QuickstartRepo = Depends(get_quickstart_repo),
    lead_intel: LeadIntelRepo = Depends(get_lead_intel_repo),
    profiles: IcpProfileRepo = Depends(get_icp_profile_repo),
    products: ProductRepo = Depends(get_product_repo),
    settings_repo: SettingsRepo = Depends(get_settings_repo),
    queue: Callable[[UUID], None] = Depends(get_quickstart_queue),
    scope: Scope = Depends(get_scope),
) -> QuickstartRunOut:
    """Start a run. The ICP must say what we sell, or no email could be written at the end. A Prospector starts
    only LinkedIn runs, with free web search, spending at most the workspace's cap."""
    perms = permissions_of(user.permissions) if user.is_prospector else None
    if perms is not None:
        await scope.check("icp", body.icp_id)
        cap = (await settings_repo.general(workspace_id))["prospector_run_limit_usd"]
        if body.source not in perms.search:
            raise HTTPException(status_code=403, detail="Your account can't use this search. Ask an admin to allow it.")
        if body.web_search != "brave":
            raise HTTPException(status_code=403, detail="Your account can't use the paid web search. Leave it on the free one.")
        if body.spend_limit_usd > cap:
            raise HTTPException(status_code=422, detail=f"Your runs can spend at most ${cap:,.2f}. Lower the spend limit.")
        if (worst := worst_case(body, bool(perms.posts))) > cap:
            raise HTTPException(status_code=422, detail=f"These settings could cost up to ${worst:,.2f}, over your ${cap:,.2f} a run. "
                                                        "Find fewer companies or people, or read fewer posts.")
    icp = await lead_intel.get_icp(body.icp_id)
    if not icp:
        raise HTTPException(status_code=404, detail="ICP not found")
    profile = (await profiles.get_many(workspace_id, [body.icp_id])).get(body.icp_id)
    product = await products.get(workspace_id, profile.product_id) if profile and profile.product_id else None
    if not has_offer(profile, product):
        raise HTTPException(status_code=422, detail=NO_OFFER)
    settings = body.model_dump(mode="json", exclude={"icp_id", "spend_limit_usd"})
    settings["search_terms"] = [t.strip() for t in body.search_terms if t.strip()]
    settings["places"] = [p.strip() for p in body.places if p.strip()]
    settings["prospector"] = user.is_prospector
    if perms is not None:
        # What an admin allows them: whose posts are read, and what the analysis reads and writes.
        settings["post_sources"] = list(perms.posts)
        settings["analysis_reads"] = list(perms.analysis_reads)
        settings["analysis_writes"] = list(perms.analysis_writes)
    if body.source == "google_maps":
        if not settings["search_terms"] or not settings["places"]:
            raise HTTPException(status_code=422, detail="Add at least one search term and one place.")
    elif body.source == "web":
        if not settings["search_terms"]:
            raise HTTPException(status_code=422, detail="Add at least one search term.")
    elif body.source == "linkedin":
        if not settings["search_terms"]:
            raise HTTPException(status_code=422, detail="Add at least one search term to look for on LinkedIn.")
        if body.companies > 200:
            raise HTTPException(status_code=422, detail="From LinkedIn, find up to 200 companies a run.")
    elif not await runs.existing_companies(workspace_id, body.icp_id, body.smart_list_id, 1):
        raise HTTPException(status_code=422, detail="No companies for this ICP are waiting: each one already has someone written to.")
    run = await runs.create(workspace_id, user.id, body.icp_id, settings, body.spend_limit_usd)
    try:
        queue(run.id)
    except Exception as exc:  # noqa: BLE001 - Redis down: say so instead of a run that never moves
        run.status, run.detail, run.finished_at = "failed", NO_QUEUE, datetime.now(UTC)
        await runs.save(run)
        raise HTTPException(status_code=503, detail=NO_QUEUE) from exc
    return QuickstartRunOut(**_out(run, icp["name"]))


@router.get("/limits", response_model=QuickstartLimitsOut)
async def my_limits(
    workspace_id: UUID = Depends(require_workspace_id),
    user: CurrentUser = Depends(get_current_user),
    settings_repo: SettingsRepo = Depends(get_settings_repo),
) -> QuickstartLimitsOut:
    """What the start form allows this person: a Prospector's most per run (the workspace's cap); None for others."""
    if not user.is_prospector:
        return QuickstartLimitsOut(spend_limit_usd=None)
    return QuickstartLimitsOut(spend_limit_usd=(await settings_repo.general(workspace_id))["prospector_run_limit_usd"])


@router.get("/runs", response_model=list[QuickstartRunOut])
async def list_runs(
    workspace_id: UUID = Depends(require_workspace_id),
    user: CurrentUser = Depends(get_current_user),
    runs: QuickstartRepo = Depends(get_quickstart_repo),
    lead_intel: LeadIntelRepo = Depends(get_lead_intel_repo),
) -> list[QuickstartRunOut]:
    """The latest runs. A Prospector sees only the LinkedIn runs they started."""
    names: dict[UUID, str] = {}
    out = []
    for run in await runs.recent(workspace_id, started_by=user.id if user.is_prospector else None):
        if run.icp_id not in names:
            names[run.icp_id] = await _name(lead_intel, run.icp_id)
        out.append(QuickstartRunOut(**_out(run, names[run.icp_id])))
    return out


@router.get("/runs/{run_id}", response_model=QuickstartDetailOut)
async def get_run(
    run_id: UUID,
    workspace_id: UUID = Depends(require_workspace_id),
    user: CurrentUser = Depends(get_current_user),
    runs: QuickstartRepo = Depends(get_quickstart_repo),
    lead_intel: LeadIntelRepo = Depends(get_lead_intel_repo),
) -> QuickstartDetailOut:
    """A run with what it made so far: companies and their verdicts, leads and their emails, and the drafts."""
    run = await _run(runs, workspace_id, run_id, user)
    # Polled every few seconds while a run works: only the columns shown here are read.
    companies = await runs.companies(list(run.company_ids), brief=True)
    leads = await runs.leads(list(run.lead_ids), brief=True)
    by_lead = {lead.id: lead for lead in leads}
    posts = await runs.post_counts(list(run.lead_ids))

    def name(lead) -> str:
        return f"{lead.first_name} {lead.last_name}".strip() or lead.email or "Unnamed"

    drafts = [e for e in await runs.first_emails(list(run.lead_ids)) if e.lead_id in by_lead]
    return QuickstartDetailOut(
        **_out(run, await _name(lead_intel, run.icp_id)),
        companies=[
            QuickstartCompanyOut(id=c.id, name=c.name, domain=c.domain, status=c.status, reason=c.status_reason, score=c.score)
            for c in companies
        ],
        leads=[
            QuickstartLeadOut(
                id=lead.id, name=name(lead), title=lead.title, company=lead.company, email=lead.email,
                email_status=lead.email_status, posts=posts.get(lead.id, 0), status=lead.status,
            )
            for lead in leads
        ],
        drafts=[
            QuickstartDraftOut(
                id=e.id, lead_id=e.lead_id, lead_name=name(by_lead[e.lead_id]), company=by_lead[e.lead_id].company,
                email=by_lead[e.lead_id].email, email_status=by_lead[e.lead_id].email_status, subject=e.subject,
                body=e.edited_body or e.body, status=e.status, score=by_lead[e.lead_id].score, flags=list(e.flags),
            )
            for e in drafts
        ],
    )  # fmt: skip


@router.get("/runs/{run_id}/briefs", response_model=list[QuickstartBriefOut])
async def run_briefs(
    run_id: UUID,
    workspace_id: UUID = Depends(require_workspace_id),
    user: CurrentUser = Depends(get_current_user),
    runs: QuickstartRepo = Depends(get_quickstart_repo),
) -> list[QuickstartBriefOut]:
    """The company briefs a LinkedIn run wrote (best score first), with each company's links and latest posts."""
    run = await _run(runs, workspace_id, run_id, user)
    return [QuickstartBriefOut.model_validate(b) for b in await runs.briefs(list(run.company_ids), workspace_id)]


@router.get("/runs/{run_id}/companies", response_model=list[QuickstartCompanyRowOut])
async def run_companies(
    run_id: UUID,
    workspace_id: UUID = Depends(require_workspace_id),
    user: CurrentUser = Depends(get_current_user),
    runs: QuickstartRepo = Depends(get_quickstart_repo),
) -> list[QuickstartCompanyRowOut]:
    """Every company the run took, with its details: the run's companies table and its CSV (best score first)."""
    run = await _run(runs, workspace_id, run_id, user)
    rows = await runs.run_company_rows(workspace_id, list(run.company_ids))
    people = await runs.people_counts([c.id for c in rows])
    return [
        QuickstartCompanyRowOut(
            id=c.id, name=c.name, domain=c.domain, website=c.website_url or (f"https://{c.domain}" if c.domain else None),
            status=c.status, reason=c.status_reason, score=c.score, summary=(c.score_detail or {}).get("summary"), city=c.city,
            state=c.state, phone=c.phone, linkedin_url=c.linkedin_url, instagram_url=c.instagram_url, facebook_url=c.facebook_url,
            twitter_url=c.twitter_url, people=people.get(c.id, 0), verified_at=c.researched_at, found_at=c.created_at,
        )
        for c in rows
    ]  # fmt: skip


@router.get("/runs/{run_id}/people", response_model=list[QuickstartPersonOut])
async def run_people(
    run_id: UUID,
    workspace_id: UUID = Depends(require_workspace_id),
    user: CurrentUser = Depends(get_current_user),
    runs: QuickstartRepo = Depends(get_quickstart_repo),
) -> list[QuickstartPersonOut]:
    """Everyone the run found, at its companies, with each company's details: the run's people table and its CSV."""
    run = await _run(runs, workspace_id, run_id, user)
    companies = {c.id: c for c in await runs.companies(list(run.company_ids))}
    out = []
    for p in await runs.people_at(workspace_id, list(companies)):
        c = companies.get(p.company_id)
        raw = (c.raw or {}) if c else {}
        out.append(QuickstartPersonOut(
            id=p.id, first_name=p.first_name, last_name=p.last_name, title=p.title, seniority=p.seniority, email=p.email,
            email_status=p.email_status, linkedin_url=p.linkedin_url, source=p.source, found_at=p.found_at, lead=p.lead_id is not None,
            company_id=c.id if c else None, company=(c.name if c else p.organization_name) or "", company_status=c.status if c else None,
            company_score=c.score if c else None, company_website=(c.website_url or (f"https://{c.domain}" if c.domain else None)) if c else None,
            company_linkedin=c.linkedin_url if c else None, company_instagram=c.instagram_url if c else None,
            company_facebook=c.facebook_url if c else None, company_phone=c.phone if c else None, city=c.city if c else None,
            state=c.state if c else None, employees=raw.get("employees") if isinstance(raw.get("employees"), int) else None,
            industry=raw.get("industry") if isinstance(raw.get("industry"), str) else None,
        ))  # fmt: skip
    return out


@router.post("/runs/{run_id}/stop", response_model=QuickstartRunOut)
async def stop_run(
    run_id: UUID,
    workspace_id: UUID = Depends(require_workspace_id),
    user: CurrentUser = Depends(require_runner),
    runs: QuickstartRepo = Depends(get_quickstart_repo),
    lead_intel: LeadIntelRepo = Depends(get_lead_intel_repo),
) -> QuickstartRunOut:
    """Stop after the batch it's on. What it made so far stays."""
    run = await _run(runs, workspace_id, run_id, user)
    if run.status in ("queued", "running", "waiting"):
        run.status, run.detail, run.finished_at = "cancelled", "Stopped. What it made so far is below.", datetime.now(UTC)
        await runs.save(run)
    return QuickstartRunOut(**_out(run, await _name(lead_intel, run.icp_id)))


@router.post("/runs/{run_id}/resume", response_model=QuickstartRunOut)
async def resume_run(
    run_id: UUID,
    workspace_id: UUID = Depends(require_workspace_id),
    user: CurrentUser = Depends(require_runner),
    runs: QuickstartRepo = Depends(get_quickstart_repo),
    lead_intel: LeadIntelRepo = Depends(get_lead_intel_repo),
    queue: Callable[[UUID], None] = Depends(get_quickstart_queue),
) -> QuickstartRunOut:
    """Pick a run up again: after the worker restarted mid-step, or after a step failed (it's tried again, and
    nothing before it is redone or paid for twice)."""
    run = await _run(runs, workspace_id, run_id, user)
    if run.status == "done" and await _approved_since(runs, run):
        # It ended before these were approved (nobody qualified then): it goes on from verifying, with them.
        progress = dict(run.progress)
        progress["research"] = {**progress.get("research", {}), "state": "waiting", "note": "Continuing with the approved companies"}
        run.progress, run.step, run.status, run.detail, run.finished_at = progress, "research", "running", None, None
        await runs.save(run)
    elif run.status not in ("queued", "running", "failed", "waiting"):
        raise HTTPException(status_code=409, detail="This run has finished.")
    if run.busy_until and run.busy_until > datetime.now(UTC):
        raise HTTPException(status_code=409, detail="It's still working on a step.")
    if run.status in ("failed", "waiting"):
        progress = dict(run.progress)
        note = "Trying again" if run.status == "failed" else "Continuing"
        progress[run.step] = {**progress.get(run.step, {}), "state": "waiting", "note": note}
        run.progress, run.status, run.detail, run.finished_at = progress, "running", None, None
        await runs.save(run)
    try:
        queue(run.id)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=NO_QUEUE) from exc
    return QuickstartRunOut(**_out(run, await _name(lead_intel, run.icp_id)))
