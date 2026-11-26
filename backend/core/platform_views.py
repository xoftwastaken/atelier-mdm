"""Platform operations are distinct from organization roles. No tenant bypass."""

import io

from django.core.exceptions import ValidationError as DjangoValidationError
from django.contrib.sessions.models import Session
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Q, Count
from django.shortcuts import get_object_or_404
from django.http import FileResponse, Http404
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied, ValidationError
from .models import (
    User,
    Publication,
    Comment,
    Report,
    PublicationReport,
    PlatformEvent,
    Application,
    AssetVersion,
)
from .policy import mfa
from .views import uid, text, live

CAPABILITIES = ["moderate_platform", "manage_platform_users", "review_organizations"]


def guard(request, capability=None):
    allowed = request.user.is_authenticated and request.user.is_active
    allowed = allowed and (
        request.user.has_perm("core." + capability)
        if capability
        else any(request.user.has_perm("core." + p) for p in CAPABILITIES)
    )
    if not allowed:
        raise PermissionDenied("Недостаточно прав для управления платформой.")
    mfa(request)


def page(request, qs, serialize):
    try:
        n = max(1, min(10000, int(request.query_params.get("page", 1))))
    except (TypeError, ValueError):
        raise ValidationError("Некорректная страница.")
    return Response(
        {
            "count": qs.count(),
            "results": [serialize(x) for x in qs[(n - 1) * 24 : n * 24]],
        }
    )


@api_view(["GET", "PATCH"])
def profile(request):
    u = request.user
    if request.method == "PATCH":
        allowed = {"display_name", "bio", "website"}
        if set(request.data) - allowed:
            raise ValidationError(
                "Здесь можно изменить только имя, описание и сайт. Email и пароль изменяются в разделе безопасности."
            )
        for key, limit in [("display_name", 100), ("bio", 1000), ("website", 300)]:
            if key in request.data:
                v = request.data[key]
                if not isinstance(v, str) or len(v) > limit:
                    raise ValidationError(
                        {key: f"Используйте текст до {limit} символов."}
                    )
                if key == "website" and v and not v.startswith(("https://", "http://")):
                    raise ValidationError(
                        {key: "Укажите полный адрес с https:// или http://."}
                    )
                setattr(u, key, v.strip())
        try:
            u.full_clean(exclude=["password"])
        except DjangoValidationError as e:
            raise ValidationError(e.message_dict)
        u.save(update_fields=["display_name", "bio", "website"])
    return Response(
        {
            "id": u.pk,
            "username": u.username,
            "display_name": u.display_name,
            "bio": u.bio,
            "website": u.website,
            "email": u.email,
            "avatar_url": f"/api/avatars/{u.pk}/" if u.avatar else None,
        }
    )


def avatar_url(user) -> str | None:
    return f"/api/avatars/{user.pk}/" if getattr(user, "avatar", None) else None


