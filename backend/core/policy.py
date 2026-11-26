from django.conf import settings
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.db.models import Q
from rest_framework.exceptions import PermissionDenied, NotFound, ValidationError
from .models import Membership, Assignment, Audit, Collection
from .audit_trail import ACCESS_PREFIXES, person_snapshot

PERMISSIONS = {
    "catalog.read": "Просмотр внутренних данных",
    "catalog.edit": "Редактирование мастер-данных",
    "catalog.approve": "Согласование мастер-записей",
    "catalog.archive": "Архивирование и восстановление мастер-записей",
    "catalog.publish": "Публикация в витрине",
    "catalog.export": "Экспорт данных",
    "catalog.import": "Импорт данных",
    "catalog.merge": "Объединение дублей",
    "inventory.read": "Просмотр экземпляров",
    "inventory.request": "Заявка на изделие",
    "inventory.manage": "Движение экземпляров",
    "assets.read": "Просмотр файлов",
    "assets.edit": "Загрузка файлов",
    "assets.download": "Скачивание исходников",
    "roles.manage": "Настройка ролей",
    "members.manage": "Приглашение сотрудников",
    "settings.manage": "Справочники и настройки",
    "audit.read": "Просмотр аудита",
    "comments.moderate": "Рассмотрение жалоб",
    "messages.manage": "Ответы на сообщения модного дома",
}
ORG_ONLY = {
    "members.manage", "settings.manage", "messages.manage",
    "audit.read", "comments.moderate", "catalog.export",
}


def member(user, org):
    if not user.is_authenticated:
        raise PermissionDenied("Требуется вход.")
    m = Membership.objects.filter(org=org, user=user, active=True).first()
    if not m or (m.expires_at and m.expires_at <= timezone.now()):
        raise NotFound("Организация не найдена.")
    return m


def permissions(m, collection=None):
    if m.is_owner:
        return set(PERMISSIONS)
    q = Assignment.objects.filter(member=m, org=m.org, role__org=m.org)
    q = (
        q.filter(Q(role__collection__isnull=True) | Q(role__collection=collection))
        if collection
        else q.filter(role__collection__isnull=True)
    )
    result = set()
    for p in q.values_list("role__permissions", flat=True):
        result.update(p)
    return result


def delegation_grants(manager):
    if manager.is_owner:
        return {None: set(PERMISSIONS)}
    grants = {}
    roles = Assignment.objects.filter(member=manager, org_id=manager.org_id, role__org_id=manager.org_id)
    for scope, codes in roles.values_list("role__collection_id", "role__permissions"):
        grants.setdefault(scope, set()).update(set(codes) - ORG_ONLY if scope else codes)
    return grants


def can_delegate_role(manager, role, grants=None):
    if role.org_id != manager.org_id:
        return False
    if role.collection_id and (role.collection.org_id != manager.org_id or set(role.permissions) & ORG_ONLY):
        return False
    if grants is None:
        grants = delegation_grants(manager)
    return set(role.permissions) <= grants.get(None, set()) | grants.get(role.collection_id, set())


def can_manage_member(manager, target, roles, grants=None):
    if target.org_id != manager.org_id or target.is_owner or target.pk == manager.pk:
        return False
    if manager.is_owner:
        return True
    if target.clearance > manager.clearance or (manager.external and not target.external):
        return False
    if manager.expires_at and (not target.expires_at or target.expires_at > manager.expires_at):
        return False
    if grants is None:
        grants = delegation_grants(manager)
    return all(can_delegate_role(manager, role, grants) for role in roles)


def can_read_revision(membership, data, now):
    if not isinstance(data, dict):
        return False
    clearance = data.get("clearance")
    if type(clearance) is not int or clearance not in (0, 1, 2):
        return membership.clearance == 2 and not membership.external
    if clearance > membership.clearance:
        return False
    if not membership.external:
        return True
    if "embargo_until" not in data:
        return False
    embargo = data["embargo_until"]
    if embargo is None:
        return True
    try:
        cutoff = parse_datetime(embargo)
    except (ValueError, TypeError, OverflowError):
        return False
    return cutoff is not None and timezone.is_aware(cutoff) and cutoff <= now


def mfa(request):
    if not settings.REQUIRE_MFA:
        return
    methods = request.session.get("account_authentication_methods", [])
    if not any(x.get("method") == "mfa" for x in methods):
        raise PermissionDenied(
            "Для этого действия войдите с MFA. Настройка: /accounts/2fa/"
        )


def audit(org, user, action, obj, detail=None):
    if user.is_authenticated and action.startswith(ACCESS_PREFIXES):
        detail = {**(detail or {}), "actor": person_snapshot(user)}
    return Audit.objects.create(
        org=org,
        actor=user if user.is_authenticated else None,
        action=action,
        object_type=obj.__class__.__name__,
        object_id=str(obj.pk),
        detail=detail or {},
    )


def require(request, org, permission, collection=None, item=None, critical=False):
    m = member(request.user, org)
    allowed = permission in permissions(m, collection)
    if item:
        allowed = allowed and m.clearance >= item.clearance
        if m.external and item.embargo_until and item.embargo_until > timezone.now():
            allowed = False
        if item.merged_into_id and permission not in {"catalog.read", "audit.read"}:
            allowed = False
    if not allowed:
        audit(
            org,
            request.user,
            "access.denied",
            item or collection or org,
            {"permission": permission, "policy": "rbac-abac-v1"},
        )
        raise NotFound("Объект не найден или действие недоступно.")
    if critical:
        mfa(request)
    return m


def visible_items(request, org, qs, permission="catalog.read"):
    m = member(request.user, org)
    if permission not in permissions(m):
        ids = Assignment.objects.filter(
            member=m, org=org, role__org=org, role__collection__org=org,
            role__collection__isnull=False
        ).values_list("role__collection_id", "role__permissions")
        allowed = [c for c, p in ids if permission in p]
        qs = qs.filter(collection_id__in=allowed)
    qs = qs.filter(clearance__lte=m.clearance)
    if m.external:
        qs = qs.filter(
            Q(embargo_until__isnull=True) | Q(embargo_until__lte=timezone.now())
        )
    return qs


def allowed_collections(request, org, permission="catalog.read"):
    """Apply organization and collection roles consistently to related views."""
    m = member(request.user, org)
    qs = Collection.objects.filter(org=org)
    if permission in permissions(m):
        return qs
    ids = [
        collection_id
        for collection_id, grants in Assignment.objects.filter(
            member=m, org=org, role__org=org, role__collection__org=org,
        ).values_list("role__collection_id", "role__permissions")
        if permission in grants
    ]
    return qs.filter(pk__in=ids)
