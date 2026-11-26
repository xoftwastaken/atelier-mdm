import uuid
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.contrib.auth.models import AbstractUser
from django.utils import timezone


class User(AbstractUser):
    display_name = models.CharField(max_length=100, blank=True)
    bio = models.TextField(max_length=1000, blank=True)
    website = models.URLField(max_length=300, blank=True)
    avatar = models.ImageField(upload_to="avatars/", null=True, blank=True)

    class Meta:
        permissions = [
            ("moderate_platform", "Moderate public platform content"),
            ("manage_platform_users", "Suspend platform users"),
            ("review_organizations", "Review organization applications"),
        ]
        constraints = [
            models.UniqueConstraint(
                Lower("email"), condition=~Q(email=""), name="unique_nonempty_email_ci"
            )
        ]


class UUIDModel(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True


class Application(UUIDModel):
    user = models.ForeignKey(User, on_delete=models.PROTECT)
    name = models.CharField(max_length=140)
    description = models.TextField(max_length=4000)
    status = models.CharField(max_length=16, default="pending")
    reviewed_by = models.ForeignKey(
        User, null=True, on_delete=models.PROTECT, related_name="+"
    )
    decision_note = models.CharField(max_length=1000, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user"],
                condition=Q(status="pending"),
                name="one_pending_application",
            )
        ]


class Organization(UUIDModel):
    name = models.CharField(max_length=140)
    application = models.OneToOneField(Application, null=True, on_delete=models.PROTECT)


class Membership(UUIDModel):
    org = models.ForeignKey(Organization, on_delete=models.PROTECT)
    user = models.ForeignKey(User, on_delete=models.PROTECT)
    is_owner = models.BooleanField(default=False)
    active = models.BooleanField(default=True)
    clearance = models.PositiveSmallIntegerField(default=1)
    external = models.BooleanField(default=False)
    expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["org", "user"], name="one_membership"),
            models.CheckConstraint(
                condition=Q(clearance__lte=2), name="valid_clearance"
            ),
        ]


class Tenant(UUIDModel):
    org = models.ForeignKey(Organization, on_delete=models.PROTECT)

    class Meta:
        abstract = True


class Conversation(Tenant):
    visitor = models.ForeignKey(User, on_delete=models.PROTECT)
    updated_at = models.DateTimeField(default=timezone.now)
    visitor_read_at = models.DateTimeField(null=True)
    house_read_at = models.DateTimeField(null=True)
    closed_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["org", "visitor"], name="one_house_conversation"),
        ]


class DirectMessage(UUIDModel):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    sender = models.ForeignKey(User, on_delete=models.PROTECT)
    from_house = models.BooleanField(default=False)
    text = models.CharField(max_length=2000)
    client_id = models.UUIDField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["conversation", "sender", "client_id"], name="one_direct_message_send"),
        ]
        indexes = [models.Index(fields=["conversation", "-created_at"], name="direct_message_timeline")]


class Collection(Tenant):
    title = models.CharField(max_length=160)
    season = models.CharField(max_length=40, blank=True)
    description = models.TextField(max_length=6000, blank=True)
    manager = models.ForeignKey(User, null=True, blank=True, on_delete=models.PROTECT)
    archived = models.BooleanField(default=False)


class Capsule(Tenant):
    collection = models.ForeignKey(Collection, on_delete=models.PROTECT)
    title = models.CharField(max_length=160)


class Look(Tenant):
    capsule = models.ForeignKey(Capsule, on_delete=models.PROTECT)
    title = models.CharField(max_length=160)


class Taxon(Tenant):
    kind = models.CharField(
        max_length=12,
        choices=[(x, x) for x in ["category", "material", "location", "condition"]],
    )
    name = models.CharField(max_length=100)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT)
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["org", "kind", "name"], name="unique_taxon")
        ]


class FieldDefinition(Tenant):
    key = models.SlugField(max_length=50)
    label = models.CharField(max_length=100)
    type = models.CharField(
        max_length=10,
        choices=[(x, x) for x in ["text", "number", "boolean", "date", "enum"]],
    )
    options = models.JSONField(default=list, blank=True)
    required = models.BooleanField(default=False)
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["org", "key"], name="unique_custom_key")
        ]


