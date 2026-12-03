import csv, io, json, secrets, hashlib, uuid
from copy import copy
from datetime import timedelta
from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import ProtectedError
from django.db.models import Q, Count, Max, Case, When, Value, BooleanField, F
from rest_framework.pagination import PageNumberPagination
from django.http import FileResponse, HttpResponse, JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import viewsets, status
from rest_framework.decorators import api_view, permission_classes, action
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.exceptions import NotFound, ValidationError, PermissionDenied
from .models import *
from .serializers import *
from .policy import *
from . import services as svc
from . import audit_trail as trail
from .catalog_import import SOURCE_PREFIX, import_from_source, row_problem
from .errors import Conflict
from .files import prepare


def health(request):
    return JsonResponse({"status": "ok"})


def orgof(view):
    return get_object_or_404(Organization, id=view.kwargs["org_id"])


def uid(value):
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise ValidationError("Некорректный идентификатор.")


def text(data, key, limit=160):
    v = data.get(key, "")
    if not isinstance(v, str) or not v.strip() or len(v) > limit:
        raise ValidationError({key: "Заполните поле корректно."})
    return v.strip()


def csv_download(filename, headers, rows):
    def safe(value):
        value = str(value)
        if value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        return value

    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(headers)
    writer.writerows(map(safe, row) for row in rows)
    response = HttpResponse("\ufeff" + output.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename={filename}'
    response["Cache-Control"] = "private, no-store"
    return response


def live():
    return (
        Publication.objects.filter(
            active=True, moderation_hidden=False, publisher__is_active=True
        )
        .filter(Q(scheduled_at__isnull=True) | Q(scheduled_at__lte=timezone.now()))
        .filter(
            Q(item__embargo_until__isnull=True)
            | Q(item__embargo_until__lte=timezone.now())
        )
        .exclude(item__state="archived")
    )


def public_data(p, user):
    assets = [
        {
            "id": str(v.pk),
            "kind": v.asset.kind,
            "mime": v.mime,
            "size": v.size,
            "url": f"/api/public/files/{v.pk}/",
        }
        for v in p.assets.select_related("asset").filter(state="ready")
    ]
    return {
        "id": str(p.pk),
        **{k: v for k, v in p.snapshot.items() if k != "code"},
        "assets": assets,
        "allow_download": p.allow_download,
        "likes": p.like_count if hasattr(p, "like_count") else Like.objects.filter(publication=p).count(),
        "liked": user.is_authenticated
        and Like.objects.filter(publication=p, user=user).exists(),
        "favorite": user.is_authenticated
        and Favorite.objects.filter(publication=p, user=user).exists(),
        "organization_id": str(p.org_id),
        "collection_id": str(p.item.collection_id),
        "following": user.is_authenticated
        and Follow.objects.filter(collection=p.item.collection, user=user).exists(),
    }


@api_view(["GET"])
@permission_classes([AllowAny])
def session(request):
    token = get_token(request)
    if not request.user.is_authenticated:
        return Response(
            {
                "user": None,
                "csrf": token,
            }
        )
    u = request.user
    memberships = (
        Membership.objects.filter(user=u, active=True)
        .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now()))
        .select_related("org")
    )
    return Response(
        {
            "user": {
                "id": u.pk,
                "name": u.display_name or u.username,
                "email": u.email,
                "staff": u.is_staff,
                "username": u.username,
                "avatar_url": f"/api/avatars/{u.pk}/" if u.avatar else None,
                "platform_permissions": [
                    p
                    for p in [
                        "moderate_platform",
                        "manage_platform_users",
                        "review_organizations",
                    ]
                    if u.has_perm("core." + p)
                ],
            },
            "organizations": [
                {
                    "id": str(x.org_id),
                    "name": x.org.name,
                    "owner": x.is_owner,
                    "permissions": sorted(permissions(x)),
                    "scoped_permissions": sorted(
                        {
                            p
                            for row in Assignment.objects.filter(
                                member=x, org=x.org, role__org=x.org
                            ).values_list("role__permissions", flat=True)
                            for p in row
                        }
                    ),
                    "scoped_access": [
                        {
                            "collection": str(a.role.collection_id),
                            "permissions": a.role.permissions,
                        }
                        for a in Assignment.objects.filter(
                            member=x,
                            org=x.org,
                            role__org=x.org,
                            role__collection__isnull=False,
                        ).select_related("role")
                    ],
                    "clearance": x.clearance,
                    "external": x.external,
                }
                for x in memberships
            ],
            "csrf": token,
            "mfa_required": settings.REQUIRE_MFA,
            "org_only_permissions": sorted(ORG_ONLY),
        }
    )


@api_view(["GET", "POST"])
def applications(request):
    if request.method == "GET":
        qs = (
            Application.objects.all()
            if request.user.has_perm("core.review_organizations")
            and request.query_params.get("own") != "1"
            else Application.objects.filter(user=request.user)
        )
        return Response(
            list(
                qs.order_by("-created_at").values(
                    "id", "name", "description", "status", "decision_note",
                    organization_id=F("organization__id"),
                )[:100]
            )
        )
    a = Application.objects.create(
        user=request.user,
        name=text(request.data, "name", 140),
        description=text(request.data, "description", 4000),
    )
    return Response({"id": str(a.pk), "status": a.status}, status=201)


@api_view(["POST"])
@transaction.atomic
def review_application(request, pk):
    if not request.user.has_perm("core.review_organizations"):
        raise PermissionDenied()
    mfa(request)
    a = get_object_or_404(
        Application.objects.select_for_update(), pk=pk, status="pending"
    )
    decision = request.data.get("decision")
    if decision not in ["approve", "reject"]:
        raise ValidationError("Недопустимое решение.")
    a.status = "approved" if decision == "approve" else "rejected"
    a.reviewed_by = request.user
    a.decision_note = str(request.data.get("note", ""))[:1000]
    a.save()
    if decision == "approve":
        org = Organization.objects.create(name=a.name, application=a)
        Membership.objects.create(org=org, user=a.user, is_owner=True, clearance=2)
        seed_roles(org)
        audit(org, request.user, "organization.approved", org)
    PlatformEvent.objects.create(
        actor=request.user,
        action="application." + decision,
        target_id=str(a.pk),
        reason=a.decision_note or "Решение по заявке",
    )
    return Response({"status": a.status})


def seed_roles(org):
    defaults = {
        "Хранитель": [
            "catalog.read",
            "catalog.edit",
            "catalog.import",
            "catalog.merge",
            "inventory.read",
            "inventory.manage",
            "assets.read",
            "assets.edit",
            "assets.download",
        ],
        "Согласующий": ["catalog.read", "catalog.approve", "assets.read"],
        "Дизайнер": ["catalog.read", "catalog.edit", "assets.read", "assets.edit"],
        "Координатор": [
            "catalog.read",
            "inventory.read",
            "inventory.request",
        ],
        "Публикатор": ["catalog.read", "catalog.publish", "assets.read"],
        "Аудитор": ["catalog.read", "audit.read"],
        "Модератор": ["comments.moderate"],
    }
    for name, perms in defaults.items():
        Role.objects.get_or_create(org=org, name=name, defaults={"permissions": perms})


def dictionary_in_use(obj):
    """JSON references need the same protection as model foreign keys."""
    if not isinstance(obj, FieldDefinition) and not (isinstance(obj, Taxon) and obj.kind == "material"):
        return False
    for current, approved in Item.objects.filter(org=obj.org).values_list("data", "approved_data").iterator():
        approved = approved.get("data", {}) if isinstance(approved, dict) else {}
        for data in (current, approved):
            if not isinstance(data, dict):
                continue
            if isinstance(obj, FieldDefinition):
                custom = data.get("custom", {})
                if isinstance(custom, dict) and obj.key in custom:
                    return True
            else:
                materials = data.get("materials", [])
                if not isinstance(materials, list):
                    continue
                for value in materials:
                    try:
                        if uuid.UUID(str(value)) == obj.pk:
                            return True
                    except (ValueError, TypeError, AttributeError):
                        continue
    return False


