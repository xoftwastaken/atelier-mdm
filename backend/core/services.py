import csv, io, hashlib, json, secrets
from datetime import date, timedelta
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.core.mail import send_mail
from django.conf import settings
from rest_framework.exceptions import ValidationError, PermissionDenied
from .models import *
from .policy import require, audit, member, permissions, mfa, PERMISSIONS
from .errors import Conflict, StaleVersion


def version(obj, value):
    if value is None or type(value) != int:
        raise ValidationError({"version": "Передайте текущую целочисленную версию."})
    if obj.version != value:
        raise StaleVersion()


def timestamp(value, field, optional=False):
    if optional and (value is None or value == ""):
        return None
    try:
        parsed = parse_datetime(value) if isinstance(value, str) else None
    except (ValueError, TypeError, OverflowError):
        parsed = None
    if parsed is None or timezone.is_naive(parsed):
        raise ValidationError({field: "Укажите корректную дату и время с часовым поясом."})
    return parsed


def snapshot(item):
    return {
        "code": item.code,
        "title": item.title,
        "category": str(item.category_id) if item.category_id else None,
        "data": item.data,
        "revision": item.version,
        "clearance": item.clearance,
        "embargo_until": item.embargo_until.isoformat() if item.embargo_until else None,
    }


def quality(item, final=False):
    from .quality import validate_quality
    return validate_quality(item, final=final)


def verify_review_readiness(item, membership):
    from .quality import quality_context, validate_quality

    context = quality_context(item.org, [item.pk], photo_clearance=membership.clearance)
    if "assets.read" not in permissions(membership, item.collection):
        context["photo_items"] = set()
    validate_quality(item, final=True, context=context)


@transaction.atomic
def save_new_item(item):
    item.save()
    audit(item.org, item.author, "item.created", item)
    return item


@transaction.atomic
def edit_item(request, item, data):
    item = Item.objects.select_for_update().get(pk=item.pk)
    require(request, item.org, "catalog.edit", item.collection, item)
    version(item, data.get("version"))
    if item.state in {"review", "archived"}:
        raise Conflict("На проверке или в архиве редактирование запрещено.")
    for field in ["title", "code", "category", "data", "clearance", "embargo_until"]:
        if field in data:
            if field == "category":
                item.category = (
                    Taxon.objects.get(org=item.org, id=data[field], kind="category")
                    if data[field]
                    else None
                )
            elif field == "embargo_until":
                item.embargo_until = timestamp(data[field], field, optional=True)
            else:
                setattr(item, field, data[field])
    if (
        item.clearance not in [0, 1, 2]
        or item.clearance > member(request.user, item.org).clearance
    ):
        raise PermissionDenied("Недостаточный допуск.")
    quality(item)
    item.state = "draft"
    item.version += 1
    item.author = request.user
    item.full_clean(exclude=["approved_data", "data"])
    item.save()
    Revision.objects.create(
        org=item.org,
        item=item,
        number=item.version,
        data=snapshot(item),
        actor=request.user,
        decision="edit",
    )
    audit(item.org, request.user, "item.edited", item, {"version": item.version})
    return item


@transaction.atomic
def transition(request, item, action, data):
    item = Item.objects.select_for_update().get(pk=item.pk)
    perm = {
        "submit": "catalog.edit",
        "approve": "catalog.approve",
        "reject": "catalog.approve",
        "archive": "catalog.archive",
        "unarchive": "catalog.archive",
    }[action]
    membership = require(
        request, item.org, perm, item.collection, item,
        critical=action in {"archive", "unarchive"},
    )
    version(item, data.get("version"))
    if action == "submit":
        if item.state != "draft":
            raise Conflict()
        verify_review_readiness(item, membership)
        item.state = "review"
    elif action in ["approve", "reject"]:
        if item.state != "review":
            raise Conflict()
        if action == "approve":
            verify_review_readiness(item, membership)
            item.approved_data = snapshot(item)
            item.approved_revision = item.version
            item.state = "approved"
        else:
            if not str(data.get("note", "")).strip():
                raise ValidationError("Укажите причину отклонения.")
            item.state = "draft"
    elif action == "unarchive":
        if item.state != "archived":
            raise Conflict("Разархивировать можно только архивную запись.")
        item.state = "draft"
    else:
        item.state = "archived"
        Publication.objects.filter(item=item).update(active=False)
    item.version += 1
    item.save()
    Revision.objects.create(
        org=item.org,
        item=item,
        number=item.version,
        data=snapshot(item),
        actor=request.user,
        decision=action,
        note=str(data.get("note", ""))[:2000],
    )
    audit(item.org, request.user, "item." + action, item, {"version": item.version})
    return item