class Role(Tenant):
    name = models.CharField(max_length=80)
    permissions = models.JSONField(default=list)
    collection = models.ForeignKey(
        Collection, null=True, blank=True, on_delete=models.PROTECT
    )


class Assignment(Tenant):
    member = models.ForeignKey(Membership, on_delete=models.PROTECT)
    role = models.ForeignKey(Role, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["member", "role"], name="unique_assignment")
        ]


class Invitation(Tenant):
    email = models.EmailField()
    token_hash = models.CharField(max_length=64, unique=True)
    role = models.ForeignKey(Role, null=True, on_delete=models.PROTECT)
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True)
    invited_by = models.ForeignKey(User, on_delete=models.PROTECT)


class Item(Tenant):
    collection = models.ForeignKey(Collection, on_delete=models.PROTECT)
    code = models.CharField(max_length=60)
    title = models.CharField(max_length=160)
    category = models.ForeignKey(Taxon, null=True, blank=True, on_delete=models.PROTECT)
    data = models.JSONField(default=dict)
    approved_data = models.JSONField(default=dict, blank=True)
    state = models.CharField(max_length=12, default="draft")
    version = models.PositiveIntegerField(default=1)
    approved_revision = models.PositiveIntegerField(default=0)
    author = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    clearance = models.PositiveSmallIntegerField(default=1)
    embargo_until = models.DateTimeField(null=True, blank=True)
    merged_into = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("code"), "org", name="unique_master_code_ci"),
            models.CheckConstraint(
                condition=Q(clearance__lte=2), name="valid_item_clearance"
            ),
        ]


class Revision(Tenant):
    item = models.ForeignKey(Item, on_delete=models.PROTECT)
    number = models.PositiveIntegerField()
    data = models.JSONField()
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    decision = models.CharField(max_length=20)
    note = models.TextField(max_length=2000, blank=True)


class LookItem(Tenant):
    look = models.ForeignKey(Look, on_delete=models.PROTECT)
    item = models.ForeignKey(Item, on_delete=models.PROTECT)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["look", "item"], name="unique_look_item")
        ]


class Instance(Tenant):
    item = models.ForeignKey(Item, on_delete=models.PROTECT)
    inventory_no = models.CharField(max_length=60)
    size = models.CharField(max_length=60, blank=True)
    location = models.ForeignKey(
        Taxon, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    condition = models.ForeignKey(
        Taxon, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    status = models.CharField(max_length=16, default="available")
    version = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                Lower("inventory_no"), "org", name="unique_inventory_ci"
            )
        ]


class Reservation(Tenant):
    instance = models.ForeignKey(Instance, on_delete=models.PROTECT)
    user = models.ForeignKey(User, on_delete=models.PROTECT)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    status = models.CharField(max_length=12, default="active")

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(ends_at__gt=models.F("starts_at")),
                name="reservation_positive_interval",
            )
        ]


class ItemRequest(Tenant):
    """Заявка координатора на изделие: согласуется держателем экземпляров."""

    instance = models.ForeignKey(Instance, on_delete=models.PROTECT)
    requester = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="item_requests"
    )
    purpose = models.CharField(max_length=500)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    status = models.CharField(
        max_length=12,
        default="pending",
        choices=[
            (x, x) for x in ["pending", "approved", "rejected", "cancelled"]
        ],
    )
    decided_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=300, blank=True)


class Loan(Tenant):
    instance = models.ForeignKey(Instance, on_delete=models.PROTECT)
    recipient = models.CharField(max_length=160)
    purpose = models.CharField(max_length=500)
    due_at = models.DateTimeField()
    returned_at = models.DateTimeField(null=True)
    actor = models.ForeignKey(User, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["instance"],
                condition=Q(returned_at__isnull=True),
                name="one_open_loan",
            )
        ]


class Operation(Tenant):
    instance = models.ForeignKey(Instance, on_delete=models.PROTECT)
    kind = models.CharField(max_length=20)
    detail = models.JSONField(default=dict)
    actor = models.ForeignKey(User, on_delete=models.PROTECT)