class TenantView(viewsets.ModelViewSet):
    permission = "settings.manage"
    mutation_permission = None
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    # Модели, которые нельзя удалять при наличии связанных записей:
    # сообщение объясняет, что сначала нужно сделать.
    DELETE_HINTS = {
        "collection": "Сначала удалите или перенесите записи этой коллекции.",
        "capsule": "Сначала удалите образы этой капсулы.",
        "look": "Сначала очистите состав образа.",
        "taxon": "Значение используется в записях или экземплярах — снимите его там или выберите другое.",
        "role": "Роль назначена участникам — отзовите назначения в разделе «Участники».",
        "item": "У записи есть история или экземпляры — сначала архивируйте её.",
        "instance": "У экземпляра есть операции (выдачи, перемещения) — используйте списание вместо удаления.",
        "fielddefinition": "Поле используется в данных записей.",
    }

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        self.org = orgof(self)
        self.membership = member(request.user, self.org)

    def get_queryset(self):
        model = self.serializer_class.Meta.model
        qs = model.objects.filter(org=self.org).order_by("-created_at")
        collection_field = {
            Collection: "pk", Capsule: "collection_id", Look: "capsule__collection_id",
            Role: "collection_id", LookItem: "item__collection_id",
        }.get(model)
        if collection_field:
            if self.permission not in permissions(self.membership):
                qs = qs.filter(**{collection_field + "__in": allowed_collections(self.request, self.org, self.permission)})
        else:
            require(self.request, self.org, self.permission)
        return qs

    def require_mutation(self, obj):
        collection, item = None, None
        if isinstance(obj, Item):
            collection, item = obj.collection, obj
        elif isinstance(obj, (Instance, LookItem)):
            collection, item = obj.item.collection, obj.item
        elif isinstance(obj, Collection):
            collection = obj
        elif isinstance(obj, (Capsule, Role)):
            collection = obj.collection
        elif isinstance(obj, Look):
            collection = obj.capsule.collection
        permission = self.mutation_permission or self.permission
        require(
            self.request, self.org, permission, collection, item,
            critical=permission in {"roles.manage", "members.manage"},
        )
        if isinstance(obj, LookItem):
            require(self.request, self.org, permission, obj.look.capsule.collection)

    def validate_tenant(self, s):
        for v in s.validated_data.values():
            if hasattr(v, "org_id") and v.org_id != self.org.id:
                raise ValidationError("Объект недоступен.")

    def audit_snapshot(self, obj):
        return {}

    def audit_detail(self, obj, before=None):
        return self.audit_snapshot(obj)

    @transaction.atomic
    def perform_create(self, s):
        Organization.objects.select_for_update().get(pk=self.org.pk)
        self.validate_tenant(s)
        self.require_mutation(s.Meta.model(org=self.org, **s.validated_data))
        obj = s.save(org=self.org)
        audit(self.org, self.request.user, obj._meta.model_name + ".created", obj, self.audit_detail(obj))

    @transaction.atomic
    def perform_update(self, s):
        Organization.objects.select_for_update().get(pk=self.org.pk)
        self.require_mutation(s.instance)
        self.validate_tenant(s)
        candidate = copy(s.instance)
        for field, value in s.validated_data.items():
            setattr(candidate, field, value)
        self.require_mutation(candidate)
        before = self.audit_snapshot(s.instance)
        obj = s.save()
        audit(self.org, self.request.user, obj._meta.model_name + ".updated", obj, self.audit_detail(obj, before))

    def perform_destroy(self, obj):
        self.require_mutation(obj)
        if dictionary_in_use(obj):
            raise Conflict("Значение используется в мастер-данных. Сначала переназначьте ссылки.")
        model_name = obj._meta.model_name
        # Мастер-запись удаляется только до утверждения: история и связи сохраняем.
        if model_name == "item" and obj.state not in {"draft", "archived"}:
            raise Conflict(
                "Утверждённую запись нельзя удалить. Сначала архивируйте её — история сохранится."
            )
        try:
            with transaction.atomic():
                # Django clears obj.pk after deletion; keep the audit identity.
                object_id = obj.pk
                detail = self.audit_detail(obj)
                obj.delete()
                obj.pk = object_id
                audit(self.org, self.request.user, model_name + ".deleted", obj, detail)
        except ProtectedError:
            hint = self.DELETE_HINTS.get(obj._meta.model_name)
            raise Conflict(
                hint or "Существуют связанные записи — удаление невозможно."
            )

    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()
        self.perform_destroy(obj)
        return Response(status=204)


class CollectionView(TenantView):
    serializer_class = CollectionSerializer
    permission = "catalog.edit"

    def get_queryset(self):
        if self.request.method == "GET":
            return allowed_collections(self.request, self.org).order_by("-created_at")
        return super().get_queryset()


class CapsuleView(TenantView):
    serializer_class = CapsuleSerializer
    permission = "catalog.edit"

    def get_queryset(self):
        if self.request.method == "GET":
            return Capsule.objects.filter(org=self.org, collection__in=allowed_collections(self.request, self.org)).order_by("-created_at")
        return super().get_queryset()


class LookView(TenantView):
    serializer_class = LookSerializer
    permission = "catalog.edit"

    def get_queryset(self):
        if self.request.method == "GET":
            return Look.objects.filter(org=self.org, capsule__collection__in=allowed_collections(self.request, self.org)).order_by("-created_at")
        return super().get_queryset()


class FieldView(TenantView):
    def get_queryset(self):
        if self.request.method == "GET":
            return FieldDefinition.objects.filter(org=self.org).order_by("label")
        return super().get_queryset()

    serializer_class = FieldSerializer

    def validate_tenant(self, s):
        super().validate_tenant(s)
        if s.instance and s.validated_data.get("active") is False and dictionary_in_use(s.instance):
            raise ValidationError("Поле используется в мастер-данных. Сначала переназначьте значения.")
        if s.instance and any(
            k in s.validated_data and s.validated_data[k] != getattr(s.instance, k)
            for k in ["key", "type"]
        ):
            raise ValidationError("Ключ и тип неизменяемы: создайте новое поле.")
        opts = s.validated_data.get("options", [])
        if (
            not isinstance(opts, list)
            or len(opts) > 100
            or any(not isinstance(x, str) or len(x) > 100 for x in opts)
        ):
            raise ValidationError("Некорректные варианты поля.")


class TaxonView(TenantView):
    serializer_class = TaxonSerializer

    def get_queryset(self):
        member(self.request.user, self.org)
        if self.request.method == "GET":
            return Taxon.objects.filter(org=self.org).order_by("kind", "name")
        return super().get_queryset()

    def validate_tenant(self, s):
        super().validate_tenant(s)
        parent = s.validated_data.get("parent")
        obj = s.instance
        kind = s.validated_data.get("kind", obj.kind if obj else None)
        seen = set()
        while parent:
            if parent.kind != kind or parent.pk in seen or obj and parent.pk == obj.pk:
                raise ValidationError("Цикл или неверный тип родителя.")
            seen.add(parent.pk)
            parent = parent.parent
        if obj and "kind" in s.validated_data and kind != obj.kind:
            raise ValidationError("Тип справочника неизменяем.")
        if obj and s.validated_data.get("active") is False:
            if (
                Item.objects.filter(category=obj).exists()
                or Instance.objects.filter(Q(location=obj) | Q(condition=obj)).exists()
                or dictionary_in_use(obj)
            ):
                raise ValidationError(
                    "Значение используется. Сначала переназначьте ссылки."
                )


