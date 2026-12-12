"""Platform-level models. Industry-neutral: no module may be imported here."""

from __future__ import annotations

import uuid
from typing import Any, ClassVar

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone


def normalize_email(email: str) -> str:
    """One canonical form for every email we store or look up."""
    return email.strip().lower()


class UserManager(BaseUserManager["User"]):
    use_in_migrations = True

    def create_user(self, email: str, password: str | None = None, **extra: Any) -> User:
        if not email:
            raise ValueError("Users must have an email address")
        user = self.model(email=normalize_email(email), **extra)
        user.set_password(password)  # None -> unusable password
        user.save(using=self._db)
        return user

    def create_superuser(self, email: str, password: str | None = None, **extra: Any) -> User:
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        extra.setdefault("email_verified_at", timezone.now())
        return self.create_user(email, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    """A person who signs in. Not tenant-scoped: a user can belong to several
    businesses through memberships (M2)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(max_length=254, unique=True)
    full_name = models.CharField(max_length=150, blank=True)
    is_active = models.BooleanField(default=True)
    # Access to the Django admin (platform staff), not a business role.
    is_staff = models.BooleanField(default=False)
    date_joined = models.DateTimeField(default=timezone.now)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    deletion_requested_at = models.DateTimeField(null=True, blank=True)

    objects: ClassVar[UserManager] = UserManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS: ClassVar[list[str]] = ["full_name"]

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(Lower("email"), name="core_user_email_ci_unique"),
        ]

    def __str__(self) -> str:
        return self.email

    @property
    def email_verified(self) -> bool:
        return self.email_verified_at is not None


class EmailToken(models.Model):
    """A single-use secret sent by email (verification, password reset, email
    change). Only a SHA-256 hash of the token is stored, so a database leak
    does not reveal usable links."""

    class Purpose(models.TextChoices):
        VERIFY_EMAIL = "verify_email"
        RESET_PASSWORD = "reset_password"  # noqa: S105 - a label, not a password
        CHANGE_EMAIL = "change_email"

    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="email_tokens")
    purpose = models.CharField(max_length=32, choices=Purpose.choices)
    token_hash = models.CharField(max_length=64, unique=True)
    # For CHANGE_EMAIL: the address being verified.
    new_email = models.EmailField(max_length=254, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    # Set when the token is used, or when a newer token of the same purpose
    # replaces it. Either way it can never be used again.
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes: ClassVar = [models.Index(fields=["user", "purpose"])]

    def __str__(self) -> str:
        return f"{self.purpose} for {self.user_id}"


# --- Business workspaces (M2) ----------------------------------------------------
#
# A Business is the tenant. Every tenant-owned row carries `business_id` and
# is protected twice: TenantManager filters by the active business in code,
# and a Postgres row-level security policy filters again in the database (see
# core/rls.py and the 0002 migration). The app's DB role cannot bypass RLS, so
# a query that forgets the filter returns nothing rather than another
# business's data.


class Role(models.TextChoices):
    """Business roles from the PRD (section 3, user roles). Platform
    administrators are `User.is_staff`, not a business role."""

    OWNER = "owner", "Owner"
    MANAGER = "manager", "Manager"
    ANALYST = "analyst", "Analyst"
    VIEWER = "viewer", "Viewer"


_now = timezone.now  # Business has a field named `timezone`


class Business(models.Model):
    """A workspace. Its own row is protected by RLS too: a user sees only
    businesses they belong to or are invited to."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=120)
    # ISO 4217 code, e.g. NGN, GBP, USD. Reports format money with it.
    currency = models.CharField(max_length=3)
    # IANA name, e.g. Africa/Lagos. Dates in uploads are read in this zone.
    timezone = models.CharField(max_length=64)
    created_at = models.DateTimeField(default=_now)
    # Plain id rather than a foreign key: the row must survive the creator
    # leaving or deleting their account.
    created_by_id = models.UUIDField(null=True, blank=True)
    # What kind of business this is (an industry key from the module
    # registry, e.g. "restaurant", "retail"); blank until onboarding. It picks
    # the industry module that reads the business's data.
    industry = models.CharField(max_length=32, blank=True, default="")
    # Answers to the onboarding and module questions, keyed by question key.
    # Read through core.profiles.profile_answers(), which fills in defaults.
    profile = models.JSONField(default=dict, blank=True)
    onboarded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name_plural = "businesses"

    def __str__(self) -> str:
        return self.name


class TenantContextMissing(RuntimeError):
    """A tenant table was queried with no active business. This is a bug:
    the query would have been unscoped."""


class TenantManager(models.Manager[Any]):
    """Default manager of tenant models. Refuses to build a query unless a
    business is active (core.workspaces.tenancy), then filters by it."""

    def get_queryset(self) -> models.QuerySet[Any]:
        from core.workspaces.tenancy import current_business_id

        business_id = current_business_id()
        if business_id is None:
            raise TenantContextMissing(
                f"{self.model.__name__} queried without an active business. "
                "Run the query inside tenancy.business_scope()."
            )
        return super().get_queryset().filter(business_id=business_id)


class TenantModel(models.Model):
    """Base class for every table that belongs to one business. A test
    (core/tests/test_rls.py) fails if a subclass's table has no RLS policy."""

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="+")

    objects = TenantManager()
    # Unscoped manager for the few places that must cross businesses on
    # purpose (the switcher, accepting an invitation). RLS still applies.
    unscoped = models.Manager()  # noqa: DJ012 - a manager, not a field

    class Meta:
        abstract = True
        base_manager_name = "unscoped"


