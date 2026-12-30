"""Account API schemas."""

# ruff: noqa: F405

from backend.schema_common import *  # noqa: F403

# ── Auth Schemas ──────────────────────────────────────────────

# A custom invite code is 4-20 letters/digits (SPEC-076), but people may type or
# paste it with hyphens/spaces, which ``invites.normalize_code`` strips. Every
# invite-code input shares this bound so a code an admin can create can also be
# redeemed at sign-up.
INVITE_CODE_INPUT_MAX_LENGTH = 24

class UserCreate(BaseModel):
    username: Username
    password: Password
    # Required while registration is invite-only (SPEC-075).
    invite_code: str = Field("", max_length=INVITE_CODE_INPUT_MAX_LENGTH)


class UserLogin(BaseModel):
    username: Username
    password: Password


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
    is_admin: bool = False
    email: str | None = None
    # SPEC-147: the IANA zone of the account's calendar.
    timezone: str = DEFAULT_TIMEZONE


def _validate_timezone(value: str) -> str:
    if not is_timezone_name(value):
        raise ValueError("timezone must be an IANA time zone name such as Asia/Taipei")
    return value


class TimezoneUpdate(BaseModel):
    """SPEC-147: the zone that decides the account's "today", months and run-date limit."""
    model_config = ConfigDict(extra="forbid")
    timezone: Annotated[str, Field(min_length=1, max_length=MAX_TIMEZONE_LENGTH), AfterValidator(_validate_timezone)]


class TimezoneOut(BaseModel):
    timezone: str
    # The account's calendar day in that zone, so a client can tell it the change took.
    today: str


class RegistrationOut(BaseModel):
    mode: Literal["invite", "open", "closed"]
    # SPEC-079: whether「忘記密碼」and email binding are available.
    mail_enabled: bool = False


class EmailBindRequest(BaseModel):
    email: str = Field(..., max_length=254)


class EmailCodeConfirm(BaseModel):
    code: str = Field(..., min_length=1, max_length=12)


class PasswordResetRequest(BaseModel):
    identifier: str = Field(..., min_length=1, max_length=254)


class PasswordResetConfirm(BaseModel):
    identifier: str = Field(..., min_length=1, max_length=254)
    code: str = Field(..., min_length=1, max_length=12)
    new_password: Password


class AccountDelete(BaseModel):
    password: Password


class InviteCreate(BaseModel):
    note: str = Field("", max_length=60)
    # Optional memorable code (SPEC-076); empty means a random 8-character code.
    code: str = Field("", max_length=INVITE_CODE_INPUT_MAX_LENGTH)
    max_uses: int = Field(1, ge=1, le=20)
    days: int = Field(14, ge=1, le=90)


class AdminPasswordReset(BaseModel):
    username: Username


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


# ── Agent Schemas ────────────────────────────────────────────

class AgentHistoryTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=12_000)


class AgentChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_message: str = Field(min_length=1, max_length=12_000)
    history: list[AgentHistoryTurn] = Field(default_factory=list, max_length=20)
    provider: Literal["openrouter"] = "openrouter"
    model: str | None = Field(default=None, min_length=1, max_length=200)

    @field_validator("user_message")
    @classmethod
    def reject_blank_message(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("user_message cannot be blank")
        return value

    @model_validator(mode="after")
    def limit_total_context(self):
        total_chars = len(self.user_message) + sum(
            len(turn.content) for turn in self.history
        )
        if total_chars > MAX_AGENT_CONTEXT_CHARS:
            raise ValueError(
                f"agent conversation context must be at most "
                f"{MAX_AGENT_CONTEXT_CHARS} characters"
            )
        return self


class ReportGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    year: ReasonableYear
    month: CalendarMonth
    model: str | None = Field(default=None, min_length=1, max_length=200)


class UserChangePassword(BaseModel):
    username: Username
    old_password: Password
    new_password: Password



__all__ = ['AccountDelete', 'AdminPasswordReset', 'AgentChatRequest', 'AgentHistoryTurn', 'EmailBindRequest', 'EmailCodeConfirm', 'InviteCreate', 'PasswordResetConfirm', 'PasswordResetRequest', 'RegistrationOut', 'ReportGenerateRequest', 'TimezoneOut', 'TimezoneUpdate', 'Token', 'UserChangePassword', 'UserCreate', 'UserLogin', 'UserOut']