class RoleView(TenantView):
    serializer_class = RoleSerializer
    permission = "roles.manage"

    def audit_snapshot(self, role):
        return trail.role_snapshot(role)

    def audit_detail(self, role, before=None):
        current = self.audit_snapshot(role)
        return {
            "role": current,
            **({"changes": trail.changes(before, current)} if before is not None else {}),
        }

    @action(detail=False, methods=["get"])
    def scopes(self, request, **kwargs):
        return Response(list(allowed_collections(request, self.org, "roles.manage").order_by("title").values("id", "title")))

    def get_queryset(self):
        roles = super().get_queryset().select_related("collection")
        if self.membership.is_owner:
            return roles
        grants = delegation_grants(self.membership)
        manageable = [role.pk for role in roles.filter(collection__isnull=False)
                      if can_delegate_role(self.membership, role, grants)]
        return roles.filter(pk__in=manageable)

    def validate_tenant(self, s):
        super().validate_tenant(s)
        manager = member(self.request.user, self.org)
        if s.instance:
            s.instance.refresh_from_db()
            self.require_mutation(s.instance)
            if "collection" in s.validated_data and s.validated_data["collection"] != s.instance.collection:
                raise ValidationError("Область действия роли закреплена. Для другой коллекции создайте отдельную роль.")
        p = s.validated_data.get(
            "permissions", s.instance.permissions if s.instance else []
        )
        c = s.validated_data.get(
            "collection", s.instance.collection if s.instance else None
        )
        if (
            not isinstance(p, list)
            or len(p) > len(PERMISSIONS)
            or any(not isinstance(x, str) or x not in PERMISSIONS for x in p)
        ):
            raise ValidationError("Неизвестные полномочия.")
        if c and set(p) & ORG_ONLY:
            raise ValidationError("Эти права существуют только на уровне организации.")
        if not set(p) <= permissions(manager, c):
            raise PermissionDenied(
                "Нельзя делегировать права, которыми вы не обладаете."
            )
        if not manager.is_owner and not c:
            raise PermissionDenied("Для управления общими ролями нужен владелец.")

    def require_mutation(self, role):
        super().require_mutation(role)
        manager = member(self.request.user, self.org)
        if not manager.is_owner and (not role.collection_id or not can_delegate_role(manager, role)):
            raise PermissionDenied("Можно менять только роли в пределах собственных полномочий.")

    @transaction.atomic
    def perform_destroy(self, obj):
        Organization.objects.select_for_update().get(pk=self.org.pk)
        obj.refresh_from_db()
        super().perform_destroy(obj)


def member_roles(target):
    return [assignment.role for assignment in Assignment.objects.filter(
        org_id=target.org_id, member=target, role__org_id=target.org_id,
    ).select_related("role__collection")]


def require_member_manager(manager, target):
    if not can_manage_member(manager, target, member_roles(target)):
        raise PermissionDenied("Этот доступ может изменить владелец или управляющий с достаточными полномочиями.")


class AssignmentView(TenantView):
    serializer_class = AssignmentSerializer
    permission = "members.manage"

    def audit_detail(self, assignment, before=None):
        return trail.assignment_detail(assignment)

    @action(detail=False, methods=["get"], url_path="role-options")
    def role_options(self, request, **kwargs):
        manager = require(request, self.org, "members.manage")
        roles = Role.objects.filter(org=self.org).select_related("collection").order_by("name", "pk")
        if request.query_params.get("member"):
            target = get_object_or_404(Membership, org=self.org, pk=uid(request.query_params["member"]))
            require_member_manager(manager, target)
            roles = roles.exclude(assignment__member=target)
        grants = delegation_grants(manager)
        return Response([
            {"id": str(role.pk), "name": role.name, "collection_title": role.collection.title if role.collection else None}
            for role in roles if can_delegate_role(manager, role, grants)
        ])

    def validate_tenant(self, s):
        super().validate_tenant(s)
        if s.instance:
            raise ValidationError(
                "Назначения неизменяемы. Отзовите назначение и создайте новое."
            )
        manager = member(self.request.user, self.org)
        target = Membership.objects.get(pk=s.validated_data["member"].pk, org=self.org)
        role = Role.objects.select_related("collection").get(pk=s.validated_data["role"].pk, org=self.org)
        require_member_manager(manager, target)
        if not can_delegate_role(manager, role):
            raise PermissionDenied("У вас недостаточно полномочий, чтобы назначить эту роль.")

    @transaction.atomic
    def perform_destroy(self, obj):
        Organization.objects.select_for_update().get(pk=self.org.pk)
        obj.refresh_from_db()
        manager = require(self.request, self.org, "members.manage", critical=True)
        require_member_manager(manager, obj.member)
        audit(self.org, self.request.user, "assignment.revoked", obj, self.audit_detail(obj))
        obj.delete()

    @action(detail=True, methods=["post"])
    def revoke(self, request, **kwargs):
        self.perform_destroy(self.get_object())
        return Response(status=204)


class ItemView(TenantView):
    serializer_class = ItemSerializer
    permission = "catalog.read"
    mutation_permission = "catalog.edit"

    def get_queryset(self):
        qs = visible_items(
            self.request,
            self.org,
            Item.objects.filter(org=self.org).select_related("collection"),
        ).order_by("-created_at")
        if self.request.query_params.get("q"):
            qs = qs.filter(
                Q(title__icontains=self.request.query_params["q"])
                | Q(code__icontains=self.request.query_params["q"])
            )
        if self.request.query_params.get("state"):
            qs = qs.filter(state=self.request.query_params["state"])
        if self.request.query_params.get("collection"):
            qs = qs.filter(collection_id=uid(self.request.query_params["collection"]))
        if "clearance" in self.request.query_params:
            clearance = self.request.query_params["clearance"]
            if clearance not in {"0", "1", "2"}:
                raise ValidationError({"clearance": "Допустимые значения: 0, 1, 2."})
            qs = qs.filter(clearance=int(clearance))
        return qs

    def create(self, request, **kwargs):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        allowed = {
            "collection",
            "code",
            "title",
            "category",
            "data",
            "clearance",
            "embargo_until",
        }
        d = {k: v for k, v in s.validated_data.items() if k in allowed}
        self.validate_tenant(s)
        c = d["collection"]
        m = require(request, self.org, "catalog.edit", c)
        if c.archived:
            raise ValidationError("Коллекция в архиве.")
        if d.get("clearance", 1) > m.clearance:
            raise PermissionDenied()
        item = Item(org=self.org, author=request.user, **d)
        svc.quality(item)
        svc.save_new_item(item)
        return Response(self.get_serializer(item).data, status=201)

    def partial_update(self, request, **kwargs):
        item = svc.edit_item(request, self.get_object(), request.data)
        return Response(self.get_serializer(item).data)

    @action(
        detail=True,
        methods=["post"],
        url_path="workflow/(?P<decision>submit|approve|reject|archive|unarchive)",
    )
    def workflow(self, request, decision=None, **kwargs):
        return Response(
            self.get_serializer(
                svc.transition(request, self.get_object(), decision, request.data)
            ).data
        )

    @action(detail=True, methods=["post"])
    def publish(self, request, **kwargs):
        return Response(
            {"id": str(svc.publish(request, self.get_object(), request.data).pk)}
        )

    @action(detail=True, methods=["post"])
    def unpublish(self, request, **kwargs):
        item = self.get_object()
        require(
            request, self.org, "catalog.publish", item.collection, item, critical=True
        )
        Publication.objects.filter(item=item).update(active=False)
        audit(self.org, request.user, "publication.withdrawn", item)
        return Response(status=204)

    @action(detail=True, methods=["get"])
    def history(self, request, **kwargs):
        item = self.get_object()
        membership = member(request.user, self.org)
        revisions = Revision.objects.filter(item=item).order_by("-number", "-id").values(
            "id", "number", "data", "decision", "note", "created_at",
        )[:100]
        now = timezone.now()
        return Response([row for row in revisions if can_read_revision(membership, row["data"], now)])

    @action(detail=True, methods=["get"])
    def usage(self, request, **kwargs):
        item = self.get_object()
        looks = Look.objects.filter(
            org=self.org, lookitem__item=item, lookitem__org=self.org,
            capsule__collection__in=allowed_collections(request, self.org),
        ).order_by("capsule__title", "title", "pk")
        stock_visible = visible_items(
            request, self.org, Item.objects.filter(pk=item.pk), "inventory.read",
        ).exists()
        instances = Instance.objects.filter(org=self.org, item=item).order_by("inventory_no")
        return Response({
            "looks": list(looks.values("id", "title", "capsule_id", "capsule__title", "capsule__collection__title")[:50]),
            "look_count": looks.count(),
            "instances": list(instances.values("inventory_no", "size", "status", "location__name")[:50]) if stock_visible else None,
            "instance_count": instances.count() if stock_visible else None,
        })

    @action(detail=True, methods=["post"])
    def merge(self, request, **kwargs):
        source = self.get_object()
        target = get_object_or_404(
            self.get_queryset(), id=uid(request.data.get("target"))
        )
        return Response(
            self.get_serializer(
                svc.merge(request, source, target, request.data.get("version"), request.data.get("target_version"))
            ).data
        )

    @action(detail=True, methods=["get"], url_path="merge-preview")
    def merge_preview(self, request, **kwargs):
        source = self.get_object()
        target = get_object_or_404(self.get_queryset(), id=uid(request.query_params.get("target")))
        svc.validate_merge_pair(request, source, target)
        membership = member(request.user, self.org)
        allowed = permissions(membership, source.collection)
        looks = LookItem.objects.filter(
            org=self.org, item=source,
            look__capsule__collection__in=allowed_collections(request, self.org),
        )
        target_looks = LookItem.objects.filter(org=self.org, item=target).values("look")
        return Response({
            "source": self.get_serializer(source).data,
            "target": self.get_serializer(target).data,
            "transfers": {
                "instances": Instance.objects.filter(item=source).count() if "inventory.read" in allowed else None,
                "assets": Asset.objects.filter(item=source, clearance__lte=membership.clearance).count() if "assets.read" in allowed else None,
                "looks": looks.exclude(look__in=target_looks).count(),
                "reused_looks": looks.filter(look__in=target_looks).count(),
                "sources": ExternalID.objects.filter(item=source).count(),
            },
            "source_publication": Publication.objects.filter(item=source, active=True).exists(),
        })

    @action(detail=False, methods=["get"])
    def duplicates(self, request, **kwargs):
        qs = self.get_queryset().filter(merged_into__isnull=True).exclude(state="archived")[:2000]
        groups = {}
        for i in qs:
            groups.setdefault((i.collection_id, " ".join(i.title.casefold().split())), []).append(i)
        return Response(
            [
                {"title": rows[0].title, "collection": rows[0].collection.title,
                 "candidates": self.get_serializer(rows, many=True).data}
                for rows in groups.values()
                if len(rows) > 1
            ]
        )

    @action(detail=True, methods=["get", "post"])
    def assets(self, request, **kwargs):
        item = self.get_object()
        require(
            request,
            self.org,
            "assets.edit" if request.method == "POST" else "assets.read",
            item.collection,
            item,
        )
        if request.method == "GET":
            m = member(request.user, self.org)
            return Response(
                [
                    {
                        "id": str(a.pk),
                        "title": a.title,
                        "kind": a.kind,
                        "versions": [
                            {
                                "id": str(v.pk),
                                "number": v.number,
                                "size": v.size,
                                "checksum": v.checksum,
                                "state": v.state,
                                "url": f"/api/files/{v.pk}/",
                            }
                            for v in a.versions.order_by("-number")
                        ],
                    }
                    for a in Asset.objects.filter(item=item, clearance__lte=m.clearance)
                ]
            )
        upload = request.FILES.get("file")
        kind = request.data.get("kind", "photo")
        if not upload:
            raise ValidationError("Выберите файл.")
        content, checksum, mime, size = prepare(upload, kind)
        with transaction.atomic():
            locked = Item.objects.select_for_update().get(pk=item.pk)
            m = require(request, self.org, "assets.edit", locked.collection, locked)
            if locked.state != "draft":
                raise ValidationError(
                    "Для изменения файлов создайте черновик карточки."
                )
            if request.data.get("asset_id"):
                a = get_object_or_404(
                    Asset.objects.select_for_update(),
                    pk=uid(request.data["asset_id"]),
                    item=locked,
                    org=self.org,
                    clearance__lte=m.clearance,
                )
                if a.kind != kind:
                    raise ValidationError("Нельзя изменить тип материала.")
            else:
                a = Asset.objects.create(
                    org=self.org,
                    item=locked,
                    kind=kind,
                    title=str(request.data.get("title", upload.name))[:160],
                    clearance=locked.clearance,
                    author=request.user,
                )
            n = (a.versions.aggregate(n=Max("number"))["n"] or 0) + 1
            v = AssetVersion.objects.create(
                org=self.org,
                asset=a,
                number=n,
                file=content,
                checksum=checksum,
                mime=mime,
                size=size,
                state="ready",
                actor=request.user,
            )
            audit(
                self.org,
                request.user,
                "asset.uploaded",
                a,
                {"version": str(v.pk), "checksum": checksum},
            )
        return Response({"id": str(v.pk), "asset": str(a.pk), "number": n}, status=201)


