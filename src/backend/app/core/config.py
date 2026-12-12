import warnings
from typing import Literal, Self

from pydantic import (
    EmailStr,
    Field,
    HttpUrl,
    PostgresDsn,
    SecretStr,
    computed_field,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

# Where live builds load the hashed frontend files from (deploy/pack-release.sh
# TIROS_ASSET_BASE); allowed by the CSP below.
ASSET_CDN_ORIGIN = "https://tiros-static-1512287954.cos.ap-guangzhou.myqcloud.com"
GOOGLE_GSI_ORIGIN = "https://accounts.google.com/gsi/"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Use top level .env file (one level above ./backend/)
        env_file="../.env",
        env_ignore_empty=True,
        extra="ignore",
    )
    API_V1_STR: str = "/api/v1"
    SECRET_KEY: str
    # 60 minutes * 24 hours * 8 days = 8 days
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 8
    FRONTEND_HOST: str = "http://localhost:5173"
    FASTAPI_ENV: Literal["development"] | None = None

    PROJECT_NAME: str
    SENTRY_DSN: HttpUrl | None = None
    # PostgreSQL remains the production database. A plain string is accepted so
    # the test suite can use an isolated SQLite database on machines without
    # Docker/PostgreSQL.
    DATABASE_URL: PostgresDsn | str

    LLM_PROVIDER: Literal["fake", "openai"] = "fake"
    LLM_API_KEY: str | None = None
    LLM_BASE_URL: str | None = None
    LLM_MODEL: str = "gpt-5-mini"
    LLM_FAST_MODEL: str | None = None
    LLM_REASONING_MODEL: str | None = None
    LLM_ENABLE_THINKING: bool | None = None
    LLM_TIMEOUT_SECONDS: float = 20.0
    LLM_MAX_RETRIES: int = 0
    AGENT_MAX_MODEL_CALLS: int = 8
    AGENT_MAX_TOOL_CALLS: int = 12
    AGENT_MAX_TOTAL_TOKENS: int = 32_000
    AGENT_MAX_ESTIMATED_COST: float = 1.0
    AGENT_RUN_TIMEOUT_SECONDS: int = 60
    AGENT_CONTEXT_MAX_TOKENS: int = 8_000
    AGENT_ESTIMATED_COST_PER_1K_TOKENS: float = 0.001
    # P5 controlled Agent-to-Agent delegation is implemented, but must remain
    # disabled until the pilot privacy review and real-user validation pass.
    AGENT_DELEGATION_ENABLED: bool = False
    MODEL_SERVICE_URL: str | None = None
    MODEL_SERVICE_TIMEOUT_SECONDS: float = 10.0
    SEARCH_PROVIDER: Literal["local", "siliconflow"] = "local"
    SEARCH_API_BASE_URL: str = "https://api.siliconflow.cn/v1"
    SILICONFLOW_API_KEY: SecretStr | None = None
    SEARCH_CLOUD_REQUIRED: bool = True
    SEARCH_MAX_BATCH_SIZE: int = 32
    SEARCH_MAX_TEXT_CHARS: int = 16_000
    AGENT_APPROVAL_TTL_MINUTES: int = 30
    REDIS_URL: str = "redis://localhost:6379/0"
    PA_SHARE_DAILY_MAX_COST_USD: float = Field(default=1.0, gt=0)
    PA_SHARE_RESERVED_COST_USD: float = Field(default=0.01, gt=0)
    TASK_QUEUE_MODE: Literal["inline", "arq"] = "inline"
    WORKER_MAX_JOBS: int = 20
    RANKING_MODEL_DIR: str = "/data/ranking-models"
    MEDIA_ROOT: str = "/tmp/tiros-media"
    MEDIA_CLAMD_HOST: str | None = None
    MEDIA_CLAMD_PORT: int = 3310
    MEDIA_CLAMD_SOCKET: str | None = None
    RANKING_EXPERIMENT_KEY: str = "ranking-ltr-v1"
    MLFLOW_TRACKING_URI: str = "sqlite:////data/mlflow.db"
    MLFLOW_REGISTRY_URI: str | None = None
    MLFLOW_EXPERIMENT_NAME: str = "supply-demand-ranking"
    MLFLOW_MODEL_NAME: str = "supply-demand-lambdarank"

    # Tiros MVP (2026-12): community invite codes. A community has exactly one
    # current 6-character code; QR codes encode FRONTEND_HOST/join/<code>.
    # Paid communities auto-scale max_uses up to their plan's max_members.
    INVITE_CODE_MAX_USES: int = 200
    INVITE_CODE_TTL_DAYS: int = 14
    # 免费群上限（12-12 起新建的群）；社团版、赛事版更大，见 app/billing/plans.py。
    COMMUNITY_DEFAULT_MAX_MEMBERS: int = 200
    INVITE_ATTEMPT_WINDOW_MINUTES: int = 60
    INVITE_ATTEMPT_MAX_FAILURES_PER_USER: int = 10
    INVITE_ATTEMPT_MAX_FAILURES_PER_DEVICE: int = 10
    # Campus networks often share one public IP, so the IP ceiling is higher.
    INVITE_ATTEMPT_MAX_FAILURES_PER_IP: int = 60
    # Only enable when the app is behind a proxy that overwrites the header.
    TRUST_PROXY_HEADERS: bool = False
    # Legacy 43-character invite links bypass the code rules; keep them off.
    # 产品设计（4.3）：入群只用 6 位邀请码和二维码，所有成员可转发，不需审核。
    # V6 的长邀请链接（含入群申请）、仅管理员可邀请、群文件都先关着，
    # 代码保留，产品改主意时打开对应开关即可。加联系人 12-11 起打开（CTO：新用户要能加好友）。
    LEGACY_INVITE_TOKENS_ENABLED: bool = False
    COMMUNITY_JOIN_APPROVAL_ENABLED: bool = False
    COMMUNITY_INVITE_POLICY_ENABLED: bool = False
    CONTACT_REQUESTS_ENABLED: bool = True  # 12-11 CTO：新用户能搜到人、加联系人、私信
    COMMUNITY_FILES_ENABLED: bool = False  # C-5：本期不做群文件

    # "Tiros 眼中的 ta" profile insights.
    PROFILE_INSIGHT_MESSAGE_THRESHOLD: int = 20
    PROFILE_INSIGHT_MIN_INTERVAL_HOURS: int = 24
    PROFILE_INSIGHT_MAX_PER_CATEGORY: int = 3
    PROFILE_INSIGHT_MAX_CHARS: int = 20

    # Web research (智能检索). "disabled" keeps the tool out of the agent.
    WEB_SEARCH_PROVIDER: Literal["disabled", "fake", "bocha"] = "disabled"
    WEB_SEARCH_API_BASE_URL: str = "https://api.bocha.cn/v1"
    BOCHA_API_KEY: SecretStr | None = None
    WEB_SEARCH_TIMEOUT_SECONDS: float = 10.0
    # The Bocha trial is 1,000 calls per 3 months for the whole site, so there
    # is a per-user and a site-wide daily ceiling.
    WEB_SEARCH_DAILY_LIMIT: int = 5
    # Quick look-ups (app/agent/websearch.py): memes, slang, recent events that
    # Tiro doesn't know, in chat (tool web_search) and in group @Tiro replies.
    # Same switch and key as above (WEB_SEARCH_PROVIDER / BOCHA_API_KEY);
    # TAVILY_API_KEY, if set, is the fallback when Bocha fails.
    TAVILY_API_KEY: SecretStr | None = None
    WEBSEARCH_TIMEOUT_SECONDS: float = 5.0
    WEBSEARCH_RESULTS: int = 5
    WEBSEARCH_CACHE_HOURS: int = 24
    WEBSEARCH_DAILY_PER_USER: int = 20
    WEBSEARCH_DAILY_GLOBAL: int = 300
    WEB_SEARCH_GLOBAL_DAILY_LIMIT: int = 15
    WEB_SEARCH_TIMEZONE: str = "Asia/Shanghai"
    WEB_SEARCH_MAX_QUERIES: int = 3
    WEB_SEARCH_RESULTS_PER_QUERY: int = 5
    WEB_FETCH_ENABLED: bool = True
    WEB_FETCH_MAX_PAGES: int = 5
    WEB_FETCH_MAX_BYTES: int = 2_000_000
    WEB_FETCH_MAX_REDIRECTS: int = 3
    WEB_FETCH_TIMEOUT_SECONDS: float = 8.0
    WEB_SOURCE_MAX_CHARS: int = 2_500
    # Research turns read whole pages and write a report, so they get their
    # own, larger budget than ordinary chat turns.
    AGENT_RESEARCH_MAX_TOTAL_TOKENS: int = 64_000
    AGENT_RESEARCH_RUN_TIMEOUT_SECONDS: int = 150
    LLM_RESEARCH_TIMEOUT_SECONDS: float = 90.0

    # ------------------------------------------------------------------
    # Capacity and abuse limits (安全审查 2026-12-11). The api runs as one
    # process with 448 MiB and 0.6 CPU, so every expensive step is bounded.
    # ------------------------------------------------------------------
    # Argon2id: OWASP minimum profile (19 MiB per hash), at most N at once;
    # a request that waits longer than PASSWORD_HASH_WAIT_SECONDS gets 503.
    PASSWORD_HASH_MEMORY_COST_KIB: int = 19_456
    PASSWORD_HASH_TIME_COST: int = 2
    PASSWORD_HASH_PARALLELISM: int = 1
    PASSWORD_HASH_CONCURRENCY: int = 2
    PASSWORD_HASH_WAIT_SECONDS: float = 8.0
    # Image uploads are scaled down before any conversion; formats that
    # cannot be decoded at reduced size (PNG, WebP, GIF) have a pixel cap.
    MEDIA_IMAGE_MAX_SIDE: int = 2048
    MEDIA_IMAGE_MAX_PIXELS: int = 8_000_000
    MEDIA_IMAGE_CONCURRENCY: int = 1
    MEDIA_IMAGE_WAIT_SECONDS: float = 30.0
    # Stickers (app/stickers): saved stickers per user, and video clips turned
    # into animated stickers. A longer video is cut to its first
    # STICKER_VIDEO_MAX_SECONDS (most meme loops run 2-3 s; 1 s cuts them off).
    STICKER_MAX_PER_USER: int = 300
    STICKER_VIDEO_MAX_SECONDS: int = 3
    STICKER_FFMPEG: str = "ffmpeg"
    STICKER_FFPROBE: str = "ffprobe"
    STICKER_FFMPEG_TIMEOUT_SECONDS: float = 20.0
    # Server-sent event streams: a user may hold this many at once, and a
    # room stream ends after this long without events (clients reconnect
    # with Last-Event-ID).
    SSE_MAX_STREAMS_PER_USER: int = 5
    SSE_ROOM_IDLE_SECONDS: int = 300
    # PostgreSQL connection pool (SQLite keeps SQLAlchemy's defaults).
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 10
    DB_POOL_TIMEOUT: int = 10
    # Request bodies (media uploads have their own limits) and the free-form
    # JSON fields clients may send.
    MAX_REQUEST_BODY_BYTES: int = 1024 * 1024
    MAX_CLIENT_JSON_BYTES: int = 16 * 1024
    # Rate limits, "COUNT/SECONDS". Redis counters (in-memory when Redis is
    # unavailable or TASK_QUEUE_MODE=inline). The test suite turns them off.
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_LOGIN_PER_EMAIL: str = "10/600"
    RATE_LIMIT_LOGIN_PER_IP: str = "120/60"
    # Campus Wi-Fi and large community group rollouts share one public IP.
    RATE_LIMIT_SIGNUP_PER_IP: str = "120/600"
    RATE_LIMIT_RECOVERY_PER_EMAIL: str = "3/3600"
    RATE_LIMIT_RECOVERY_PER_IP: str = "30/3600"
    RATE_LIMIT_RESET_PASSWORD_PER_IP: str = "30/3600"
    # Emailed verification codes (sign-up, password reset), counted per
    # address and per IP; a 60-second resend wait applies on top.
    RATE_LIMIT_EMAIL_CODE_PER_EMAIL: str = "5/3600"
    RATE_LIMIT_EMAIL_CODE_PER_IP: str = "150/3600"
    RATE_LIMIT_MESSAGES_PER_USER: str = "30/60"
    RATE_LIMIT_POSTS_PER_USER: str = "10/600"
    RATE_LIMIT_COMMENTS_PER_USER: str = "30/600"
    RATE_LIMIT_FOLLOWS_PER_USER: str = "60/3600"
    RATE_LIMIT_REPORTS_PER_USER: str = "20/3600"
    RATE_LIMIT_AGENT_RUNS_PER_USER: str = "20/600"
    RATE_LIMIT_MATCH_RUNS_PER_USER: str = "10/600"
    # LLM spend, counted from AgentRun rows since local midnight
    # (WEB_SEARCH_TIMEZONE). The global breaker pauses AI for everyone.
    AGENT_DAILY_RUNS_PER_USER: int = 60
    AGENT_DAILY_TOKENS_PER_USER: int = 400_000
    AGENT_DAILY_TOKENS_GLOBAL: int = 6_000_000
    # 免费档的另外两项额度（其余套餐数值在 app/billing/plans.py）。
    FREE_GROUP_TIRO_REPLIES_PER_DAY: int = 20
    FREE_OPEN_NEEDS: int = 3
    # PA share pages and their guest chat are not in this release.
    PA_SHARE_ENABLED: bool = False
    # Data retention: hard-delete what a deactivated account left behind,
    # purge content users deleted, and drop old access-log rows.
    DEACTIVATED_ACCOUNT_PURGE_DAYS: int = 15
    DELETED_CONTENT_PURGE_DAYS: int = 30
    ACCESS_LOG_RETENTION_DAYS: int = 200
    # Content-Security-Policy for HTML responses (the SPA). The app scans QR
    # codes with the camera, hence blob: for media and workers. Live builds
    # load the hashed frontend files from a Tencent COS bucket in Guangzhou
    # (TIROS_ASSET_BASE in deploy/pack-release.sh); that one origin is allowed
    # for scripts, styles, fonts and pictures, and connect-src for the service
    # worker's cache fill. Google sign-in (Google Identity Services) needs its
    # script, its button/One Tap iframe, its stylesheet and its own requests
    # under https://accounts.google.com/gsi/ (Google's CSP guide).
    CONTENT_SECURITY_POLICY: str = (
        "default-src 'self'; script-src 'self' {cdn} {gsi}client; "
        "style-src 'self' 'unsafe-inline' {cdn} {gsi}style; "
        "img-src 'self' blob: data: {cdn}; "
        "font-src 'self' data: {cdn}; connect-src 'self' {cdn} {gsi}; "
        "frame-src {gsi}; media-src 'self' blob:; "
        "worker-src 'self' blob:; object-src 'none'; frame-ancestors 'none'; "
        "base-uri 'self'; form-action 'self'"
    ).replace("{cdn}", ASSET_CDN_ORIGIN).replace("{gsi}", GOOGLE_GSI_ORIGIN)

    @field_validator(
        "RATE_LIMIT_LOGIN_PER_EMAIL",
        "RATE_LIMIT_LOGIN_PER_IP",
        "RATE_LIMIT_SIGNUP_PER_IP",
        "RATE_LIMIT_RECOVERY_PER_EMAIL",
        "RATE_LIMIT_RECOVERY_PER_IP",
        "RATE_LIMIT_RESET_PASSWORD_PER_IP",
        "RATE_LIMIT_EMAIL_CODE_PER_EMAIL",
        "RATE_LIMIT_EMAIL_CODE_PER_IP",
        "RATE_LIMIT_MESSAGES_PER_USER",
        "RATE_LIMIT_POSTS_PER_USER",
        "RATE_LIMIT_COMMENTS_PER_USER",
        "RATE_LIMIT_FOLLOWS_PER_USER",
        "RATE_LIMIT_REPORTS_PER_USER",
        "RATE_LIMIT_AGENT_RUNS_PER_USER",
        "RATE_LIMIT_MATCH_RUNS_PER_USER",
    )
    @classmethod
    def _valid_rate_rule(cls, value: str) -> str:
        count, _, seconds = value.partition("/")
        if not (count.isdigit() and seconds.isdigit() and int(seconds) > 0):
            raise ValueError('Rate limit must look like "COUNT/SECONDS", e.g. "10/600"')
        return value

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def _use_psycopg_driver(cls, value: str | PostgresDsn) -> str:
        database_url = str(value)
        for scheme in ("postgres://", "postgresql://"):
            if database_url.startswith(scheme):
                return database_url.replace(scheme, "postgresql+psycopg://", 1)
        return database_url

    SMTP_TLS: bool = True
    SMTP_SSL: bool = False
    SMTP_PORT: int = 587
    SMTP_HOST: str | None = None
    SMTP_USER: str | None = None
    SMTP_PASSWORD: str | None = None
    EMAILS_FROM_EMAIL: EmailStr | None = None
    EMAILS_FROM_NAME: str | None = None
    # How mail leaves: an SMTP server, or the Gmail API (users.messages.send)
    # with an OAuth refresh token of the sending Google account.
    MAIL_TRANSPORT: Literal["smtp", "gmail_api"] = "smtp"
    GMAIL_CLIENT_ID: str | None = None
    # 「使用 Google 账号登录」: the OAuth 2.0 Web client id (public; also sent
    # to the browser via /utils/public-config). Unset = Google sign-in off.
    GOOGLE_OAUTH_CLIENT_ID: str | None = None
    GMAIL_CLIENT_SECRET: SecretStr | None = None
    GMAIL_REFRESH_TOKEN: SecretStr | None = None
    # Tencent Cloud SES for verification codes (mainland mailboxes); Gmail/SMTP is the fallback.
    TENCENT_SES_SECRET_ID: str | None = None
    TENCENT_SES_SECRET_KEY: SecretStr | None = None
    TENCENT_SES_REGION: str = "ap-hongkong"
    TENCENT_SES_FROM: str | None = None  # e.g. "Tiros <noreply@mail.tryalook.cn>"
    TENCENT_SES_TEMPLATE_ID: int | None = None  # template vars: {{code}} {{action}}

    @model_validator(mode="after")
    def _set_default_emails_from(self) -> Self:
        if not self.EMAILS_FROM_NAME:
            self.EMAILS_FROM_NAME = "Tiros"
        return self

    # Reset links carry the account's token version, so a used or stale link
    # stops working; they also expire after this many hours.
    EMAIL_RESET_TOKEN_EXPIRE_HOURS: int = 1

    @computed_field  # type: ignore[prop-decorator]
    @property
    def emails_enabled(self) -> bool:
        """The chosen transport is configured."""
        if self.MAIL_TRANSPORT == "gmail_api":
            return bool(
                self.GMAIL_CLIENT_ID
                and self.GMAIL_CLIENT_SECRET
                and self.GMAIL_CLIENT_SECRET.get_secret_value()
                and self.GMAIL_REFRESH_TOKEN
                and self.GMAIL_REFRESH_TOKEN.get_secret_value()
            )
        return bool(self.SMTP_HOST and self.EMAILS_FROM_EMAIL)

    # Sign-up asks for an emailed code whenever email can be sent; this is
    # the switch to turn that off (e.g. while the mail provider is down).
    EMAIL_CODE_SIGNUP: bool = True

    @property
    def email_code_required(self) -> bool:
        return self.emails_enabled and self.EMAIL_CODE_SIGNUP

    # --- Mainland compliance (app/compliance) ---------------------------------
    # Shared Tencent Cloud key for SMS / TMS / IMS; unset = TENCENT_SES_SECRET_*.
    TENCENT_SECRET_ID: str | None = None
    TENCENT_SECRET_KEY: SecretStr | None = None
    # Phone binding by SMS code: tencent (needs the three ids below), fake (logs
    # the code; dev and tests), off. Unconfigured tencent = off (UI hidden).
    SMS_PROVIDER: Literal["tencent", "fake", "off"] = "tencent"
    TENCENT_SMS_SDK_APP_ID: str | None = None
    TENCENT_SMS_SIGN_NAME: str | None = None
    TENCENT_SMS_TEMPLATE_ID: str | None = None  # template var {1} = code, {2} = minutes
    TENCENT_SMS_REGION: str = "ap-guangzhou"
    SMS_PER_IP_PER_HOUR: int = 20
    # Later 实名: posting needs a bound phone. Off for now.
    PHONE_REQUIRED_FOR_POSTING: bool = False
    # Content safety: tencent = TMS (text) + IMS (images), fake = keyword stub
    # for local tests, off = no checks.
    CONTENT_MODERATION: Literal["tencent", "fake", "off"] = "off"
    TENCENT_TMS_BIZTYPE: str | None = None
    TENCENT_IMS_BIZTYPE: str | None = None
    TENCENT_MODERATION_REGION: str = "ap-guangzhou"
    MODERATION_TIMEOUT_SECONDS: float = 3.0
    # The privacy/terms version the consent sheet asks for (frontend legalMeta.ts).
    TERMS_VERSION: str = "2026-12-12"

    EMAIL_TEST_USER: EmailStr = "test@example.com"
    FIRST_SUPERUSER: EmailStr
    FIRST_SUPERUSER_PASSWORD: str

    def _check_default_secret(self, var_name: str, value: str | None) -> None:
        if value == "changethis":
            message = (
                f'The value of {var_name} is "changethis", '
                "for security, please change it, at least for deployments."
            )
            if self.FASTAPI_ENV == "development":
                warnings.warn(message, stacklevel=1)
            else:
                raise ValueError(message)

    @model_validator(mode="after")
    def _enforce_non_default_secrets(self) -> Self:
        self._check_default_secret("SECRET_KEY", self.SECRET_KEY)
        if isinstance(self.DATABASE_URL, PostgresDsn):
            for host in self.DATABASE_URL.hosts():
                self._check_default_secret("DATABASE_URL password", host["password"])
        self._check_default_secret(
            "FIRST_SUPERUSER_PASSWORD", self.FIRST_SUPERUSER_PASSWORD
        )

        return self


settings = Settings()  # type: ignore # ty: ignore[unused-ignore-comment]