class Idempotency(Tenant):
    user = models.ForeignKey(User, on_delete=models.PROTECT)
    key = models.CharField(max_length=100)
    fingerprint = models.CharField(max_length=64)
    result = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["org", "user", "key"], name="idempotency_unique"
            )
        ]


class ExternalID(Tenant):
    source = models.CharField(max_length=100)
    key = models.CharField(max_length=160)
    item = models.ForeignKey(Item, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["org", "source", "key"], name="external_id_unique"
            )
        ]


class Asset(Tenant):
    item = models.ForeignKey(Item, on_delete=models.PROTECT)
    kind = models.CharField(
        max_length=10,
        choices=[("photo", "photo"), ("glb", "glb"), ("document", "document")],
    )
    title = models.CharField(max_length=160)
    clearance = models.PositiveSmallIntegerField(default=1)
    author = models.ForeignKey(User, on_delete=models.PROTECT)


class AssetVersion(Tenant):
    asset = models.ForeignKey(Asset, on_delete=models.PROTECT, related_name="versions")
    number = models.PositiveIntegerField()
    file = models.FileField(upload_to="private/%Y/%m/%d/")
    checksum = models.CharField(max_length=64)
    size = models.PositiveBigIntegerField()
    mime = models.CharField(max_length=100)
    state = models.CharField(max_length=16, default="quarantined")
    actor = models.ForeignKey(User, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["asset", "number"], name="unique_asset_version"
            )
        ]


class Publication(Tenant):
    moderation_hidden = models.BooleanField(default=False)
    moderation_reason = models.CharField(max_length=1000, blank=True)
    item = models.OneToOneField(Item, on_delete=models.PROTECT)
    snapshot = models.JSONField()
    assets = models.ManyToManyField(AssetVersion)
    active = models.BooleanField(default=False)
    allow_download = models.BooleanField(default=False)
    scheduled_at = models.DateTimeField(null=True, blank=True)
    publisher = models.ForeignKey(User, on_delete=models.PROTECT)


class Like(UUIDModel):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    publication = models.ForeignKey(Publication, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "publication"], name="one_like")
        ]


class Favorite(UUIDModel):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    publication = models.ForeignKey(Publication, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "publication"], name="one_favorite")
        ]


class Comment(UUIDModel):
    moderation_hidden = models.BooleanField(default=False)
    user = models.ForeignKey(User, on_delete=models.PROTECT)
    publication = models.ForeignKey(Publication, on_delete=models.PROTECT)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT)
    text = models.TextField(max_length=3000)
    hidden = models.BooleanField(default=False)
    edited_at = models.DateTimeField(null=True)


class Report(UUIDModel):
    comment = models.ForeignKey(Comment, on_delete=models.PROTECT)
    user = models.ForeignKey(User, on_delete=models.PROTECT)
    reason = models.CharField(max_length=1000)
    resolved = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "comment"], name="one_report")
        ]


class Follow(UUIDModel):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    collection = models.ForeignKey(Collection, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "collection"], name="one_follow")
        ]


class Notification(UUIDModel):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    text = models.CharField(max_length=300)
    publication = models.ForeignKey(Publication, null=True, on_delete=models.PROTECT)
    read = models.BooleanField(default=False)


class Audit(Tenant):
    actor = models.ForeignKey(User, null=True, on_delete=models.PROTECT)
    action = models.CharField(max_length=100)
    object_type = models.CharField(max_length=80)
    object_id = models.CharField(max_length=100)
    detail = models.JSONField(default=dict)
    request_id = models.UUIDField(default=uuid.uuid4)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Audit events are append-only")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Audit events are append-only")


class PublicationReport(UUIDModel):
    publication = models.ForeignKey(Publication, on_delete=models.PROTECT)
    user = models.ForeignKey(User, on_delete=models.PROTECT)
    reason = models.CharField(max_length=1000)
    resolved = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "publication"], name="one_publication_report"
            )
        ]


class PlatformEvent(UUIDModel):
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    action = models.CharField(max_length=80)
    target_id = models.CharField(max_length=100)
    reason = models.CharField(max_length=1000)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Platform events are append-only")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Platform events are append-only")