class InstanceView(TenantView):
    serializer_class = InventoryInstanceSerializer
    permission = "inventory.manage"

    def get_queryset(self):
        items = visible_items(
            self.request, self.org, Item.objects.filter(org=self.org), "inventory.read"
        )
        instances = (
            Instance.objects.filter(org=self.org, item__in=items)
            .select_related("item__collection", "location", "condition")
            .order_by("-created_at", "-id")
        )
        if self.action in {"list", "export"}:
            query = self.request.query_params.get("q", "").strip()
            status = self.request.query_params.get("status")
            if query:
                instances = instances.filter(
                    Q(inventory_no__icontains=query) | Q(item__title__icontains=query)
                )
            if status:
                instances = instances.filter(status=status)
        return instances

    @action(detail=False, methods=["get"])
    def export(self, request, **kwargs):
        collections = allowed_collections(request, self.org, "inventory.manage").filter(
            pk__in=allowed_collections(request, self.org, "inventory.read")
        )
        if not collections.exists():
            raise NotFound("Выгрузка остатков недоступна.")
        mfa(request)
        instances = self.get_queryset().filter(item__collection__in=collections)
        labels = {
            "available": "Доступно", "issued": "Выдано",
            "service": "На обслуживании", "retired": "Списано",
        }
        response = csv_download(
            "inventory.csv",
            ["Инвентарный номер", "Модель", "Мастер-код", "Коллекция", "Размер", "Статус", "Место хранения"],
            (
                (record.inventory_no, record.item.title, record.item.code, record.item.collection.title,
                 record.size, labels.get(record.status, record.status),
                 "У получателя" if record.status == "issued" else record.location.name if record.location else "")
                for record in instances.iterator()
            ),
        )
        audit(self.org, request.user, "inventory.exported", self.org)
        return response

    def create(self, request, **kwargs):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        self.validate_tenant(s)
        d = {
            k: v
            for k, v in s.validated_data.items()
            if k in {"item", "inventory_no", "size", "location", "condition"}
        }
        i = d["item"]
        require(request, self.org, "inventory.manage", i.collection, i)
        for k in ["location", "condition"]:
            if d.get(k) and (d[k].kind != k or not d[k].active):
                raise ValidationError("Неверный справочник.")
        obj = Instance.objects.create(org=self.org, **d)
        audit(self.org, request.user, "instance.created", obj)
        return Response(self.get_serializer(obj).data, status=201)

    def partial_update(self, request, **kwargs):
        raise ValidationError("Используйте контролируемые операции экземпляра.")

    @action(
        detail=True,
        methods=["post"],
        url_path="operations/(?P<operation>issue|return|move|service|retire|restore)",
    )
    def operate(self, request, operation=None, **kwargs):
        return Response(
            svc.operate(
                request,
                self.get_object(),
                operation,
                request.data,
                request.headers.get("Idempotency-Key"),
            )
        )

    @action(detail=True, methods=["post"])
    def reserve(self, request, **kwargs):
        return Response(
            {"id": str(svc.reserve(request, self.get_object(), request.data).pk)},
            status=201,
        )

    @action(detail=True, methods=["get"])
    def history(self, request, **kwargs):
        i = self.get_object()
        m = member(request.user, self.org)
        if "inventory.manage" not in permissions(m, i.item.collection):
            return Response({
                "can_manage": False,
                "operations": [],
                "loans": list(Loan.objects.filter(instance=i, returned_at__isnull=True).values("due_at")),
                "reservations": list(
                    Reservation.objects.filter(instance=i, status="active", ends_at__gt=timezone.now())
                    .order_by("-starts_at").values("id", "starts_at", "ends_at", "status")
                ),
            })
        return Response(
            {
                "can_manage": True,
                "operations": list(
                    Operation.objects.filter(instance=i)
                    .order_by("-created_at")
                    .values("id", "kind", "detail", "created_at")[:100]
                ),
                "loans": list(
                    Loan.objects.filter(instance=i).order_by("-created_at").values(
                        "id", "recipient", "purpose", "due_at", "returned_at"
                    )
                ),
                "reservations": list(
                    Reservation.objects.filter(instance=i).order_by("-starts_at").values(
                        "id", "starts_at", "ends_at", "status", "user__username", "user__display_name"
                    )
                ),
            }
        )


