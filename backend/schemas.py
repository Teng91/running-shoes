"""Public compatibility facade for feature-oriented request and response schemas."""

# ruff: noqa: F401

from backend.schema_account import (
    INVITE_CODE_INPUT_MAX_LENGTH,
    AccountDelete,
    AdminPasswordReset,
    AgentChatRequest,
    AgentHistoryTurn,
    EmailBindRequest,
    EmailCodeConfirm,
    InviteCreate,
    PasswordResetConfirm,
    PasswordResetRequest,
    RegistrationOut,
    ReportGenerateRequest,
    TimezoneOut,
    TimezoneUpdate,
    Token,
    UserChangePassword,
    UserCreate,
    UserLogin,
    UserOut,
)
from backend.schema_common import *  # noqa: F403
from backend.schema_goal import (
    CurrentRaceResult,
    RaceDayRun,
    RaceDistanceKm,
    RaceGoalOut,
    RaceGoalUpdate,
    RaceResultCreate,
    RaceResultOut,
    RaceResultPlanSummary,
    RaceResultsOut,
    RaceResultUpdate,
    RaceSeconds,
    RunningGoalOut,
    RunningGoalUpdate,
)
from backend.schema_run import (
    MutationCommand,
    MutationKind,
    RestoreApply,
    RunBase,
    RunCreate,
    RunOut,
    RunUpdate,
    StravaImportOut,
)
from backend.schema_shoe import (
    MonthlyMileageBase,
    MonthlyMileageCreate,
    MonthlyMileageOut,
    MonthlyMileageUpdate,
    NonBlankShoeName,
    ShoeAmount,
    ShoeBase,
    ShoeCategories,
    ShoeCreate,
    ShoeMileage,
    ShoeMonthlyKm,
    ShoeOut,
    ShoePrice,
    ShoePurchaseDate,
    ShoeUpdate,
)