class Membership(TenantModel):
    """A user's role in one business."""

    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=16, choices=Role.choices)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta(TenantModel.Meta):
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["business", "user"], name="core_membership_unique"),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} is {self.role} of {self.business_id}"


class Invitation(TenantModel):
    """An invitation to join a business. Only a hash of the link's token is
    stored. It can be accepted only by someone signed in with the invited
    address, or by a newcomer setting up an account for exactly that address
    from the link, so a forwarded link never adds anyone else."""

    id = models.BigAutoField(primary_key=True)
    email = models.EmailField(max_length=254)
    role = models.CharField(max_length=16, choices=Role.choices)
    token_hash = models.CharField(max_length=64, unique=True)
    invited_by_id = models.UUIDField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta(TenantModel.Meta):
        constraints: ClassVar = [
            # At most one open invitation per address per business.
            models.UniqueConstraint(
                "business",
                Lower("email"),
                condition=models.Q(accepted_at__isnull=True, revoked_at__isnull=True),
                name="core_invitation_one_open_per_email",
            ),
        ]

    def __str__(self) -> str:
        return f"invitation to {self.business_id} ({self.role})"

    @property
    def is_open(self) -> bool:
        return (
            self.accepted_at is None
            and self.revoked_at is None
            and self.expires_at > timezone.now()
        )


class AuditEvent(models.Model):
    """Append-only record of important activity. The database refuses
    UPDATE and DELETE for the app role (no RLS policy allows them).

    `business` is empty for account-level events such as sign-ins."""

    id = models.BigAutoField(primary_key=True)
    business = models.ForeignKey(
        Business, null=True, blank=True, on_delete=models.DO_NOTHING, related_name="+"
    )
    actor_id = models.UUIDField(null=True, blank=True)
    action = models.CharField(max_length=64)
    # What the action was about, e.g. "membership:42" or "invitation:7".
    target = models.CharField(max_length=128, blank=True)
    # Small, non-sensitive details (role names, counts). Never emails,
    # tokens or file contents.
    data = models.JSONField(default=dict, blank=True)
    at = models.DateTimeField(default=timezone.now)

    class Meta:
        indexes: ClassVar = [models.Index(fields=["business", "-at"])]

    def __str__(self) -> str:
        return f"{self.action} at {self.at:%Y-%m-%d %H:%M}"


# --- Data uploads (M3) -----------------------------------------------------------
#
# A DataUpload is one set of files a business sends in for one industry module.
# Files go straight from the browser to private object storage under
# businesses/{business_id}/uploads/..., then a background job inspects each
# one. Nothing in a file is changed: inspection only reads it.


class UploadStage(models.TextChoices):
    """The stages a data upload moves through (docs/ARCHITECTURE.md section 4).
    M3 covers the first two, M4 mapped to confirmed; M5 adds the rest."""

    UPLOADED = "uploaded", "Uploaded"
    INSPECTED = "inspected", "Inspected"
    MAPPED = "mapped", "Mapped"
    VALIDATED = "validated", "Validated"
    CONFIRMED = "confirmed", "Confirmed"
    PROCESSED = "processed", "Processed"
    READY = "ready", "Ready"
    FAILED = "failed", "Failed"


