from datetime import datetime
import uuid

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.enums.marketplace import UserRole


def mask_display_name(name: str) -> str:
    """Mask a user's display name for public bid history (e.g., 'Rahul' -> 'R***h')."""
    cleaned = name.strip()
    if len(cleaned) <= 1:
        return "*"
    if len(cleaned) == 2:
        return f"{cleaned[0]}*"
    return f"{cleaned[0]}{'*' * max(3, len(cleaned) - 2)}{cleaned[-1]}"


def _normalize_email(email: str) -> str:
    return email.strip().lower()


def _strip_non_empty(value: str, field_name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} cannot be empty or whitespace.")
    return cleaned


class UserRegisterRequest(BaseModel):
    """Public buyer sign-up request schema."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=150)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _strip_non_empty(value, "name")

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        return _normalize_email(str(value))


class UserProfileUpdate(BaseModel):
    """Self-service profile update schema for authenticated users."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=150)
    password: str | None = Field(default=None, min_length=8, max_length=128)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _strip_non_empty(value, "name")

    @model_validator(mode="after")
    def validate_non_empty_payload(self) -> "UserProfileUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one field (name or password) must be provided.")
        for field_name in ("name", "password"):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null.")
        return self


class UserAdminUpdate(BaseModel):
    """Administrator update schema for managing user role and active status."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=150)
    role: UserRole | None = None
    is_active: bool | None = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _strip_non_empty(value, "name")

    @model_validator(mode="after")
    def validate_non_empty_payload(self) -> "UserAdminUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one field (name, role, or is_active) must be provided.")
        for field_name in ("name", "role", "is_active"):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null.")
        return self


class UserResponse(BaseModel):
    """Public/authenticated user representation without password_hash."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    email: str
    role: UserRole
    is_active: bool
    created_at: datetime
    updated_at: datetime


class UserListResponse(BaseModel):
    """Paginated response wrapper for admin user listings."""

    items: list[UserResponse]
    total: int
    page: int
    page_size: int
    total_pages: int