@transaction.atomic
def publish(request, item, data):
    item = Item.objects.select_for_update().get(pk=item.pk)
    membership = require(
        request, item.org, "catalog.publish", item.collection, item, critical=True
    )
    require(request, item.org, "assets.read", item.collection, item)
    version(item, data.get("version"))
    if item.state != "approved" or not item.approved_data:
        raise Conflict("Публиковать можно только утверждённую запись.")
    if Publication.objects.filter(item=item, moderation_hidden=True).exists():
        raise Conflict("Публикация скрыта модератором. Для восстановления обратитесь к модерации.")
    quality(item, True)
    ids = data.get("assets", [])
    if not isinstance(ids, list) or len(ids) > 30:
        raise ValidationError("Выберите до 30 версий файлов.")
    versions = list(
        AssetVersion.objects.filter(
            id__in=ids, org=item.org, asset__item=item, state="ready",
            asset__clearance__lte=membership.clearance,
        ).select_related("asset")
    )
    if len(versions) != len(set(map(str, ids))):
        raise ValidationError("Выбран недопустимый файл.")
    if not any(v.asset.kind == "photo" for v in versions):
        raise ValidationError("Для витрины обязательна фотография.")
    # Explicit publication declassifies only this snapshot and these versions; no private metadata is serialized.
    scheduled = timestamp(data.get("scheduled_at"), "scheduled_at", optional=True)
    if item.embargo_until and (scheduled or timezone.now()) < item.embargo_until:
        raise ValidationError("Нельзя опубликовать раньше эмбарго.")
    if data.get("allow_download") not in [None, True, False]:
        raise ValidationError("allow_download должен быть boolean.")
    approved = item.approved_data
    attrs = approved.get("data", {})
    public = {
        "title": approved["title"],
        "code": approved["code"],
        "description": attrs.get("description", ""),
        "color": attrs.get("color", ""),
        "year": attrs.get("year"),
        "organization": item.org.name,
        "collection": item.collection.title,
        "collection_id": str(item.collection_id),
    }
    pub, created = Publication.objects.update_or_create(
        item=item,
        defaults={
            "org": item.org,
            "snapshot": public,
            "active": True,
            "allow_download": data.get("allow_download", False),
            "scheduled_at": scheduled,
            "publisher": request.user,
        },
    )
    pub.assets.set(versions)
    audit(
        item.org,
        request.user,
        "publication.updated",
        pub,
        {
            "asset_versions": [str(v.pk) for v in versions],
            "allow_download": pub.allow_download,
            "revision": item.approved_revision,
        },
    )
    # Inbox is queried against visibility at read time; no advance delivery of embargoed titles.
    if created:
        Notification.objects.bulk_create(
            [
                Notification(
                    user_id=uid,
                    text="Новая публикация в коллекции, на которую вы подписаны",
                    publication=pub,
                )
                for uid in Follow.objects.filter(
                    collection=item.collection
                ).values_list("user_id", flat=True)
            ]
        )
    return pub