@api_view(["GET", "POST"])
def members(request, org_id):
    org = get_object_or_404(Organization, pk=org_id)
    if request.method == "GET":
        manager = require(request, org, "members.manage")
        grants = delegation_grants(manager)
        assignments = {}
        for a in Assignment.objects.filter(org=org, role__org=org).select_related("role__collection"):
            assignments.setdefault(a.member_id, []).append(a)
        rows = []
        for employee in Membership.objects.filter(org=org).select_related("user").order_by("user__username"):
            assigned = assignments.get(employee.pk, [])
            rows.append({
                "id": employee.pk,
                "user__id": employee.user_id,
                "user__email": employee.user.email,
                "user__username": employee.user.username,
                "user__display_name": employee.user.display_name,
                "active": employee.active,
                "is_owner": employee.is_owner,
                "clearance": employee.clearance,
                "external": employee.external,
                "expires_at": employee.expires_at,
                "can_manage": can_manage_member(manager, employee, [a.role for a in assigned], grants),
                "roles": [
                    {"id": str(a.role_id), "assignment": str(a.pk), "name": a.role.name,
                     "collection": a.role.collection.title if a.role.collection else None}
                    for a in assigned
                ],
            })
        return Response(rows)
    with transaction.atomic():
        Organization.objects.select_for_update().get(pk=org.pk)
        manager = require(request, org, "members.manage", critical=True)
        m = get_object_or_404(
            Membership.objects.select_for_update(),
            org=org,
            pk=uid(request.data.get("id")),
        )
        require_member_manager(manager, m)
        before = trail.membership_snapshot(m)
        for k in ["active", "external"]:
            if k in request.data:
                if type(request.data[k]) != bool:
                    raise ValidationError("Ожидается boolean.")
                setattr(m, k, request.data[k])
        if "clearance" in request.data:
            c = request.data["clearance"]
            if (
                type(c) != int
                or c not in [0, 1, 2]
                or c > manager.clearance
            ):
                raise PermissionDenied()
            m.clearance = c
        if "expires_at" in request.data:
            from rest_framework.fields import DateTimeField

            m.expires_at = DateTimeField(allow_null=True).run_validation(
                request.data["expires_at"]
            )
        require_member_manager(manager, m)
        changed = trail.changes(before, trail.membership_snapshot(m))
        if changed:
            m.save()
            audit(org, request.user, "membership.updated", m, {
                "target": trail.person_snapshot(m.user), "changes": changed,
            })
    return Response({"id": str(m.pk)})


@api_view(["GET", "POST"])
def invite(request, org_id):
    from rest_framework.fields import EmailField

    org = get_object_or_404(Organization, pk=org_id)
    if request.method == "GET":
        manager = require(request, org, "members.manage")
        pending = Invitation.objects.filter(org=org, accepted_at__isnull=True, expires_at__gt=timezone.now())
        if not manager.is_owner:
            pending = pending.filter(invited_by=request.user)
        return Response(list(pending.order_by("-created_at").values(
            "id", "email", "expires_at", "role__name", "role__collection__title",
        )))
    email = EmailField().run_validation(request.data.get("email")).casefold()
    token = secrets.token_urlsafe(32)
    with transaction.atomic():
        Organization.objects.select_for_update().get(pk=org.pk)
        manager = require(request, org, "members.manage", critical=True)
        role = None
        if request.data.get("role"):
            role = get_object_or_404(Role.objects.select_related("collection"), pk=uid(request.data["role"]), org=org)
            if not can_delegate_role(manager, role):
                raise PermissionDenied("У вас недостаточно полномочий, чтобы назначить эту роль.")
        inv = Invitation.objects.create(
            org=org,
            email=email,
            role=role,
            token_hash=hashlib.sha256(token.encode()).hexdigest(),
            expires_at=timezone.now() + timedelta(days=3),
            invited_by=request.user,
        )
        audit(org, request.user, "invitation.created", inv, {
            **trail.invitation_detail(inv),
            "role_access": invitation_role_access(role),
        })
    send_mail(
        "Приглашение в ATELIER",
        f"Вас пригласили в {org.name}. Войдите с этим email и откройте: {settings.PUBLIC_BASE_URL}/invite?token={token}",
        settings.DEFAULT_FROM_EMAIL,
        [email],
    )
    return Response({"sent": True}, status=201)


@api_view(["POST"])
@transaction.atomic
def revoke_invitation(request, org_id, pk):
    org = get_object_or_404(Organization.objects.select_for_update(), pk=org_id)
    manager = require(request, org, "members.manage", critical=True)
    pending = Invitation.objects.filter(org=org, accepted_at__isnull=True, expires_at__gt=timezone.now())
    if not manager.is_owner:
        pending = pending.filter(invited_by=request.user)
    invitation = get_object_or_404(pending, pk=pk)
    detail = trail.invitation_detail(invitation)
    invitation.expires_at = timezone.now()
    invitation.save(update_fields=["expires_at"])
    audit(org, request.user, "invitation.revoked", invitation, detail)
    return Response(status=204)


def invitation_role_access(role):
    if role is None:
        return None
    return {
        "role": str(role.pk),
        "collection": str(role.collection_id) if role.collection_id else None,
        "permissions": sorted(set(role.permissions)),
    }


@api_view(["POST"])
@transaction.atomic
def accept_invite(request):
    from allauth.account.models import EmailAddress

    token = text(request.data, "token", 150)
    invitations = Invitation.objects.filter(
        token_hash=hashlib.sha256(token.encode()).hexdigest(),
        accepted_at__isnull=True,
        expires_at__gt=timezone.now(),
    )
    org_id = get_object_or_404(invitations.only("org_id")).org_id
    Organization.objects.select_for_update().get(pk=org_id)
    inv = get_object_or_404(
        invitations.select_related("org", "invited_by", "role__collection"),
        expires_at__gt=timezone.now(),
    )
    if not EmailAddress.objects.filter(
        user=request.user, email__iexact=inv.email, verified=True
    ).exists():
        raise PermissionDenied("Приглашение предназначено подтверждённому email.")
    try:
        manager = member(inv.invited_by, inv.org)
    except NotFound:
        manager = None
    if not manager or not inv.invited_by.is_active or "members.manage" not in permissions(manager):
        raise PermissionDenied("Приглашение больше не действует. Попросите владельца отправить новое.")
    if inv.role:
        recorded = Audit.objects.filter(
            org=inv.org, action="invitation.created", object_id=str(inv.pk),
        ).order_by("-created_at").values_list("detail", flat=True).first()
        if not recorded or recorded.get("role_access") != invitation_role_access(inv.role) or not can_delegate_role(manager, inv.role):
            raise PermissionDenied("Доступ по приглашению изменился. Попросите отправить новое приглашение.")
    m, created = Membership.objects.get_or_create(
        org=inv.org, user=request.user,
        defaults={"clearance": min(1, manager.clearance), "external": manager.external, "expires_at": manager.expires_at},
    )
    if not m.active or (m.expires_at and m.expires_at <= timezone.now()):
        raise PermissionDenied("Доступ отозван. Обратитесь к владельцу.")
    if not created and inv.role:
        require_member_manager(manager, m)
    if inv.role:
        assignment, granted = Assignment.objects.get_or_create(org=inv.org, member=m, role=inv.role)
        if granted:
            audit(inv.org, inv.invited_by, "assignment.created", assignment, {
                **trail.assignment_detail(assignment), "invitation": str(inv.pk),
            })
    inv.accepted_at = timezone.now()
    inv.save(update_fields=["accepted_at"])
    audit(inv.org, request.user, "invitation.accepted", inv, {
        **trail.invitation_detail(inv), "target": trail.person_snapshot(request.user),
        "member": str(m.pk),
    })
    return Response({"organization": str(inv.org_id)})


@api_view(["GET"])
def audit_events(request, org_id):
    org = get_object_or_404(Organization, pk=org_id)
    require(request, org, "audit.read", critical=True)
    rows = Audit.objects.filter(org=org).order_by("-created_at", "-pk").values(
        "id", "action", "object_type", "object_id", "detail",
        "request_id", "actor_id", "actor__username", "actor__display_name", "created_at",
    )
    if not request.query_params:
        return Response(list(rows[:200]))
    group = request.query_params.get("group", "all")
    if group not in {"all", "access"}:
        raise ValidationError({"group": "Выберите все события или события доступа."})
    if group == "access":
        prefixes = Q()
        for prefix in trail.ACCESS_PREFIXES:
            prefixes |= Q(action__startswith=prefix)
        rows = rows.filter(prefixes)
    query = request.query_params.get("q", "").strip()[:100]
    if query:
        rows = rows.filter(
            Q(action__icontains=query) | Q(object_id__icontains=query)
            | Q(actor__username__icontains=query) | Q(actor__display_name__icontains=query)
            | Q(detail__actor__label__icontains=query)
            | Q(detail__target__label__icontains=query)
            | Q(detail__role__label__icontains=query)
            | Q(detail__role__collection__icontains=query)
        )
    paginator = PageNumberPagination()
    return paginator.get_paginated_response(list(paginator.paginate_queryset(rows, request)))