# Files can be added, removed or replaced until the data is confirmed for
# processing. Changing a file after mapping sends the upload back to
# inspection and drops the validation results (corrections, issue #34).
# Confirmed uploads stay open to corrections until processing starts (M5):
# any file change sends them back to inspection and a new data check. Files
# are locked only while processing runs (PROCESSED); a READY or FAILED upload
# takes corrections again, and its reports stay until new ones are ready.
EDITABLE_STAGES = frozenset(
    {
        UploadStage.UPLOADED,
        UploadStage.INSPECTED,
        UploadStage.MAPPED,
        UploadStage.VALIDATED,
        UploadStage.CONFIRMED,
        UploadStage.READY,
        UploadStage.FAILED,
    }
)


class DataUpload(TenantModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    module_key = models.CharField(max_length=32)
    stage = models.CharField(
        max_length=16, choices=UploadStage.choices, default=UploadStage.UPLOADED
    )
    created_by_id = models.UUIDField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)
    # The confirmed column mapping (core/validation/mapping.py):
    # {"sheets": [{"file_id", "sheet", "table", "columns": {column: field}}]}
    mapping = models.JSONField(null=True, blank=True)
    mapped_at = models.DateTimeField(null=True, blank=True)
    mapped_by_id = models.UUIDField(null=True, blank=True)

    class Meta(TenantModel.Meta):
        indexes: ClassVar = [models.Index(fields=["business", "-created_at"])]

    def __str__(self) -> str:
        return f"upload {self.id} ({self.stage})"

    @property
    def editable(self) -> bool:
        return self.stage in EDITABLE_STAGES


class SourceFile(TenantModel):
    """One uploaded file. `size_bytes` is reserved against the storage quota
    from the moment the upload starts."""

    class Kind(models.TextChoices):
        XLSX = "xlsx", "Excel workbook"
        CSV = "csv", "CSV file"

    class Status(models.TextChoices):
        AWAITING_UPLOAD = "awaiting_upload", "Waiting for the file"
        UPLOADED = "uploaded", "Uploaded"
        INSPECTING = "inspecting", "Inspecting"
        INSPECTED = "inspected", "Inspected"
        REJECTED = "rejected", "Rejected"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    upload = models.ForeignKey(DataUpload, on_delete=models.CASCADE, related_name="files")
    # As the user named it; shown back as text only, never used as a path.
    original_name = models.CharField(max_length=255)
    kind = models.CharField(max_length=8, choices=Kind.choices)
    size_bytes = models.BigIntegerField()
    storage_key = models.CharField(max_length=512, unique=True)
    sha256 = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.AWAITING_UPLOAD)
    # Plain-language reason when rejected or failed.
    error = models.TextField(blank=True)
    # Sheets, columns, row counts, a preview and the guessed table per sheet.
    inspection = models.JSONField(null=True, blank=True)
    # A file waiting to take another one's place once its upload completes.
    replaces = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    uploaded_by_id = models.UUIDField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    uploaded_at = models.DateTimeField(null=True, blank=True)
    inspected_at = models.DateTimeField(null=True, blank=True)

    class Meta(TenantModel.Meta):
        indexes: ClassVar = [models.Index(fields=["business", "status", "created_at"])]

    def __str__(self) -> str:
        return f"file {self.id} ({self.status})"


class Job(TenantModel):
    """A unit of background work the UI can follow: queued, running with
    progress, then succeeded or failed with a reason a person can act on."""

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField(max_length=32)
    # What the job works on, e.g. "source_file:<uuid>".
    target = models.CharField(max_length=128)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.QUEUED)
    progress = models.PositiveSmallIntegerField(default=0)
    # Short description of the current step, e.g. "Reading sheet Orders".
    step = models.CharField(max_length=200, blank=True)
    error = models.TextField(blank=True)
    # What went wrong in technical terms, for platform staff only. Never
    # returned by the API (issue #44).
    detail = models.TextField(blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta(TenantModel.Meta):
        indexes: ClassVar = [models.Index(fields=["business", "target", "-created_at"])]

    def __str__(self) -> str:
        return f"{self.kind} {self.target} ({self.status})"


# --- Mapping and validation (M4) ----------------------------------------------------


class SavedMapping(TenantModel):
    """A confirmed mapping for one sheet layout (its set of column names),
    reused for the next upload with the same columns (issue #30)."""

    id = models.BigAutoField(primary_key=True)
    module_key = models.CharField(max_length=32)
    signature = models.CharField(max_length=64)
    # Empty when the person chose not to use sheets like this one.
    table = models.CharField(max_length=64, blank=True)
    # Normalised column name -> field key (or null for "don't use").
    columns = models.JSONField(default=dict)
    updated_by_id = models.UUIDField(null=True, blank=True)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta(TenantModel.Meta):
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["business", "module_key", "signature"], name="core_savedmapping_unique"
            ),
        ]

    def __str__(self) -> str:
        return f"saved mapping {self.signature[:8]} -> {self.table or '(ignored)'}"


