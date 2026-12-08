import uuid

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)

from app.schemas.user import UserResponse


class LoginRequest(BaseModel):
    """Login request payload supporting email+password or user_id/userId+password."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    email: EmailStr | None = Field(
        default=None,
        description="User email address",
    )
    user_id: uuid.UUID | None = Field(
        default=None,
        validation_alias=AliasChoices("user_id", "userId"),
        description="UUID of the user logging in",
    )
    password: str = Field(min_length=1)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: EmailStr | None) -> str | None:
        if value is None:
            return None
        return str(value).strip().lower()

    @model_validator(mode="after")
    def validate_identifier_present(self) -> "LoginRequest":
        if self.email is None and self.user_id is None:
            raise ValueError("Either email or user_id must be provided.")
        return self


class RefreshTokenRequest(BaseModel):
    """Request payload for exchanging a valid refresh token for new tokens."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    refresh_token: str = Field(
        min_length=1,
        validation_alias=AliasChoices("refresh_token", "refreshToken"),
    )


class TokenResponse(BaseModel):
    """JWT access token response (refresh token is issued via HttpOnly cookie)."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int


class AuthResponse(TokenResponse):
    """Token response paired with the newly registered user profile."""

    user: UserResponse


class ForgotPasswordRequest(BaseModel):
    """Request schema to trigger a password reset magic link email."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        return str(value).strip().lower()


class ResetPasswordBodyRequest(BaseModel):
    """Request schema when resetting password via path token (/reset/{token})."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    new_password: str = Field(
        min_length=8,
        max_length=128,
        validation_alias=AliasChoices("new_password", "newPassword", "password"),
    )


class ResetPasswordRequest(ResetPasswordBodyRequest):
    """Request schema when resetting password with token in request body."""

    token: str = Field(min_length=1)


class MessageResponse(BaseModel):
    """Generic message response."""

    message: str
