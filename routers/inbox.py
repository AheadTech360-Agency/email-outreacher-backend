"""The sending dashboard's Master Inbox (specs/003-master-inbox, contracts/api.md). Everyone who opens the sending
dashboard reads it; Sales, Management and admins answer, tag, forward, archive and unsubscribe (require_seller);
Management and admins remove a lead from the blacklist (require_manager). Prospectors never get here (limit_prospectors)."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_session
from dependencies import get_current_user, require_manager, require_seller, require_workspace_id
from schemas import ApiModel
from services import inbox
from services.auth import CurrentUser

router = APIRouter(prefix="/inbox", tags=["master inbox"])

TAG_PATTERN = "^(interested|not_interested|neutral|unsubscribe|out_of_office)$"


class LeadRef(ApiModel):
    id: UUID
    name: str
    email: str
    company: str


class CampaignRef(ApiModel):
    id: UUID
    name: str


class MailboxRef(ApiModel):
    id: UUID
    email: str


class ConversationRow(ApiModel):
    id: UUID
    lead: LeadRef
    campaign: CampaignRef
    mailbox: MailboxRef | None
    tag: str | None
    tag_source: str | None
    message_count: int
    last_message_at: datetime
    subject: str
    snippet: str
    latest_kind: str
    latest_type: str | None
    unread: bool
    archived: bool
    handled: bool


class Counts(ApiModel):
    smart: int
    unread: int


class ConversationList(ApiModel):
    items: list[ConversationRow]
    total: int
    counts: Counts


def _warmup(row: dict) -> dict:
    return {"id": str(row["id"]), "from": row["from"], "to": row["to"], "subject": row["subject"],
            "sentAt": row["sent_at"].isoformat(), "landedIn": row["landed_in"]}  # fmt: skip


@router.get("/conversations", response_model=ConversationList)
async def conversations(
    view: str = Query(default="smart", pattern="^(smart|nonwarmup|all)$"),
    unread: bool = False,
    archived: bool = False,
    campaign_id: UUID | None = Query(default=None, alias="campaignId"),
    mailbox_id: UUID | None = Query(default=None, alias="mailboxId"),
    tag: str | None = Query(default=None, pattern=TAG_PATTERN),
    q: str = Query(default="", max_length=200),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    workspace_id: UUID = Depends(require_workspace_id),
    session: AsyncSession = Depends(get_session),
) -> dict:
    f = inbox.Filters(view=view, unread=unread, archived=archived, campaign_id=campaign_id, mailbox_id=mailbox_id, tag=tag, q=q)
    return await inbox.list_conversations(session, workspace_id, f, limit=limit, offset=offset)


@router.get("/warmup")
async def warmup(workspace_id: UUID = Depends(require_workspace_id), session: AsyncSession = Depends(get_session)) -> list[dict]:
    """The All view's warm-up section: Coldbrew's own warmer's newest 50 messages between the workspace's mailboxes."""
    return [_warmup(r) for r in await inbox.warmup_messages(session, workspace_id)]


# ---------- one conversation ----------


class Message(ApiModel):
    id: UUID
    kind: str
    type: str | None
    step: int | None
    from_: str = Field(alias="from")
    to: str
    at: datetime
    subject: str
    body: str
    quoted: str
    full_text_kept: bool
    truncated: bool
    attachments: bool
    sent_by: dict | None
    note: str
    listed: bool
    variant: str | None = None  # specs/004-sequence-variants
    subsequence: str | None = None


class Header(ApiModel):
    mailbox: str | None
    campaign: str
    lead_status: str
    mailbox_gone: bool


class Lists(ApiModel):
    do_not_contact: bool
    bounced: bool


class Can(ApiModel):
    answer: bool
    answer_reason: str | None
    remove_from_blacklist: bool


class ConversationDetail(ApiModel):
    conversation: ConversationRow
    header: Header
    messages: list[Message]
    lists: Lists
    can: Can
    tag_set_by: str | None


class ReadIn(ApiModel):
    read: bool


class ArchiveIn(ApiModel):
    archived: bool


class TagIn(ApiModel):
    tag: str = Field(pattern=TAG_PATTERN)


class AnswerIn(ApiModel):
    body: str = Field(min_length=1, max_length=20_000)

    @field_validator("body")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Write an answer first.")
        return value


class Source(ApiModel):
    kind: str = Field(pattern="^(received|sent|answer)$")
    id: UUID


class ForwardIn(ApiModel):
    source: Source
    to: str = Field(min_length=3, max_length=320)
    note: str = Field(default="", max_length=2_000)


class AnswerOut(ApiModel):
    message: Message
    conversation: ConversationRow


class ForwardOut(ApiModel):
    message: Message


class UnsubscribeOut(ApiModel):
    conversation: ConversationRow
    stopped: int
    added: bool


async def _run(call):
    """A service call, its refusal as the HTTP status and sentence a person sees (contracts/api.md)."""
    try:
        return await call
    except inbox.InboxError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


def _manager(user: CurrentUser) -> bool:
    return user.role in ("admin", "management")


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail, response_model_by_alias=True)
async def conversation(conversation_id: UUID, workspace_id: UUID = Depends(require_workspace_id),
                       user: CurrentUser = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict:  # fmt: skip
    """Every message oldest first, the header, the lists and what this person may do. Doesn't mark it read: the page
    does, when it opens it (POST …/read)."""
    return await _run(inbox.get_conversation(session, workspace_id, conversation_id, manager=_manager(user)))


@router.post("/conversations/{conversation_id}/read", response_model=ConversationRow)
async def mark_read(conversation_id: UUID, body: ReadIn, workspace_id: UUID = Depends(require_workspace_id),
                    _user: CurrentUser = Depends(require_seller), session: AsyncSession = Depends(get_session)) -> dict:  # fmt: skip
    return await _run(inbox.set_read(session, workspace_id, conversation_id, body.read))


@router.post("/conversations/{conversation_id}/archive", response_model=ConversationRow)
async def archive(conversation_id: UUID, body: ArchiveIn, workspace_id: UUID = Depends(require_workspace_id),
                  _user: CurrentUser = Depends(require_seller), session: AsyncSession = Depends(get_session)) -> dict:  # fmt: skip
    return await _run(inbox.set_archived(session, workspace_id, conversation_id, body.archived))


@router.put("/conversations/{conversation_id}/tag", response_model=ConversationRow)
async def tag(conversation_id: UUID, body: TagIn, workspace_id: UUID = Depends(require_workspace_id),
              user: CurrentUser = Depends(require_seller), session: AsyncSession = Depends(get_session)) -> dict:  # fmt: skip
    return await _run(inbox.set_tag(session, workspace_id, conversation_id, user.id, body.tag))


@router.post("/conversations/{conversation_id}/answer", response_model=AnswerOut, response_model_by_alias=True, status_code=201)
async def answer(conversation_id: UUID, body: AnswerIn, workspace_id: UUID = Depends(require_workspace_id),
                 user: CurrentUser = Depends(require_seller), session: AsyncSession = Depends(get_session)) -> dict:  # fmt: skip
    """From the mailbox the lead was emailed from, in the same thread (contracts/email-answer-forward.md)."""
    return await _run(inbox.answer(session, workspace_id, conversation_id, user.id, body.body))


@router.post("/conversations/{conversation_id}/forward", response_model=ForwardOut, response_model_by_alias=True, status_code=201)
async def forward(conversation_id: UUID, body: ForwardIn, workspace_id: UUID = Depends(require_workspace_id),
                  user: CurrentUser = Depends(require_seller), session: AsyncSession = Depends(get_session)) -> dict:  # fmt: skip
    return await _run(inbox.forward(session, workspace_id, conversation_id, user.id, body.source.kind, body.source.id, body.to, body.note))


@router.post("/conversations/{conversation_id}/unsubscribe", response_model=UnsubscribeOut)
async def unsubscribe(conversation_id: UUID, workspace_id: UUID = Depends(require_workspace_id),
                      user: CurrentUser = Depends(require_seller), session: AsyncSession = Depends(get_session)) -> dict:  # fmt: skip
    return await _run(inbox.unsubscribe(session, workspace_id, conversation_id, user.id))


@router.delete("/conversations/{conversation_id}/blacklist")
async def remove_from_blacklist(conversation_id: UUID, workspace_id: UUID = Depends(require_workspace_id),
                                _user: CurrentUser = Depends(require_manager), session: AsyncSession = Depends(get_session)) -> dict:  # fmt: skip
    """Management and admins only: the lead's own address off the do-not-contact list."""
    return await _run(inbox.remove_from_blacklist(session, workspace_id, conversation_id))
