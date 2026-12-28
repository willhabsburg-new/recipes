from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .auth import MAX_PASSWORD, MIN_PASSWORD

NewPassword = Annotated[str, Field(min_length=MIN_PASSWORD, max_length=MAX_PASSWORD)]
AnyPassword = Annotated[str, Field(max_length=MAX_PASSWORD)]


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- auth / users ---

class UserOut(ORM):
    id: int
    name: str
    email: str
    is_admin: bool
    is_active: bool = True
    two_factor_enabled: bool = Field(default=False, validation_alias="totp_enabled")
    needs_two_factor: bool = False
    can_upload: bool = True
    has_password: bool = True
    google: bool = False
    name_flagged: bool = False


class LoginIn(BaseModel):
    email: str = Field(min_length=1, max_length=255)
    password: AnyPassword
    code: str | None = Field(default=None, max_length=12)


class SetupIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=1, max_length=255)
    password: NewPassword


class UserCreate(SetupIn):
    is_admin: bool = False


class UserUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    is_admin: bool | None = None
    password: NewPassword | None = None
    is_active: bool | None = None
    can_upload: bool | None = None
    reset_two_factor: bool = False


class PasswordChange(BaseModel):
    current_password: AnyPassword
    new_password: NewPassword


class TwoFactorStart(BaseModel):
    password: AnyPassword


class TwoFactorStartOut(BaseModel):
    secret: str
    uri: str
    qr: str


class TwoFactorConfirm(BaseModel):
    code: str = Field(max_length=12)


class AuthStatus(BaseModel):
    needs_setup: bool
    user: UserOut | None
    google: bool = False
    contact: str = ""


# --- ingredients ---

class IngredientOut(ORM):
    id: int
    name: str = Field(validation_alias="display_name")
    canonical_name: str
    category: str | None
    is_staple: bool


class AliasOut(ORM):
    id: int
    alias: str


class IngredientDetail(IngredientOut):
    aliases: list[AliasOut]
    recipe_count: int = 0


class SuggestionOut(BaseModel):
    ingredient: IngredientOut
    matched: str
    kind: str
    score: float


class CheckOut(BaseModel):
    normalized: str
    exact: IngredientOut | None
    suggestions: list[SuggestionOut]


class IngredientCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    category: str | None = None
    is_staple: bool = False
    # skip the "did you mean" check; the user has confirmed this really is new
    force: bool = False


class IngredientCreateOut(BaseModel):
    ingredient: IngredientOut
    created: bool


class IngredientUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    category: str | None = None
    is_staple: bool | None = None


class AliasCreate(BaseModel):
    alias: str = Field(min_length=1, max_length=120)


class MergeIn(BaseModel):
    into_id: int


class DismissIn(BaseModel):
    a_id: int
    b_id: int


class DuplicatePair(BaseModel):
    a: IngredientOut
    b: IngredientOut
    score: float


class ParseIn(BaseModel):
    text: str = Field(max_length=20000)


class ParsedLineOut(BaseModel):
    raw: str
    quantity: float | None
    unit: str | None
    name: str
    note: str
    optional: bool
    ingredient: IngredientOut | None
    suggestions: list[SuggestionOut]


# --- recipes ---

class RecipeLineIn(BaseModel):
    ingredient_id: int
    quantity: float | None = Field(default=None, ge=0)
    unit: str | None = None
    note: str = Field(default="", max_length=200)
    optional: bool = False


class RecipeLineOut(ORM):
    id: int
    ingredient: IngredientOut
    quantity: float | None
    unit: str | None
    note: str
    optional: bool


class RecipeIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    instructions: str = Field(default="", max_length=20000)
    servings: int | None = Field(default=None, ge=1)
    prep_minutes: int | None = Field(default=None, ge=0)
    cook_minutes: int | None = Field(default=None, ge=0)
    source_url: str | None = Field(default=None, max_length=500)
    tags: list[str] = Field(default=[], max_length=20)
    lines: list[RecipeLineIn] = Field(default=[], max_length=100)

    @field_validator("source_url")
    @classmethod
    def web_links_only(cls, url: str | None) -> str | None:
        url = (url or "").strip()
        if url and not url.lower().startswith(("http://", "https://")):
            raise ValueError("The source link must start with http:// or https://")
        return url or None

    @field_validator("tags")
    @classmethod
    def clean_tags(cls, tags: list[str]) -> list[str]:
        cleaned = [t.strip().lower()[:50] for t in tags if t.strip()]
        return list(dict.fromkeys(cleaned))


class Social(BaseModel):
    likes: int = 0
    dislikes: int = 0
    comments: int = 0
    # the reader's own thumb: 1 up, -1 down, 0 none
    my_rating: int = 0
    # a few of the other people who gave a thumbs-up, newest first
    liked_by: list[str] = []
    # whether the reader has saved it
    favorite: bool = False