@api_view(["GET"])
@permission_classes([AllowAny])
def public_catalog(request, pk=None):
    qs = live()
    if pk:
        return Response(public_data(get_object_or_404(qs, pk=pk), request.user))
    q = request.query_params.get("q", "")[:100]
    if q:
        qs = qs.filter(
            Q(snapshot__title__icontains=q)
            | Q(snapshot__organization__icontains=q)
            | Q(snapshot__collection__icontains=q)
        )
    if request.query_params.get("favorites") == "1":
        if not request.user.is_authenticated:
            raise PermissionDenied()
        qs = qs.filter(favorite__user=request.user)
    if request.query_params.get("following") == "1":
        if not request.user.is_authenticated:
            raise PermissionDenied("Войдите, чтобы увидеть подписки.")
        qs = qs.filter(item__collection__follow__user=request.user)
    if request.query_params.get("has_3d") == "1":
        qs = qs.filter(assets__asset__kind="glb").distinct()
    if request.query_params.get("organization"):
        qs = qs.filter(org_id=uid(request.query_params["organization"]))
    if request.query_params.get("collection"):
        qs = qs.filter(item__collection_id=uid(request.query_params["collection"]))
    sort = request.query_params.get("sort")
    if sort == "popular":
        qs = qs.annotate(like_count=Count("like", distinct=True)).order_by("-like_count", "-created_at", "-pk")
    elif sort == "old":
        qs = qs.order_by("created_at", "pk")
    else:
        qs = qs.order_by("-created_at", "-pk")
    try:
        page = max(1, min(int(request.query_params.get("page", 1)), 10000))
    except ValueError:
        raise ValidationError("Некорректная страница.")
    return Response(
        {
            "count": qs.count(),
            "results": [
                public_data(p, request.user) for p in qs[(page - 1) * 24 : page * 24]
            ],
        }
    )


@api_view(["GET"])
@permission_classes([AllowAny])
def public_author(request, pk):
    u = get_object_or_404(User, pk=pk, is_active=True)
    pubs = live().filter(publisher_id=u.pk).order_by("-created_at")[:48]
    return Response(
        {
            "id": u.pk,
            "name": u.display_name or u.username,
            "bio": u.bio,
            "website": u.website,
            "avatar_url": f"/api/avatars/{u.pk}/" if u.avatar else None,
            "publications": [public_data(p, request.user) for p in pubs],
        }
    )


@api_view(["GET"])
@permission_classes([AllowAny])
def public_organization(request, pk):
    org = get_object_or_404(Organization, pk=pk)
    qs = live().filter(org_id=org.pk).order_by("-created_at")
    collection_ids = (
        qs.values_list("item__collection_id", flat=True).distinct()[:50]
    )
    collections = list(
        Collection.objects.filter(id__in=list(collection_ids)).values(
            "id", "title", "season"
        )
    )
    return Response(
        {
            "id": str(org.pk),
            "name": org.name,
            "publications_count": qs.count(),
            "members_count": Membership.objects.filter(
                org=org, active=True
            ).count(),
            "collections": collections,
        }
    )


@api_view(["GET"])
@permission_classes([AllowAny])
def file_content(request, pk, public=False):
    v = get_object_or_404(
        AssetVersion.objects.select_related("asset__item__collection", "org"),
        pk=pk,
        state="ready",
    )
    download = request.query_params.get("download") == "1"
    if public:
        p = get_object_or_404(live(), assets=v)
        if download and not p.allow_download:
            raise PermissionDenied("Скачивание исходника запрещено автором.")
        if v.asset.kind == "document" and not p.allow_download:
            raise PermissionDenied()
    else:
        if not request.user.is_authenticated:
            raise PermissionDenied()
        a = v.asset
        m = require(
            request,
            v.org,
            "assets.download" if download else "assets.read",
            a.item.collection,
            a.item,
        )
        if a.clearance > m.clearance:
            raise PermissionDenied()
    response = FileResponse(
        v.file.open("rb"),
        content_type=v.mime,
        as_attachment=download or v.asset.kind == "document",
        filename=f"{v.pk}"
        + {"photo": ".jpg", "glb": ".glb", "document": ".pdf"}[v.asset.kind],
    )
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return response


@api_view(["PUT", "DELETE"])
def react(request, pk, kind):

    if kind not in ["like", "favorite"]:
        raise ValidationError("Неизвестная реакция.")
    p = get_object_or_404(live(), pk=pk)
    model = {"like": Like, "favorite": Favorite}[kind]
    if request.method == "PUT":
        obj, created = model.objects.get_or_create(user=request.user, publication=p)
        # Лайк виден автору публикации; избранное приватно и уведомлений не создаёт.
        if kind == "like" and created and p.publisher_id != request.user.pk:
            Notification.objects.create(
                user_id=p.publisher_id,
                publication=p,
                text=f"Новая отметка «нравится» на публикации «{p.snapshot.get('title', 'публикация')}»",
            )
    else:
        model.objects.filter(user=request.user, publication=p).delete()
    return Response(status=204)


@api_view(["GET", "POST"])
@permission_classes([AllowAny])
def comments(request, pk):
    p = get_object_or_404(live(), pk=pk)
    if request.method == "GET":
        return Response(
            list(
                Comment.objects.filter(
                    publication=p,
                    hidden=False,
                    moderation_hidden=False,
                    user__is_active=True,
                )
                .order_by("-created_at")
                .values(
                    "id",
                    "user_id",
                    "user__username",
                    "user__display_name",
                    "user__avatar",
                    "parent",
                    "text",
                    "created_at",
                    "edited_at",
                )[:100]
            )
        )
    if not request.user.is_authenticated:
        raise PermissionDenied()
    if (
        Comment.objects.filter(
            user=request.user, created_at__gte=timezone.now() - timedelta(minutes=1)
        ).count()
        >= 5
    ):
        raise ValidationError("Не более пяти комментариев в минуту.")
    s = CommentInput(data=request.data)
    s.is_valid(raise_exception=True)
    d = s.validated_data
    parent = (
        get_object_or_404(
            Comment,
            pk=d["parent"],
            publication=p,
            hidden=False,
            moderation_hidden=False,
        )
        if d.get("parent")
        else None
    )
    c = Comment.objects.create(
        user=request.user, publication=p, text=d["text"], parent=parent
    )
    recipients = []
    if p.publisher_id != request.user.pk:
        recipients.append(
            (p.publisher_id, f"Новый комментарий к публикации «{p.snapshot.get('title', 'публикация')}»")
        )
    if parent and parent.user_id not in (request.user.pk, p.publisher_id):
        recipients.append((parent.user_id, "Ответ на ваш комментарий"))
    Notification.objects.bulk_create(
        [
            Notification(user_id=uid_, publication=p, text=t_)
            for uid_, t_ in dict(recipients).items()
        ]
    )
    return Response({"id": str(c.pk)}, status=201)


@api_view(["PATCH", "DELETE", "POST"])
def comment_action(request, pk):
    c = get_object_or_404(
        Comment, pk=pk, publication__in=live(), hidden=False, moderation_hidden=False
    )
    if request.method == "POST":
        Report.objects.get_or_create(
            user=request.user,
            comment=c,
            defaults={"reason": text(request.data, "reason", 1000)},
        )
        return Response(status=201)
    if c.user_id != request.user.pk:
        raise PermissionDenied()
    if request.method == "DELETE":
        c.hidden = True
    else:
        c.text = text(request.data, "text", 3000)
        c.edited_at = timezone.now()
    c.save()
    return Response(status=204)