def _process_avatar(data: bytes) -> ContentFile:
    """Пайплайн перенесён из AuthFlow: проверка до чтения, лимит пикселей,
    EXIF-поворот, сплющивание альфы, ресайз 512x512, JPEG."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    if len(data) > 5 * 1024 * 1024:
        raise ValidationError("Файл больше 5 МБ.")
    try:
        img = Image.open(io.BytesIO(data))
        img.verify()
        img = Image.open(io.BytesIO(data))
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ValidationError("Не удалось прочитать изображение.")
    if img.width * img.height > 24_000_000:
        raise ValidationError("Изображение слишком большого разрешения.")
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.split()[-1])
        img = bg
    elif img.mode != "RGB":
        img = img.convert("RGB")
    img = ImageOps.fit(img, (512, 512), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=90)
    out.seek(0)
    return ContentFile(out.read())


def _drop_avatar_file(user):
    a = user.avatar
    if not a:
        return
    name = a.name or ""
    if name and not name.startswith("avatars/"):
        raise ValidationError("Некорректный путь аватара.")
    a.delete(save=False)


@api_view(["POST", "DELETE"])
def profile_avatar(request):
    u = request.user
    if not u.is_authenticated:
        raise PermissionDenied()
    if request.method == "DELETE":
        _drop_avatar_file(u)
        u.save(update_fields=["avatar"])
        return Response({"avatar_url": None})
    f = request.FILES.get("file")
    if not f:
        raise ValidationError("Файл не передан.")
    if f.size and f.size > 5 * 1024 * 1024:
        raise ValidationError("Файл больше 5 МБ.")
    if (f.content_type or "").lower() not in (
        "image/jpeg",
        "image/png",
        "image/webp",
    ):
        raise ValidationError("Поддерживаются JPEG, PNG и WebP.")
    content = _process_avatar(f.read())
    _drop_avatar_file(u)
    u.avatar.save("avatar.jpg", content, save=True)
    return Response({"avatar_url": avatar_url(u)}, status=201)


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def avatar_public(request, user_id):
    u = get_object_or_404(User, pk=user_id, avatar__isnull=False, is_active=True)
    a = u.avatar
    try:
        fh = a.open("rb")
    except (OSError, ValueError):
        raise Http404()
    return FileResponse(fh, content_type="image/jpeg")


@api_view(["POST"])
def publication_report(request, pk):
    p = get_object_or_404(live(), pk=pk)
    PublicationReport.objects.get_or_create(
        publication=p,
        user=request.user,
        defaults={"reason": text(request.data, "reason", 1000)},
    )
    return Response({"detail": "Жалоба передана модераторам."}, status=201)


@api_view(["GET"])
def overview(request):
    guard(request)
    return Response(
        {
            "publications": Publication.objects.filter(active=True).count(),
            "publication_reports": PublicationReport.objects.filter(
                resolved=False
            ).count(),
            "comment_reports": Report.objects.filter(resolved=False).count(),
            "applications": Application.objects.filter(status="pending").count(),
            "blocked_users": User.objects.filter(is_active=False).count(),
        }
    )


@api_view(["GET"])
def publications(request):
    guard(request, "moderate_platform")
    qs = (
        Publication.objects.select_related("org", "publisher")
        .annotate(
            report_count=Count(
                "publicationreport", filter=Q(publicationreport__resolved=False)
            )
        )
        .order_by("-created_at")
    )
    status = request.query_params.get("status")
    if status == "reported":
        qs = qs.filter(report_count__gt=0)
    if status == "hidden":
        qs = qs.filter(moderation_hidden=True)
    q = request.query_params.get("q", "")[:100]
    if q:
        qs = qs.filter(Q(snapshot__title__icontains=q) | Q(org__name__icontains=q))

    def render(p):
        photo = p.assets.filter(asset__kind="photo", state="ready").first()
        return {
            "id": str(p.pk),
            "title": p.snapshot.get("title", "Без названия"),
            "organization": p.org.name,
            "publisher": p.publisher.username,
            "hidden": p.moderation_hidden,
            "active": p.active,
            "reason": p.moderation_reason,
            "reports": p.report_count,
            "report_reasons": list(
                PublicationReport.objects.filter(
                    publication=p, resolved=False
                ).values_list("reason", flat=True)[:10]
            ),
            "photos": [
                f"/api/platform/files/{v.pk}/"
                for v in p.assets.filter(asset__kind="photo", state="ready")
            ],
            "photo": f"/api/platform/files/{photo.pk}/" if photo else None,
        }

    return page(request, qs, render)


@api_view(["GET"])
def comments(request):
    guard(request, "moderate_platform")
    qs = (
        Comment.objects.select_related("user", "publication")
        .annotate(report_count=Count("report", filter=Q(report__resolved=False)))
        .order_by("-created_at")
    )
    status = request.query_params.get("status")
    if status == "reported":
        qs = qs.filter(report_count__gt=0)
    if status == "hidden":
        qs = qs.filter(moderation_hidden=True)
    q = request.query_params.get("q", "")[:100]
    if q:
        qs = qs.filter(Q(text__icontains=q) | Q(user__username__icontains=q))
    return page(
        request,
        qs,
        lambda c: {
            "id": str(c.pk),
            "text": c.text,
            "author": c.user.username,
            "hidden": c.moderation_hidden,
            "deleted": c.hidden,
            "publication": str(c.publication_id),
            "reports": c.report_count,
            "report_reasons": list(
                Report.objects.filter(comment=c, resolved=False).values_list(
                    "reason", flat=True
                )[:10]
            ),
        },
    )


@api_view(["POST"])
@transaction.atomic
def content_action(request, kind, pk):
    guard(request, "moderate_platform")
    if kind not in ["publications", "comments"]:
        raise ValidationError("Неизвестный тип материала.")
    action = request.data.get("action")
    if action not in ["hide", "restore", "dismiss"]:
        raise ValidationError("Выберите скрытие, восстановление или отклонение жалобы.")
    reason = text(request.data, "reason", 1000)
    model, report = (
        (Publication, PublicationReport)
        if kind == "publications"
        else (Comment, Report)
    )
    obj = get_object_or_404(model.objects.select_for_update(), pk=pk)
    if action != "dismiss":
        obj.moderation_hidden = action == "hide"
        if kind == "publications":
            obj.moderation_reason = reason
        obj.save()
    report.objects.filter(
        **{"publication" if kind == "publications" else "comment": obj}
    ).update(resolved=True)
    PlatformEvent.objects.create(
        actor=request.user, action=f"{kind}.{action}", target_id=str(pk), reason=reason
    )
    return Response(status=204)


@api_view(["GET"])
def users(request):
    guard(request, "manage_platform_users")
    qs = User.objects.order_by("-date_joined")
    if request.query_params.get("status") == "blocked":
        qs = qs.filter(is_active=False)
    q = request.query_params.get("q", "")[:100]
    if q:
        qs = qs.filter(Q(username__icontains=q) | Q(email__icontains=q))
    return page(
        request,
        qs,
        lambda u: {
            "id": u.pk,
            "name": u.display_name or u.username,
            "username": u.username,
            "email": u.email,
            "active": u.is_active,
            "protected": u.is_staff or u.is_superuser or u.pk == request.user.pk,
        },
    )


@api_view(["POST"])
@transaction.atomic
def user_action(request, pk):
    guard(request, "manage_platform_users")
    u = get_object_or_404(User.objects.select_for_update(), pk=pk)
    if u.pk == request.user.pk or u.is_staff or u.is_superuser:
        raise PermissionDenied(
            "Сотрудников платформы и свой аккаунт нельзя блокировать через эту панель."
        )
    action = request.data.get("action")
    if action not in ["ban", "unban"]:
        raise ValidationError("Неизвестное действие.")
    reason = text(request.data, "reason", 1000)
    u.is_active = action == "unban"
    u.save(update_fields=["is_active"])
    if action == "ban":
        from allauth.usersessions.models import UserSession

        keys = list(
            UserSession.objects.filter(user=u).values_list("session_key", flat=True)
        )
        Session.objects.filter(session_key__in=keys).delete()
        UserSession.objects.filter(user=u).delete()
        Publication.objects.filter(publisher=u).update(
            moderation_hidden=True,
            moderation_reason="Блокировка автора: " + reason[:900],
        )
        Comment.objects.filter(user=u).update(moderation_hidden=True)
    PlatformEvent.objects.create(
        actor=request.user, action="user." + action, target_id=str(u.pk), reason=reason
    )
    return Response(status=204)


@api_view(["GET"])
def events(request):
    guard(request)
    return page(
        request,
        PlatformEvent.objects.select_related("actor").order_by("-created_at"),
        lambda e: {
            "id": str(e.pk),
            "actor": e.actor.username,
            "action": e.action,
            "target": e.target_id,
            "reason": e.reason,
            "created_at": e.created_at,
        },
    )


@api_view(["GET"])
def preview(request, pk):
    guard(request, "moderate_platform")
    v = get_object_or_404(
        AssetVersion,
        pk=pk,
        state="ready",
        asset__kind="photo",
        publication__isnull=False,
    )
    r = FileResponse(v.file.open("rb"), content_type=v.mime)
    r["Cache-Control"] = "private, no-store"
    r["X-Content-Type-Options"] = "nosniff"
    r["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return r