class RecipeSummary(Social):
    id: int
    title: str
    description: str
    servings: int | None
    total_minutes: int | None
    photo_url: str | None
    tags: list[str]
    ingredient_count: int
    updated_at: datetime
    created_by: str | None
    hidden: bool = False


class RecipeOut(RecipeSummary):
    instructions: str
    prep_minutes: int | None
    cook_minutes: int | None
    source_url: str | None
    lines: list[RecipeLineOut]
    can_edit: bool = False
    # why it's hidden, for the author and admins
    hidden_reason: str | None = None


class TagOut(BaseModel):
    id: int
    name: str
    count: int


# --- search ---

class SearchIn(BaseModel):
    have: list[int] = []
    must_use: list[int] = []
    ignore_staples: bool = True
    max_missing: int = Field(default=2, ge=0, le=10)
    tag_ids: list[int] = []


class SearchResult(BaseModel):
    recipe: RecipeSummary
    required: int
    matched: int
    missing: list[IngredientOut]


class UnitsOut(BaseModel):
    units: list[str]
    categories: list[str]


class PhotoUrlIn(BaseModel):
    url: str = Field(min_length=8, max_length=2000)


# --- importing ---

class ImportUrlIn(BaseModel):
    url: str = Field(min_length=4, max_length=2000)


class ImportTextIn(BaseModel):
    text: str = Field(min_length=1, max_length=100_000)


class ImportDraftOut(BaseModel):
    """A recipe read from a page or document, for the editor to review before saving."""
    title: str
    description: str
    servings: int | None
    prep_minutes: int | None
    cook_minutes: int | None
    instructions: str
    tags: list[str]
    source_url: str | None
    image_url: str | None
    lines: list[ParsedLineOut]
    method: str
    engine: str | None = None
    warnings: list[str]


class AiEngineStatus(BaseModel):
    name: str
    available: bool


class ImportStatus(BaseModel):
    ai_available: bool
    ocr_available: bool
    # the engine that would be used right now (the first one answering), if any
    ai_model: str | None
    # every configured engine, in the order they're tried
    engines: list[AiEngineStatus] = []


# --- history (admins only) ---

class HistoryRecipe(BaseModel):
    id: int
    title: str
    owner: str | None
    deleted: bool
    versions: int
    last_changed_by: str
    last_changed_at: datetime


class VersionSummary(BaseModel):
    number: int
    action: str
    actor_id: int | None
    actor_name: str
    at: datetime
    title: str
    # which fields differ from the version before
    changed: list[str]


class VersionLine(BaseModel):
    name: str
    quantity: float | None
    unit: str | None
    note: str
    optional: bool


class VersionOut(VersionSummary):
    description: str
    instructions: str
    servings: int | None
    prep_minutes: int | None
    cook_minutes: int | None
    source_url: str | None
    tags: list[str]
    lines: list[VersionLine]
    photo_url: str | None
    deleted: bool


class RollbackIn(BaseModel):
    user_id: int
    since: datetime
    # list what would happen without doing it
    dry_run: bool = True


class RollbackItem(BaseModel):
    recipe_id: int
    title: str
    # "restore" to an earlier version, or "delete" one that didn't exist before
    action: str
    to_version: int | None
    # other people's later changes to this recipe that would also be undone
    also_undoes: list[str]


# --- moderation ---

class ReportIn(BaseModel):
    reason: str = Field(default="", max_length=500)


class ReportOut(BaseModel):
    by: str
    reason: str
    at: datetime


class QueueRecipe(BaseModel):
    id: int
    title: str
    author: str | None
    hidden: bool
    hidden_reason: str | None
    reports: list[ReportOut]


class QueueIngredient(BaseModel):
    id: int
    name: str
    added_by: str | None


class QueueComment(BaseModel):
    id: int
    recipe_id: int
    recipe_title: str
    by: str
    body: str
    hidden_reason: str | None
    reported_by: list[str]


class Queue(BaseModel):
    recipes: list[QueueRecipe]
    ingredients: list[QueueIngredient]
    comments: list[QueueComment]


# --- reviews ---

class RatingIn(BaseModel):
    value: Literal[-1, 0, 1]


class CommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=1000)

    @field_validator("body")
    @classmethod
    def not_blank(cls, body: str) -> str:
        if not body.strip():
            raise ValueError("Write something first")
        return body.strip()


class CommentOut(BaseModel):
    id: int
    by: str
    body: str
    at: datetime
    mine: bool
    can_delete: bool
    hidden: bool
    # why, for the writer and admins
    hidden_reason: str | None = None


class Reviews(BaseModel):
    my_rating: int
    # names of everyone who gave each thumb, newest first; the reader is left out
    liked_by: list[str]
    disliked_by: list[str]
    comments: list[CommentOut]


# --- export / import ---

class ImportReport(BaseModel):
    added: list[str]
    skipped: list[str]
    new_ingredients: list[str]
    warnings: list[str]
    dry_run: bool