@transaction.atomic
def operate(request, instance, action, data, key):
    instance = (
        Instance.objects.select_for_update()
        .select_related("item__collection")
        .get(pk=instance.pk)
    )
    require(
        request,
        instance.org,
        "inventory.manage",
        instance.item.collection,
        instance.item,
    )
    if not key or len(key) > 100:
        raise ValidationError("Передайте Idempotency-Key (до 100 символов).")
    fingerprint = hashlib.sha256(
        json.dumps(
            {"instance": str(instance.pk), "action": action, "data": data},
            sort_keys=True,
        ).encode()
    ).hexdigest()
    previous = Idempotency.objects.filter(
        org=instance.org, user=request.user, key=key
    ).first()
    if previous:
        if previous.fingerprint != fingerprint:
            raise Conflict("Этот Idempotency-Key уже использован с другим запросом.")
        return previous.result
    version(instance, data.get("version"))
    detail = {}
    if action == "issue":
        if (
            instance.status != "available"
            or not instance.item.approved_revision
            or instance.item.state == "archived"
        ):
            raise Conflict("Экземпляр недоступен для выдачи.")
        due = timestamp(data.get("due_at"), "due_at")
        if due <= timezone.now():
            raise ValidationError("Укажите будущую дату возврата с часовым поясом.")
        now = timezone.now()
        overlaps = Reservation.objects.filter(
            instance=instance, status="active", starts_at__lt=due, ends_at__gt=now,
        )
        selected_reservation = data.get("reservation")
        if selected_reservation:
            from rest_framework.fields import UUIDField

            reservation_id = UUIDField().run_validation(selected_reservation)
            eligible = overlaps.filter(pk=reservation_id, starts_at__lte=now, ends_at__gte=due)
            if not eligible.exists():
                raise Conflict("Выбранный резерв должен действовать сейчас и покрывать срок выдачи.")
            conflicts = overlaps.exclude(pk=reservation_id)
        else:
            eligible = overlaps.filter(user=request.user)
            conflicts = overlaps.exclude(user=request.user)
        if conflicts.exists():
            raise Conflict("Экземпляр зарезервирован другим пользователем.")
        recipient = data.get("recipient")
        purpose = data.get("purpose")
        if not isinstance(recipient, str) or not isinstance(purpose, str):
            raise ValidationError("Укажите получателя и цель выдачи текстом.")
        recipient = recipient.strip()
        purpose = purpose.strip()
        if not recipient or len(recipient) > 160 or not purpose or len(purpose) > 500:
            raise ValidationError("Укажите получателя и цель выдачи.")
        loan = Loan.objects.create(
            org=instance.org,
            instance=instance,
            recipient=recipient,
            purpose=purpose,
            due_at=due,
            actor=request.user,
        )
        instance.status = "issued"
        instance.location = None
        detail = {"loan_id": str(loan.pk), "due_at": due.isoformat()}
        fulfilled = eligible.update(status="fulfilled")
        if selected_reservation:
            if fulfilled != 1:
                raise Conflict("Резерв больше не действует. Обновите данные экземпляра.")
            detail["reservation_id"] = str(reservation_id)
    elif action == "return":
        loan = Loan.objects.filter(instance=instance, returned_at__isnull=True).first()
        if instance.status != "issued" or not loan:
            raise Conflict("Нет открытой выдачи.")
        loan.returned_at = timezone.now()
        loan.save(update_fields=["returned_at"])
        if "needs_service" in data and type(data["needs_service"]) != bool:
            raise ValidationError("needs_service должен быть boolean.")
        instance.status = "service" if data.get("needs_service") else "available"
        if not data.get("location"):
            raise ValidationError("Укажите место хранения при возврате.")
        try:
            instance.location = Taxon.objects.get(
                org=instance.org, kind="location", id=data.get("location"), active=True
            )
        except Taxon.DoesNotExist:
            raise ValidationError("Выбранное место хранения не существует или отключено.")
        if data.get("condition"):
            try:
                instance.condition = Taxon.objects.get(
                    org=instance.org, kind="condition", id=data["condition"], active=True
                )
            except Taxon.DoesNotExist:
                raise ValidationError("Выбранное состояние не существует или отключено.")
        detail = {"loan_id": str(loan.pk), "location": str(instance.location_id)}
    elif action == "move":
        if instance.status not in {"available", "service"}:
            raise Conflict("Перемещение сейчас невозможно.")
        try:
            location = Taxon.objects.get(
                org=instance.org, kind="location", id=data.get("location"), active=True
            )
        except Taxon.DoesNotExist:
            raise ValidationError("Выбранное место хранения не существует или отключено.")
        detail = {
            "from": str(instance.location_id) if instance.location_id else None,
            "to": str(location.pk),
        }
        instance.location = location
    elif action == "service":
        if instance.status not in {"available", "service"}:
            raise Conflict()
        instance.status = "available" if instance.status == "service" else "service"
    elif action == "retire":
        if (
            instance.status == "issued"
            or Reservation.objects.filter(
                instance=instance, status="active", ends_at__gt=timezone.now()
            ).exists()
        ):
            raise Conflict("Закройте выдачу и резервирования.")
        instance.status = "retired"
    elif action == "restore":
        if instance.status != "retired":
            raise Conflict("Вернуть из списания можно только списанный экземпляр.")
        instance.status = "available"
    else:
        raise ValidationError("Неизвестная операция.")
    instance.version += 1
    instance.save()
    op = Operation.objects.create(
        org=instance.org,
        instance=instance,
        kind=action,
        detail=detail,
        actor=request.user,
    )
    result = {
        "operation_id": str(op.pk),
        "status": instance.status,
        "version": instance.version,
    }
    Idempotency.objects.create(
        org=instance.org,
        user=request.user,
        key=key,
        fingerprint=fingerprint,
        result=result,
    )
    audit(
        instance.org,
        request.user,
        "inventory." + action,
        instance,
        {"operation": str(op.pk)},
    )
    return result


