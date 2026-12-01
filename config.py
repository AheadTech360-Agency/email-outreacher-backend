from functools import lru_cache
from uuid import UUID

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All configuration comes from environment variables (or a local .env file).

    Provider keys are optional here so the app boots without them; each integration
    checks for its own key when it is called.
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Coldbrew API"
    environment: str = "development"

    # The only callers allowed: comma-separated origins of the frontend (scheme, host and port, like
    # https://app.example.com). A request whose Origin or Referer isn't one of these is refused, and
    # CORS allows only these. Empty means none: every browser-originated request is refused.
    authorized_urls: str = Field(default="")
    # Shared secret the frontend's server sends in X-Coldbrew-Secret with every API call. Without it set,
    # the API refuses everything (except /health), so a missing setting never leaves it open.
    api_secret: str | None = None

    # Shared Lead Intel database (Supabase Postgres).
    database_url: str | None = None
    # The Postgres schema Coldbrew's own eo_ tables live in: "outreach" while it shared Lead Intel's database,
    # "public" (the default schema) in its own. Lead Intel's tables it reads (icps, businesses...) are in public either way.
    db_schema: str = "outreach"
    supabase_url: str | None = None
    supabase_service_role_key: str | None = None
    # Where Supabase publishes the public keys its sign-in tokens are signed with. Defaults to the
    # project's standard address.
    supabase_jwks_url: str | None = None

    # Lead Intel user that new ICPs are recorded as created by (Lead Intel requires one). Until this
    # app has sign-in, every ICP added here is attributed to this account.
    lead_intel_icp_created_by: UUID | None = None

    # Claude, for scoring companies against an ICP (and later, writing emails).
    anthropic_api_key: str | None = None
    claude_scoring_model: str = "claude-haiku-5-5"
    # A researched company qualifies when it passes the ICP's rule and scores at least this.
    company_score_threshold: int = 60

    # Providers.
    apollo_api_key: str | None = None
    apify_token: str | None = None
    # Google Places API (New), for finding companies on Google Maps.
    google_places_api_key: str | None = None
    openai_api_key: str | None = None
    # Jina Reader, for websites that need a browser to render. Works without a key at a lower limit.
    jina_api_key: str | None = None
    # Brave Search API, for Quick Start's LinkedIn option: web searches for each company's website, socials and
    # people. Free up to the plan's monthly allowance; without it (and without Google through Apify) they're skipped.
    brave_api_key: str | None = None
    # Brave searches a month, across every workspace, before Brave searches stop (Brave's free credit is about 1,000;
    # past it Brave charges the card). Runs can use Google through Apify instead.
    brave_monthly_searches: int = 1000
    # The model that writes a company's outreach brief (Quick Start's LinkedIn option). Haiku is about 0.1 cents a
    # company; claude-sonnet-5-5 gives deeper hooks for about 2 cents.
    claude_brief_model: str = "claude-haiku-5-5"
    # Requests per minute to allow Jina. Defaults sit just under its published limits
    # (20 without a key, 500 with one) so a burst never trips them.
    jina_rpm: int | None = None
    # Sending: CheapSequencer runs the campaigns; CheapInboxes runs the mailboxes and their domains.
    cheapsequencer_api_key: str | None = None
    cheapinboxes_api_key: str | None = None
    cheapsequencer_webhook_secret: str | None = None

    # Where each outside service is reached. The defaults are the providers' public APIs; point one at a
    # proxy or a test server by setting it.
    cheapsequencer_api_url: str = "https://api.cheapsequencer.com/v1"
    cheapinboxes_api_url: str = "https://api.cheapinboxes.com"
    apollo_api_url: str = "https://api.apollo.io/api/v1"
    apify_api_url: str = "https://api.apify.com/v2"
    google_places_url: str = "https://places.googleapis.com/v1/places:searchText"
    jina_reader_url: str = "https://r.jina.ai/"
    # Anthropic's API; empty means the SDK's own default.
    anthropic_base_url: str | None = None
    # The page named in the website reader's User-Agent, for site owners who want to know who's reading.
    bot_info_url: str = "https://aheadtech360.com"
    # E2E test harness only (specs/001-sending-e2e-harness): comma-separated host names a mailbox connection test may
    # reach although they resolve to a private address (services/mail_check.public_host). Honoured only when
    # ENVIRONMENT=e2e, and the app refuses to start with it set in production.
    mail_host_allowlist: str = ""
    # The key one-click unsubscribe links are signed with (services/own_rules.py). Empty: derived from API_SECRET, so
    # nothing needs setting; set it to sign links with a key of its own (changing it makes links already sent invalid).
    unsubscribe_secret: str | None = None

    # An email to the team whenever a lead replies (services/notify.py). Port 465 is SSL; any other uses STARTTLS.
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    email_from_name: str = "Coldbrew"
    # Who gets it: comma-separated addresses.
    notify_emails: str = ""
    # The app's address for links in those emails; empty means the first of AUTHORIZED_URLS.
    app_url: str | None = None

    # Coldbrew's own sending (services/own_sending.py). Off: the scheduler only logs what it would send ("dry run").
    # Turn on to send for real, once a campaign has been checked in dry run.
    own_sending_live: bool = False
    # How often the scheduler sends (one email per mailbox each time) and the inbox reader checks for replies.
    own_sending_tick_seconds: int = Field(default=300, ge=60)
    # The email warmer (services/warmup.py). Off: warm-up emails are only logged ("dry run"), and nothing is opened.
    own_warmup_live: bool = False
    # LinkedIn and Instagram campaigns (services/own_social.py, through Unipile). Off: each step is only logged
    # ("dry run"): no connection request or message goes out.
    own_social_live: bool = False
    # Warm-up mail the inbox reader drops, besides any email with a warm-up header: comma-separated markers your
    # warm-up tool puts in the subject or body (its tag or code). Warm-up mail never counts as a reply.
    own_warmup_markers: str = ""
    # Outbound webhooks (specs/008-security-team): only https to public hosts, unless this is on (the e2e harness's
    # local receiver). Never turn it on in production.
    webhooks_allow_http: bool = False

    @property
    def mail_host_allow(self) -> set[str]:
        """MAIL_HOST_ALLOWLIST's hosts, lowercased; always empty outside the E2E harness."""
        if self.environment.strip().lower() != "e2e":
            return set()
        return {h.strip().lower() for h in self.mail_host_allowlist.split(",") if h.strip()}

    @model_validator(mode="after")
    def _no_mail_host_allowlist_in_production(self) -> "Settings":
        if self.environment.strip().lower() == "production" and self.mail_host_allowlist.strip():
            raise ValueError("MAIL_HOST_ALLOWLIST is for the E2E test harness only and must not be set in production.")
        return self

    @property
    def warmup_marker_list(self) -> list[str]:
        return [m.strip() for m in self.own_warmup_markers.split(",") if m.strip()]

    # Unipile (LinkedIn and Instagram accounts, connected from the sending dashboard; services/unipile.py). The DSN is
    # the account's API address, like https://api8.unipile.com:13851. Unset: the dashboard says so and connects nothing.
    unipile_dsn: str | None = None
    unipile_api_key: str | None = None
    # This backend's public address (like https://coldbrew-api.up.railway.app), so Unipile can say which account was
    # connected. Without it, "Sync from Unipile" in the dashboard picks new accounts up instead.
    public_api_url: str | None = None

    # Prices the cost estimator uses where Coldbrew has no source of its own, as JSON by line id, e.g.
    # {"apollo-reveal": 0.02, "linkedin-posts": 0.002, "railway": 20}. The estimator shows prices read-only.
    cost_prices: str = ""

    # Background work: Celery workers and Celery beat, with Redis as the broker.
    redis_url: str = "redis://localhost:6379/0"
    # The broker Celery uses; empty means REDIS_URL.
    celery_broker_url: str | None = None
    # How often beat starts the follow-up check, in seconds.
    followup_check_seconds: int = Field(default=1800, ge=60)
    # The longest a background job (research, writing emails, fetching posts...) may run before it's stopped.
    job_time_limit_seconds: int = Field(default=3600, ge=60)
    # How long a read is answered from memory (response_cache.py). Any change made through Coldbrew clears it
    # at once; this bounds how stale changes made elsewhere (Lead Intel, the follow-up check) can look. 0: off.
    response_cache_seconds: int = Field(default=60, ge=0, le=3600)

    @property
    def auth_issuer(self) -> str:
        return f"{(self.supabase_url or '').rstrip('/')}/auth/v1"

    @property
    def jwks_url(self) -> str:
        return self.supabase_jwks_url or f"{self.auth_issuer}/.well-known/jwks.json"

    @property
    def cost_price_overrides(self) -> dict[str, float]:
        """COST_PRICES as {line id: price}; anything that isn't a non-negative number is ignored."""
        import json

        try:
            raw = json.loads(self.cost_prices or "{}")
        except ValueError:
            return {}
        if not isinstance(raw, dict):
            return {}
        return {str(k): float(v) for k, v in raw.items() if isinstance(v, int | float) and not isinstance(v, bool) and v >= 0}

    @property
    def broker_url(self) -> str:
        return self.celery_broker_url or self.redis_url

    @property
    def authorized_url_list(self) -> list[str]:
        return [o for o in (origin_of(u) for u in self.authorized_urls.split(",")) if o]


def origin_of(url: str | None) -> str | None:
    """scheme://host[:port] of a URL, lowercased, or None when it isn't one ("null", blank, a bare path)."""
    from urllib.parse import urlsplit

    parts = urlsplit((url or "").strip())
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    return f"{parts.scheme}://{parts.netloc}".lower()


@lru_cache
def get_settings() -> Settings:
    return Settings()
