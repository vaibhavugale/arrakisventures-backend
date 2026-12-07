from datetime import datetime
import re
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def slugify_category_name(name: str) -> str:
    """Generate a URL-safe lowercase slug from a category name."""
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    if not slug:
        raise ValueError("Unable to derive a valid slug from category name.")
    return slug[:120]


def _validate_slug(value: str) -> str:
    cleaned = value.strip().lower()
    if not _SLUG_RE.match(cleaned):
        raise ValueError(
            "slug must contain only lowercase letters, numbers, and single hyphens."
        )
    return cleaned


class CategoryCreate(BaseModel):
    """Request schema for creating a product category."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    slug: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("name cannot be empty or whitespace.")
        return cleaned

    @field_validator("slug")
    @classmethod
    def validate_slug(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_slug(value)

    @model_validator(mode="after")
    def populate_default_slug(self) -> "CategoryCreate":
        if self.slug is None:
            self.slug = slugify_category_name(self.name)
        return self


class CategoryUpdate(BaseModel):
    """Request schema for updating an existing category."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=100)
    slug: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("name cannot be empty or whitespace.")
        return cleaned

    @field_validator("slug")
    @classmethod
    def validate_slug(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_slug(value)

    @model_validator(mode="after")
    def validate_non_empty(self) -> "CategoryUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided.")
        for field_name in ("name", "slug"):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null.")
        return self


class CategoryResponse(BaseModel):
    """Response schema representing a catalogue category."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    description: str | None
    created_at: datetime


class CategoryListResponse(BaseModel):
    """Paginated response wrapper for categories."""

    items: list[CategoryResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class CategoryDeleteResponse(BaseModel):
    """Response schema returned after deleting a category."""

    message: str
    id: uuid.UUID