@api_view(["GET", "POST"])
def moderation(request, org_id):
    """Жалобы организации. Комментарии к своим публикациям организация
    модерирует сама; решение по жалобе на публикацию принимает платформа."""
    org = get_object_or_404(Organization, pk=org_id)
    require(request, org, "comments.moderate")
    qs = Report.objects.filter(comment__publication__org=org, resolved=False)
    if request.method == "GET":
        return Response(
            {
                "comments": list(
                    qs.values(
                        "id",
                        "reason",
                        "comment__text",
                        "comment_id",
                        "comment__hidden",
                        "created_at",
                    )[:100]
                ),
                "publication_reports": list(
                    PublicationReport.objects.filter(
                        publication__org=org, resolved=False
                    )
                    .order_by("-created_at")
                    .values(
                        "id",
                        "reason",
                        "publication_id",
                        "created_at",
                        publication_title=F("publication__snapshot__title"),
                    )[:100]
                ),
            }
        )
    r = get_object_or_404(qs, pk=uid(request.data.get("id")))
    if type(request.data.get("hide")) != bool:
        raise ValidationError("Укажите hide.")
    with transaction.atomic():
        if request.data["hide"]:
            r.comment.hidden = True
            r.comment.save()
        Report.objects.filter(comment=r.comment).update(resolved=True)
        audit(
            org,
            request.user,
            "comment.moderated",
            r.comment,
            {"hidden": r.comment.hidden},
        )
    return Response(status=204)


@api_view(["PUT", "DELETE"])
def follow(request, pk):
    c = get_object_or_404(
        Collection.objects.filter(item__publication__in=live()).distinct(), pk=pk
    )
    if request.method == "PUT":
        Follow.objects.get_or_create(user=request.user, collection=c)
    else:
        Follow.objects.filter(user=request.user, collection=c).delete()
    return Response(status=204)


@api_view(["GET", "POST"])
def notifications(request):
    qs = Notification.objects.filter(user=request.user).filter(
        Q(publication__isnull=True) | Q(publication__in=live())
    )
    if request.method == "POST":
        qs.filter(pk=uid(request.data.get("id"))).update(read=True)
        return Response(status=204)
    return Response(
        list(
            qs.order_by("-created_at").values(
                "id", "text", "publication_id", "read", "created_at"
            )[:100]
        )
    )


@api_view(["POST"])
def import_csv(request, org_id):
    org = get_object_or_404(Organization, pk=org_id)
    c = get_object_or_404(Collection, org=org, pk=uid(request.data.get("collection")))
    require(request, org, "catalog.import", c, critical=True)
    require(request, org, "catalog.edit", c)
    if c.archived:
        raise ValidationError("Выберите активную коллекцию.")
    f = request.FILES.get("file")
    if not f or f.size > 2 * 1024 * 1024:
        raise ValidationError("Выберите CSV до 2 МБ.")
    source = request.data.get("source", "")
    if source:
        source = text(request.data, "source", 80).casefold()
        if len(source) > 80 or "\x00" in source:
            raise ValidationError("Укажите имя источника длиной до 80 символов.")
    content = f.read()
    try:
        reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig")), strict=True)
        headers = reader.fieldnames or []
        if not {"code", "title"}.issubset(headers) or len(headers) != len(set(headers)):
            raise ValidationError("В первой строке должны быть уникальные заголовки code и title.")
        if source and "external_id" not in headers:
            raise ValidationError("При загрузке из источника добавьте столбец external_id.")
        rows = list(reader)
    except UnicodeError:
        raise ValidationError("Нужен CSV UTF-8.")
    except csv.Error:
        raise ValidationError("Проверьте разделители и кавычки в CSV.")
    if not rows:
        raise ValidationError("В CSV есть заголовки, но нет записей.")
    if len(rows) > 1000:
        raise ValidationError("До 1000 строк на пакет.")
    commit = request.data.get("commit") == "true"
    if source:
        return Response(import_from_source(request, c, rows, source, hashlib.sha256(content).hexdigest(), commit))
    errors = []
    seen = set()
    clean = []
    for n, row in enumerate(rows, 2):
        code = (row.get("code") or "").strip()
        title = (row.get("title") or "").strip()
        key = code.casefold()
        problem = row_problem(row, code, title)
        if not problem:
            if key in seen:
                problem = "Этот мастер-код повторяется в файле."
            elif Item.objects.filter(org=org, code__iexact=code).exists():
                problem = "Этот мастер-код уже есть в каталоге."
            else:
                clean.append((code, title))
        if problem:
            errors.append({"row": n, "error": problem})
        seen.add(key)
    if not commit or errors:
        return Response({"valid": len(clean), "errors": errors, "committed": False})
    with transaction.atomic():
        batch = secrets.token_hex(8)
        for code, title in clean:
            i = svc.save_new_item(Item(
                org=org, collection=c, code=code, title=title, author=request.user
            ))
            ExternalID.objects.create(org=org, item=i, source="csv:" + batch, key=code)
        audit(
            org,
            request.user,
            "import.completed",
            c,
            {"batch": batch, "count": len(clean)},
        )
    return Response({"valid": len(clean), "errors": [], "committed": True})


@api_view(["GET"])
def export_csv(request, org_id):
    org = get_object_or_404(Organization, pk=org_id)
    require(request, org, "catalog.export", critical=True)
    qs = visible_items(request, org, Item.objects.filter(org=org), "catalog.export")
    response = csv_download("catalog.csv", ["code", "title", "state", "version"],
                            qs.values_list("code", "title", "state", "version").iterator())
    audit(org, request.user, "catalog.exported", org)
    return response


@api_view(["POST"])
@transaction.atomic
def cancel_reservation(request, org_id, pk):
    org = get_object_or_404(Organization, pk=org_id)
    r = get_object_or_404(
        Reservation.objects.select_for_update().select_related(
            "instance__item__collection"
        ),
        org=org,
        pk=pk,
    )
    i = r.instance.item
    require(request, org, "inventory.manage", i.collection, i)
    if r.status != "active":
        raise ValidationError("Резервирование уже закрыто.")
    r.status = "cancelled"
    r.save()
    audit(org, request.user, "reservation.cancelled", r)
    return Response(status=204)


@api_view(["GET", "POST"])
def item_requests(request, org_id):
    """Заявки координаторов на изделия. Свои видит любой участник,
    полный список — держатель экземпляров."""
    org = get_object_or_404(Organization, pk=org_id)
    member(request.user, org)
    if request.method == "GET":
        managed_items = visible_items(request, org, Item.objects.filter(org=org), "inventory.manage")
        requested_items = visible_items(request, org, Item.objects.filter(org=org), "inventory.request")
        can_decide = Q(instance__item__in=managed_items)
        can_cancel = Q(requester=request.user, instance__item__in=requested_items)
        qs = (
            ItemRequest.objects.filter(org=org)
            .filter(can_decide | can_cancel)
            .annotate(
                can_decide=Case(When(can_decide & Q(status="pending"), then=Value(True)), default=Value(False), output_field=BooleanField()),
                can_cancel=Case(When(can_cancel & Q(status="pending"), then=Value(True)), default=Value(False), output_field=BooleanField()),
            )
            .order_by("-created_at")
        )
        return Response(
            list(
                qs.values(
                    "id",
                    "status",
                    "purpose",
                    "starts_at",
                    "ends_at",
                    "decision_note",
                    "decided_at",
                    "instance_id",
                    "instance__inventory_no",
                    "instance__item__title",
                    "instance__item__code",
                    "requester__username",
                    "requester__display_name",
                    "decided_by__username",
                    "can_decide",
                    "can_cancel",
                )[:100]
            )
        )
    instance = get_object_or_404(
        Instance.objects.select_related("item__collection"), org=org, pk=uid(request.data.get("instance"))
    )
    require(request, org, "inventory.request", instance.item.collection, instance.item, critical=True)
    purpose = text(request.data, "purpose", 500)
    from rest_framework.fields import DateTimeField

    start = DateTimeField().run_validation(request.data.get("starts_at"))
    end = DateTimeField().run_validation(request.data.get("ends_at"))
    if end <= start:
        raise ValidationError("Конец интервала должен быть позже начала.")
    if start < timezone.now() - timedelta(minutes=1):
        raise ValidationError("Интервал в прошлом.")
    if instance.status in {"retired", "service"}:
        raise ValidationError("Изделие недоступно для заявки.")
    r = ItemRequest.objects.create(
        org=org,
        instance=instance,
        requester=request.user,
        purpose=purpose,
        starts_at=start,
        ends_at=end,
    )
    audit(org, request.user, "item_request.created", r)
    return Response({"id": str(r.pk)}, status=201)