@transaction.atomic
def reserve(request, instance, data, user=None):
    instance = Instance.objects.select_for_update().get(pk=instance.pk)
    require(
        request,
        instance.org,
        "inventory.manage",
        instance.item.collection,
        instance.item,
    )
    start = timestamp(data.get("starts_at"), "starts_at")
    end = timestamp(data.get("ends_at"), "ends_at")
    if (
        end <= start
        or start < timezone.now() - timedelta(minutes=1)
    ):
        raise ValidationError("Некорректный интервал резервирования.")
    if instance.status in {"retired", "service"}:
        raise Conflict("Экземпляр недоступен.")
    if Reservation.objects.filter(
        instance=instance, status="active", starts_at__lt=end, ends_at__gt=start
    ).exists():
        raise Conflict("Интервал пересекается с резервированием.")
    if Loan.objects.filter(
        instance=instance, returned_at__isnull=True, due_at__gt=start
    ).exists():
        raise Conflict("Интервал пересекается с выдачей.")
    r = Reservation.objects.create(
        org=instance.org,
        instance=instance,
        user=user or request.user,
        starts_at=start,
        ends_at=end,
    )
    audit(instance.org, request.user, "inventory.reserved", r)
    return r


def validate_merge_pair(request, source, target):
    if source.pk == target.pk or source.org_id != target.org_id:
        raise ValidationError("Недопустимая пара записей.")
    for x in [source, target]:
        require(request, x.org, "catalog.merge", x.collection, x, critical=True)
    if (
        source.collection_id != target.collection_id
        or source.clearance > target.clearance
        or (
            source.embargo_until
            and (
                not target.embargo_until or target.embargo_until < source.embargo_until
            )
        )
    ):
        raise ValidationError(
            "Слияние не должно ослаблять проектную изоляцию, допуск или эмбарго."
        )
    if (
        source.merged_into_id
        or target.merged_into_id
        or source.state == "review"
        or target.state == "review"
    ):
        raise Conflict("Завершите согласование перед слиянием.")


@transaction.atomic
def merge(request, source, target, expected, target_version=None):
    # Sorted lock order avoids A→B / B→A deadlocks.
    list(
        Item.objects.select_for_update()
        .filter(id__in=[source.id, target.id])
        .order_by("id")
    )
    source.refresh_from_db()
    target.refresh_from_db()
    validate_merge_pair(request, source, target)
    version(source, expected)
    if target_version is not None:
        version(target, target_version)
    # Dependent content changed: the surviving master must be reviewed again.
    target.state = "draft"
    target.version += 1
    target.author = request.user
    target.save()
    Revision.objects.create(
        org=target.org,
        item=target,
        number=target.version,
        data=snapshot(target),
        actor=request.user,
        decision="merge",
        note="Перенос связей из " + source.code,
    )
    Instance.objects.filter(item=source).update(item=target)
    Asset.objects.filter(item=source).update(item=target)
    ExternalID.objects.filter(item=source).update(item=target)
    ExternalID.objects.get_or_create(
        org=source.org, source="master-code", key=source.code, defaults={"item": target}
    )
    for link in LookItem.objects.filter(item=source):
        LookItem.objects.get_or_create(
            org=source.org,
            look=link.look,
            item=target,
            defaults={"position": link.position},
        )
        link.delete()
    source.merged_into = target
    source.state = "archived"
    source.version += 1
    source.save()
    Publication.objects.filter(item=source).update(active=False)
    audit(
        source.org,
        request.user,
        "item.merged",
        source,
        {"target": str(target.pk), "source_code": source.code},
    )
    return source
