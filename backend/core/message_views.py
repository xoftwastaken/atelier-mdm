from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q, Subquery
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view, throttle_classes
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

from .models import Conversation, DirectMessage, Organization
from .policy import audit, require
from .views import live, uid


class MessageRate(UserRateThrottle):
    scope = "direct_message"
    rate = "20/min"

    def allow_request(self, request, view):
        return request.method != "POST" or super().allow_request(request, view)


class MessageInput(serializers.Serializer):
    text = serializers.CharField(max_length=2000, trim_whitespace=True)
    client_id = serializers.UUIDField()


def scoped_conversations(request, org_id):
    threads = Conversation.objects.select_related("org", "visitor")
    if org_id:
        org = get_object_or_404(Organization, pk=org_id)
        require(request, org, "messages.manage")
        return threads.filter(org=org), True
    return threads.filter(visitor=request.user), False


def summary(thread, house):
    return {
        "id": thread.pk,
        "organization": thread.org_id,
        "name": (thread.visitor.display_name or thread.visitor.username) if house else thread.org.name,
        "preview": thread.preview,
        "updated_at": thread.updated_at,
        "unread": thread.unread,
        "closed": thread.closed_at is not None,
    }


def message(row):
    return {
        "id": row.pk, "text": row.text, "from_house": row.from_house,
        "created_at": row.created_at,
    }


def append_message(request, thread, house, data):
    thread = Conversation.objects.select_for_update().get(pk=thread.pk)
    key = {"conversation": thread, "sender": request.user, "client_id": data["client_id"]}
    previous = DirectMessage.objects.filter(**key).first()
    if previous:
        if previous.text != data["text"] or previous.from_house != house:
            return Response({"detail": "Сообщение с этим идентификатором уже отправлено."}, status=409)
        return Response({"id": thread.pk, "message": message(previous)})
    if thread.closed_at:
        return Response({"detail": "Диалог закрыт."}, status=409)
    row = DirectMessage.objects.create(**key, text=data["text"], from_house=house)
    Conversation.objects.filter(pk=thread.pk).update(updated_at=row.created_at)
    return Response({"id": thread.pk, "message": message(row)}, status=201)


@never_cache
@api_view(["GET", "POST"])
@throttle_classes([UserRateThrottle, MessageRate])
def inbox(request, org_id=None):
    if request.method == "POST":
        if org_id:
            return Response({"detail": "Откройте существующий диалог, чтобы ответить."}, status=405)
        validator = MessageInput(data=request.data)
        validator.is_valid(raise_exception=True)
        target = uid(request.data.get("organization"))
        org = get_object_or_404(Organization, pk=target)
        with transaction.atomic():
            thread = Conversation.objects.filter(org=org, visitor=request.user).first()
            if not thread:
                if not live().filter(org=org).exists():
                    return Response({"detail": "Этот модный дом пока недоступен для переписки."}, status=404)
                thread, _ = Conversation.objects.get_or_create(org=org, visitor=request.user)
            return append_message(request, thread, False, validator.validated_data)

    threads, house = scoped_conversations(request, org_id)
    read_field = "house_read_at" if house else "visitor_read_at"
    timeline = DirectMessage.objects.filter(conversation=OuterRef("pk"))
    unread = timeline.filter(from_house=not house).filter(
        Q(created_at__gt=F("conversation__" + read_field))
        | Q(**{"conversation__" + read_field + "__isnull": True})
    )
    threads = threads.annotate(
        preview=Subquery(timeline.order_by("-created_at", "-pk").values("text")[:1]),
        unread=Exists(unread),
    ).order_by("-updated_at", "-pk")
    paginator = PageNumberPagination()
    page = paginator.paginate_queryset(threads, request)
    return paginator.get_paginated_response([summary(thread, house) for thread in page])


@never_cache
@api_view(["GET", "POST"])
@throttle_classes([UserRateThrottle, MessageRate])
def conversation(request, pk, org_id=None):
    threads, house = scoped_conversations(request, org_id)
    thread = get_object_or_404(threads, pk=pk)
    if request.method == "POST":
        validator = MessageInput(data=request.data)
        validator.is_valid(raise_exception=True)
        with transaction.atomic():
            return append_message(request, thread, house, validator.validated_data)

    rows = thread.messages.order_by("-created_at", "-pk")
    before = request.query_params.get("before")
    if before:
        anchor = get_object_or_404(rows, pk=uid(before))
        rows = rows.filter(Q(created_at__lt=anchor.created_at) | Q(created_at=anchor.created_at, pk__lt=anchor.pk))
    page = list(rows[:51])
    return Response({
        "messages": [message(row) for row in reversed(page[:50])],
        "before": page[49].pk if len(page) > 50 else None,
        "closed": thread.closed_at is not None,
    })


@never_cache
@api_view(["POST"])
def set_conversation_status(request, org_id, pk):
    threads, _ = scoped_conversations(request, org_id)
    closed = request.data.get("closed")
    if type(closed) is not bool:
        raise ValidationError("Укажите, следует ли закрыть диалог.")
    with transaction.atomic():
        thread = get_object_or_404(threads.select_related(None).select_for_update(), pk=pk)
        if closed != (thread.closed_at is not None):
            thread.closed_at = timezone.now() if closed else None
            thread.save(update_fields=["closed_at"])
            action = "conversation.closed" if closed else "conversation.reopened"
            audit(thread.org, request.user, action, thread)
    return Response({"closed": closed})


@never_cache
@api_view(["POST"])
def mark_read(request, pk, org_id=None):
    threads, house = scoped_conversations(request, org_id)
    thread = get_object_or_404(threads, pk=pk)
    seen = get_object_or_404(thread.messages, pk=uid(request.data.get("message")))
    field = "house_read_at" if house else "visitor_read_at"
    Conversation.objects.filter(pk=thread.pk).filter(
        Q(**{field + "__isnull": True}) | Q(**{field + "__lt": seen.created_at})
    ).update(**{field: seen.created_at})
    return Response(status=204)
