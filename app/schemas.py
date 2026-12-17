"""Boundary contracts. Anything that does not match is a clean 4xx before business logic runs."""
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

FIELD_NAME = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
ORIGIN = re.compile(r"^https?://[A-Za-z0-9.\-]+(:\d{1,5})?$")


class FieldSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    label: str = Field(min_length=1, max_length=80)
    type: Literal["text", "email", "textarea"] = "text"
    required: bool = False
    max_length: int = Field(default=200, ge=1, le=2000)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not FIELD_NAME.match(v):
            raise ValueError("must be lowercase letters, digits or _ (max 32), starting with a letter")
        if v in ("website", "hp"):  # reserved for the honeypot
            raise ValueError("is reserved")
        return v


class Display(BaseModel):
    model_config = ConfigDict(extra="forbid")
    theme: Literal["light", "dark"] = "light"
    position: Literal["inline", "bottom-right"] = "inline"


class WidgetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    type: Literal["signup", "contact"]
    title: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    button_text: str = Field(default="Submit", min_length=1, max_length=40)
    fields: list[FieldSpec] = Field(min_length=1, max_length=10)
    allowed_origins: list[str] = Field(default_factory=list, max_length=20)
    display: Display = Field(default_factory=Display)
    webhook_url: str | None = Field(default=None, max_length=500)

    @field_validator("allowed_origins")
    @classmethod
    def _origins(cls, v: list[str]) -> list[str]:
        for o in v:
            if not ORIGIN.match(o):
                raise ValueError(f"'{o}' is not an origin like https://example.com or http://localhost:5500")
        return v

    @field_validator("webhook_url")
    @classmethod
    def _webhook(cls, v: str | None) -> str | None:
        if v is not None and not v.startswith(("http://", "https://")):
            raise ValueError("must be an http(s) URL")
        return v

    @model_validator(mode="after")
    def _unique_fields(self):
        names = [f.name for f in self.fields]
        if len(names) != len(set(names)):
            raise ValueError("field names must be unique")
        if self.type == "signup" and not any(f.type == "email" for f in self.fields):
            raise ValueError("a signup widget needs an email field")
        return self


class WidgetUpdate(BaseModel):
    """PATCH: every field optional, same rules."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    button_text: str | None = Field(default=None, min_length=1, max_length=40)
    fields: list[FieldSpec] | None = Field(default=None, min_length=1, max_length=10)
    allowed_origins: list[str] | None = Field(default=None, max_length=20)
    display: Display | None = None
    webhook_url: str | None = Field(default=None, max_length=500)

    @field_validator("allowed_origins")
    @classmethod
    def _origins(cls, v: list[str] | None) -> list[str] | None:
        return v if v is None else WidgetCreate._origins(v)

    @field_validator("webhook_url")
    @classmethod
    def _webhook(cls, v: str | None) -> str | None:
        return WidgetCreate._webhook(v)


class SubmissionIn(BaseModel):
    """The public payload. Field values are checked against the widget's own field specs in the service layer."""
    model_config = ConfigDict(extra="forbid")
    widget_id: str = Field(min_length=3, max_length=40)
    fields: dict[str, str] = Field(max_length=20)
    website: str = Field(default="", max_length=200)  # honeypot: hidden in the form, humans leave it empty