class ValidationRun(TenantModel):
    """One validation of an upload's mapped data. Only the latest run of an
    upload is kept; its issues are derived data and are rebuilt on demand."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    upload = models.ForeignKey(DataUpload, on_delete=models.CASCADE, related_name="+")
    mapping = models.JSONField()
    module_version = models.CharField(max_length=32)
    # Totals, per-table counts, issue groups and notes (engine.Result.summary).
    summary = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)
    # The confirm step (issue #34).
    confirmed_at = models.DateTimeField(null=True, blank=True)
    confirmed_by_id = models.UUIDField(null=True, blank=True)
    # The person chose to leave rows with errors out of processing.
    exclude_error_rows = models.BooleanField(default=False)
    # Other choices made at the confirm step, e.g. {"merge_categories":
    # [{"id", "table", "field", "into", "from": [...]}]}. Processing (M5)
    # applies them; the source files stay as they are.
    decisions = models.JSONField(default=dict, blank=True)
    # Rows needing correction with their values and problems, for the
    # "rows to fix" workbook (engine.Result.fix). Deferred on most reads.
    fix_rows = models.JSONField(null=True, blank=True)

    class Meta(TenantModel.Meta):
        indexes: ClassVar = [models.Index(fields=["business", "upload", "-created_at"])]

    def __str__(self) -> str:
        return f"validation {self.id}"


class ValidationIssue(TenantModel):
    """One problem found in the data: where, how serious, what to do. The
    source file is never changed (issue #32)."""

    class Severity(models.TextChoices):
        ERROR = "error", "Needs correction"
        WARNING = "warning", "Warning"

    id = models.BigAutoField(primary_key=True)
    run = models.ForeignKey(ValidationRun, on_delete=models.CASCADE, related_name="issues")
    table = models.CharField(max_length=64)
    file_id = models.UUIDField(null=True, blank=True)
    sheet = models.CharField(max_length=255)
    # The row as numbered in the spreadsheet; empty for a whole column.
    row = models.PositiveIntegerField(null=True, blank=True)
    column = models.CharField(max_length=255, blank=True)
    field = models.CharField(max_length=64, blank=True)
    severity = models.CharField(max_length=8, choices=Severity.choices)
    code = models.CharField(max_length=32)
    message = models.TextField()
    suggestion = models.TextField(blank=True)
    # The offending cell, shortened, so the person can find it.
    value = models.CharField(max_length=100, blank=True)

    class Meta(TenantModel.Meta):
        indexes: ClassVar = [
            models.Index(fields=["run", "table", "severity", "row"]),
        ]

    def __str__(self) -> str:
        return f"{self.severity} {self.code} at {self.sheet}:{self.row}"


# --- Edits made in the app ---------------------------------------------------------
#
# Owners can fix or adjust rows in the in-app editor instead of editing the
# file and uploading it again. The uploaded file itself is never changed: an
# edit is a layer on top of one row of one sheet, applied by the validation
# engine whenever the sheet is read (data check, processing, the download of
# the corrected data). Saving edits runs the data check again, so reports
# follow. Every save is in the audit log with the values typed.


class RowEdit(TenantModel):
    """One row as the person changed it: new text for some of its mapped
    fields, or the whole row taken out of the data."""

    id = models.BigAutoField(primary_key=True)
    upload = models.ForeignKey(DataUpload, on_delete=models.CASCADE, related_name="+")
    file = models.ForeignKey(SourceFile, on_delete=models.CASCADE, related_name="+")
    sheet = models.CharField(max_length=255)
    # The row number as the person sees it in Excel (CSV: the line number).
    row = models.PositiveIntegerField()
    # Field key -> the text typed ("" for a cell emptied on purpose).
    values = models.JSONField(default=dict, blank=True)
    removed = models.BooleanField(default=False)
    edited_by_id = models.UUIDField(null=True, blank=True)
    edited_at = models.DateTimeField(default=timezone.now)

    class Meta(TenantModel.Meta):
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["upload", "file", "sheet", "row"], name="rowedit_one_per_row"
            )
        ]

    def __str__(self) -> str:
        return f"edit {self.sheet} row {self.row}"