@api_view(["GET"])
def request_options(request, org_id):
    org = get_object_or_404(Organization, pk=org_id)
    items = visible_items(request, org, Item.objects.filter(org=org), "inventory.request")
    choices = (
        Instance.objects.filter(org=org, item__in=items)
        .exclude(status__in=["retired", "service"])
        .order_by("item__title", "inventory_no", "id")
        .values("id", "inventory_no", "size", "status", "item__title")
    )
    paginator = PageNumberPagination()
    return paginator.get_paginated_response(list(paginator.paginate_queryset(choices, request)))


@api_view(["POST"])
@transaction.atomic
def item_request_decide(request, org_id, pk):
    org = get_object_or_404(Organization, pk=org_id)
    r = get_object_or_404(
        ItemRequest.objects.select_for_update(), org=org, pk=pk
    )
    if r.status != "pending":
        raise Conflict("Заявка уже рассмотрена.")
    decision = request.data.get("decision")
    if decision not in ("approve", "reject"):
        raise ValidationError("Решение: approve или reject.")
    member(request.user, org)
    item = r.instance.item
    decided_by_actor = request.user
    if decision == "approve":
        require(request, org, "inventory.manage", item.collection, item, critical=True)
        note = text(request.data, "note", 300) if request.data.get("note") else ""
        # Резерв создаёт держатель: проверки пересечений — в сервисе reserve.
        svc.reserve(
            request,
            r.instance,
            {"starts_at": r.starts_at.isoformat(), "ends_at": r.ends_at.isoformat()},
            user=r.requester,
        )
        r.status = "approved"
    elif r.requester_id == request.user.pk:
        require(request, org, "inventory.request", item.collection, item)
        # Свою заявку заявитель отменяет — это не отказ держателя.
        r.status = "cancelled"
        note = "Отменена заявителем"
        decided_by_actor = None
    else:
        require(request, org, "inventory.manage", item.collection, item, critical=True)
        note = text(request.data, "note", 300)
        r.status = "rejected"
    r.decided_by = decided_by_actor or r.decided_by
    r.decided_at = timezone.now()
    r.decision_note = note
    r.save()
    if r.requester_id != request.user.pk:
        Notification.objects.create(
            user_id=r.requester_id,
            text=(
                "Ваша заявка на изделие "
                f"{'согласована' if decision == 'approve' else 'отклонена'}"
            ),
        )
    audit(org, request.user, f"item_request.{decision}", r)
    return Response({"status": r.status})


@api_view(["GET"])
def instance_label(request, org_id, pk):
    org = get_object_or_404(Organization, pk=org_id)
    i = get_object_or_404(Instance, org=org, pk=pk)
    require(request, org, "inventory.read", i.item.collection, i.item)
    return Response(
        {
            "inventory_no": i.inventory_no,
            "size": i.size,
            "item_title": i.item.title,
            "item_code": i.item.code,
            "org_name": org.name,
        }
    )


@api_view(["GET"])
def reports(request, org_id):
    org = get_object_or_404(Organization, pk=org_id)
    items = visible_items(request, org, Item.objects.filter(org=org), "inventory.read")
    instances = Instance.objects.filter(org=org, item__in=items)
    managed_items = visible_items(request, org, items, "inventory.manage")
    managed_instances = instances.filter(item__in=managed_items)
    now = timezone.now()
    open_loans = list(
        Loan.objects.filter(org=org, instance__in=managed_instances, returned_at__isnull=True)
        .order_by("due_at")
        .values(
            "id",
            "instance_id",
            "instance__inventory_no",
            "instance__item__title",
            "instance__item__code",
            "recipient",
            "purpose",
            "due_at",
        )
    )
    for loan in open_loans:
        loan["overdue"] = loan["due_at"] < now
    reservations = list(
        Reservation.objects.filter(
            org=org, instance__in=managed_instances, status="active", ends_at__gte=now
        )
        .order_by("starts_at")
        .values(
            "id",
            "instance__inventory_no",
            "instance__item__title",
            "starts_at",
            "ends_at",
            "user__username",
        )
    )
    by_status = dict(
        instances
        .values_list("status")
        .annotate(n=Count("id"))
    )
    by_state = dict(
        items.values_list("state").annotate(n=Count("id"))
    )
    items_total = items.count()
    asset_items = visible_items(request, org, items, "assets.read")
    membership = member(request.user, org)
    items_with_photo = (
        Asset.objects.filter(
            org=org, item__in=asset_items, clearance__lte=membership.clearance,
            kind="photo", versions__state="ready",
        )
        .values("item_id")
        .distinct()
        .count()
    )
    return Response(
        {
            "open_loans": open_loans,
            "reservations": reservations,
            "instance_summary": by_status,
            "catalog_summary": by_state,
            "quality": {
                "items_total": items_total,
                "items_with_photo": items_with_photo,
                "items_without_photo": max(0, items_total - items_with_photo),
            },
            "generated_at": now,
        }
    )


@api_view(["GET"])
def usage_counts(request, org_id):
    """Сколько записей используют каждое значение справочника и атрибут."""
    org = get_object_or_404(Organization, pk=org_id)
    items = visible_items(request, org, Item.objects.filter(org=org), "catalog.read")
    inventory_items = visible_items(request, org, Item.objects.filter(org=org), "inventory.read")
    instances = Instance.objects.filter(org=org, item__in=inventory_items)
    taxon_counts: dict = {}
    for row in (
        items.filter(category__isnull=False)
        .values("category")
        .annotate(n=Count("id"))
    ):
        taxon_counts[str(row["category"])] = row["n"]
    for row in (
        instances.filter(location__isnull=False)
        .values("location")
        .annotate(n=Count("id"))
    ):
        taxon_counts[str(row["location"])] = (
            taxon_counts.get(str(row["location"]), 0) + row["n"]
        )
    for row in (
        instances.filter(condition__isnull=False)
        .values("condition")
        .annotate(n=Count("id"))
    ):
        taxon_counts[str(row["condition"])] = (
            taxon_counts.get(str(row["condition"]), 0) + row["n"]
        )
    field_counts: dict = {}
    for row in items.values_list("data", flat=True):
        for key in (row or {}).get("custom", {}):
            field_counts[key] = field_counts.get(key, 0) + 1
    return Response({"taxons": taxon_counts, "fields": field_counts})


@api_view(["GET"])
def assignments_list(request, org_id):
    org = get_object_or_404(Organization, pk=org_id)
    require(request, org, "members.manage")
    return Response(
        list(
            Assignment.objects.filter(org=org).values(
                "id", "member_id", "role_id", "role__name"
            )
        )
    )


@api_view(["GET", "POST"])
@transaction.atomic
def source_links(request, org_id, pk):
    org = get_object_or_404(Organization, pk=org_id)
    item = get_object_or_404(Item, org=org, pk=pk)
    require(
        request,
        org,
        "catalog.edit" if request.method == "POST" else "catalog.read",
        item.collection,
        item,
    )
    if request.method == "GET":
        return Response(
            list(
                ExternalID.objects.filter(item=item, org=org).values(
                    "id", "source", "key", "created_at"
                )
            )
        )
    source = text(request.data, "source", 100)
    if source.casefold().startswith(SOURCE_PREFIX):
        raise ValidationError("Связь с этим источником создаётся при загрузке CSV.")
    key = text(request.data, "key", 160)
    obj, created = ExternalID.objects.get_or_create(
        org=org, source=source, key=key, defaults={"item": item}
    )
    if not created:
        raise Conflict("Этот внешний ключ уже связан с моделью.")
    audit(org, request.user, "source.linked", item, {"source": source, "key": key})
    return Response({"id": str(obj.pk)}, status=201)


class LookItemView(TenantView):
    serializer_class = LookItemSerializer
    permission = "catalog.edit"

    def get_queryset(self):
        if self.request.method == "GET":
            items = visible_items(self.request, self.org, Item.objects.filter(org=self.org))
            return LookItem.objects.filter(
                org=self.org, item__in=items,
                look__capsule__collection__in=allowed_collections(self.request, self.org),
            ).order_by("-created_at")
        return super().get_queryset()

    def validate_tenant(self, s):
        super().validate_tenant(s)
        i = s.validated_data.get("item", s.instance.item if s.instance else None)
        if i:
            require(self.request, self.org, "catalog.read", i.collection, i)