# --- Processing and reports (M5) ----------------------------------------------------
#
# Confirming an upload's data check starts processing: the confirmed mapping
# and decisions are applied to the source files with the validation engine,
# the result is recorded as an immutable DatasetVersion, and the industry
# module turns it into ReportFacts (small daily aggregates) for a ReportRun.
# Reports for any period are computed from the facts, so changing the period
# or a filter never reprocesses the files.


class DatasetVersion(TenantModel):
    """Exactly what one processing used, so every figure can be traced back:
    which files (by checksum), which mapping and decisions, and how many rows
    of each table were kept or left out. Never changed after it is written (a
    database trigger refuses updates)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    upload = models.ForeignKey(DataUpload, on_delete=models.CASCADE, related_name="+")
    validation_run_id = models.UUIDField()
    # sha256 of the file checksums, mapping and decisions.
    fingerprint = models.CharField(max_length=64)
    # [{"id", "name", "sha256", "size"}]
    files = models.JSONField(default=list)
    mapping = models.JSONField()
    decisions = models.JSONField(default=dict)
    exclude_error_rows = models.BooleanField(default=False)
    # Per table: {"received", "kept", "left_out", "duplicates"}.
    row_counts = models.JSONField(default=dict)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta(TenantModel.Meta):
        indexes: ClassVar = [models.Index(fields=["business", "upload", "-created_at"])]

    def __str__(self) -> str:
        return f"dataset {self.id}"


class ReportRun(TenantModel):
    """One processing of a dataset version by an industry module. The run
    records the module version and the business settings it used; its
    facts are the numbers every report reads."""

    class Status(models.TextChoices):
        RUNNING = "running", "Working out your numbers"
        READY = "ready", "Ready"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    upload = models.ForeignKey(DataUpload, on_delete=models.CASCADE, related_name="+")
    dataset = models.ForeignKey(DatasetVersion, on_delete=models.CASCADE, related_name="runs")
    module_key = models.CharField(max_length=32)
    module_version = models.CharField(max_length=32)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.RUNNING)
    # Business settings used: currency, timezone, industry and profile answers.
    parameters = models.JSONField(default=dict)
    # What the numbers are based on (core/processing/coverage.py).
    coverage = models.JSONField(default=dict)
    # Small notes from the module (e.g. how costs were worked out).
    meta = models.JSONField(default=dict)
    # Fact rows written per kind.
    fact_counts = models.JSONField(default=dict)
    data_start = models.DateField(null=True, blank=True)
    data_end = models.DateField(null=True, blank=True)
    created_by_id = models.UUIDField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta(TenantModel.Meta):
        indexes: ClassVar = [models.Index(fields=["business", "status", "-finished_at"])]

    def __str__(self) -> str:
        return f"report run {self.id} ({self.status})"


class ReportFact(TenantModel):
    """One pre-aggregated row from a module, e.g. sales of one outlet on one
    day. `day` is empty for undated facts (a product list, a stock count
    without a date). `data` holds the dimensions and measures."""

    id = models.BigAutoField(primary_key=True)
    run = models.ForeignKey(ReportRun, on_delete=models.CASCADE, related_name="facts")
    kind = models.CharField(max_length=32)
    day = models.DateField(null=True, blank=True)
    data = models.JSONField()

    class Meta(TenantModel.Meta):
        indexes: ClassVar = [models.Index(fields=["run", "kind", "day"])]

    def __str__(self) -> str:
        return f"{self.kind} {self.day}"


class StorageUsage(models.Model):
    """Bytes stored across every business: one row (id=1). Not tenant data,
    so it has no business and no RLS; it lets the app keep the whole bucket
    inside the hosting plan's free allowance without reading other
    businesses' rows."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    bytes_used = models.BigIntegerField(default=0)
    updated_at = models.DateTimeField(default=timezone.now)

    def __str__(self) -> str:
        return f"{self.bytes_used} bytes stored"
