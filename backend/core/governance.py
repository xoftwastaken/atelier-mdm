"""Permission-aware work queues and actionable master-data readiness."""

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response

from .models import Assignment, Audit, Item, Organization, Revision
from .policy import PERMISSIONS, can_read_revision, member, mfa, visible_items
from .quality import quality_context, quality_issues
from .serializers import ItemSerializer


def _context(request, org, records, membership):
    ids = [record.pk for record in records]
    context = quality_context(org, ids, photo_clearance=membership.clearance)
    context["permissions"] = [
        (assignment.role.collection_id, set(assignment.role.permissions))
        for assignment in Assignment.objects.filter(member=membership, org=org, role__org=org).select_related("role")
    ]
    context["last_workflow"] = {}
    context["last_approval"] = {}
    for revision in Revision.objects.filter(item_id__in=ids, decision__in=["submit", "reject", "approve"]
                                            ).order_by("-created_at", "-id"):
        context["last_workflow"].setdefault(revision.item_id, revision)
        if revision.decision == "approve":
            context["last_approval"].setdefault(revision.item_id, revision)
    publication_ids = [record.publication.pk for record in records if hasattr(record, "publication")]
    context["publication_audits"] = {}
    for event in Audit.objects.filter(org=org, action="publication.updated", object_id__in=[str(pk) for pk in publication_ids]
                                      ).order_by("-created_at", "-id"):
        context["publication_audits"].setdefault(event.object_id, event)
    context["visible_photo_items"] = context["photo_items"]
    try:
        mfa(request)
        context["mfa_ready"] = True
    except PermissionDenied:
        context["mfa_ready"] = False
    return context


def _publication(item, context):
    publication = getattr(item, "publication", None)
    if not publication:
        return {"status": "none", "id": None, "url": None, "scheduled_at": None,
                "needs_update": False, "has_current_draft": False}
    if publication.moderation_hidden:
        status = "hidden"
    elif not publication.active or item.state == "archived":
        status = "withdrawn"
    elif not publication.publisher.is_active:
        status = "unavailable"
    elif ((publication.scheduled_at and publication.scheduled_at > timezone.now())
          or (item.embargo_until and item.embargo_until > timezone.now())):
        status = "scheduled"
    else:
        status = "live"
    event = context["publication_audits"].get(str(publication.pk))
    if event and isinstance(event.detail.get("revision"), int):
        needs_update = event.detail["revision"] != item.approved_revision
    else:
        approval = context["last_approval"].get(item.pk)
        needs_update = bool(approval and approval.created_at > (event.created_at if event else publication.created_at))
    return {"status": status, "id": str(publication.pk),
            "url": f"/catalog/{publication.pk}" if status == "live" else None,
            "scheduled_at": publication.scheduled_at,
            "needs_update": needs_update,
            "has_current_draft": item.state in {"draft", "review"}}


def _payload(request, item, membership, context):
    allowed = set(PERMISSIONS) if membership.is_owner else set().union(*[
        permissions for collection, permissions in context["permissions"]
        if collection is None or collection == item.collection_id
    ])
    writable = not item.merged_into_id
    can_edit = writable and "catalog.edit" in allowed and item.state not in {"review", "archived"}
    can_upload = writable and item.state == "draft" and "assets.edit" in allowed
    can_read_assets = "assets.read" in allowed
    presentation_context = context if can_read_assets else {**context, "photo_items": set()}
    issues = quality_issues(item, final=True, context=presentation_context)
    for issue in issues:
        if issue["field"] == "assets.photo":
            if can_read_assets:
                issue["message"] = "Добавьте доступную вам готовую фотографию или обратитесь к хранителю."
            else:
                issue.update(code="photo_access", message="Проверка фотографии недоступна по вашим правам. Обратитесь к сотруднику с правом просмотра файлов.")
    publication = _publication(item, context)
    can_submit = can_edit and item.state == "draft" and not issues
    can_review = writable and item.state == "review" and "catalog.approve" in allowed
    can_approve = can_review and not issues
    accessible_photo = item.pk in context["visible_photo_items"] and can_read_assets
    can_publish = bool(writable and item.state == "approved" and item.approved_data and not issues
                       and "catalog.publish" in allowed and context["mfa_ready"] and accessible_photo
                       and publication["status"] != "hidden")
    next_action, waiting_reason = "none", None
    if item.merged_into_id:
        waiting_reason = "Запись объединена с эталонной записью."
    elif item.state == "draft":
        if can_edit:
            if any(issue["field"] != "assets.photo" for issue in issues):
                next_action = "complete"
            elif issues and can_upload:
                next_action = "upload"
            elif issues:
                next_action, waiting_reason = "waiting", "Фотографию должен добавить сотрудник с правом загрузки файлов."
            else:
                next_action = "submit"
        elif can_upload and any(issue["field"] == "assets.photo" for issue in issues):
            next_action = "upload"
        else:
            next_action, waiting_reason = "waiting", "Данные заполняет сотрудник с правом редактирования этой коллекции."
    elif item.state == "review":
        if can_review:
            next_action = "review"
        else:
            next_action, waiting_reason = "waiting", "Для утверждения или возврата на доработку нужно право согласования в этой коллекции."
    elif item.state == "approved":
        if publication["status"] == "hidden":
            next_action, waiting_reason = "waiting", "Публикация скрыта модерацией. Повторная публикация не отменяет решение модератора."
        elif publication["status"] in {"live", "scheduled"} and not publication["needs_update"]:
            next_action = "none"
        elif can_publish:
            next_action = "publish"
        else:
            next_action = "waiting"
            if "catalog.publish" not in allowed:
                waiting_reason = "Утверждённую запись публикует сотрудник с правом публикации этой коллекции."
            elif not context["mfa_ready"]:
                waiting_reason = "Для публикации войдите с MFA. Настройка: /accounts/2fa/"
            elif not can_read_assets:
                waiting_reason = "Чтобы выбрать файлы для витрины, нужно право просмотра файлов этой коллекции."
            elif not accessible_photo:
                waiting_reason = "Для публикации нужна доступная вам готовая фотография."
            else:
                waiting_reason = "Перед публикацией нужно устранить замечания к данным."
    last_workflow = context["last_workflow"].get(item.pk)
    last_rejection = None
    if (item.state == "draft" and last_workflow and last_workflow.decision == "reject"
            and can_read_revision(membership, last_workflow.data, timezone.now())):
        last_rejection = {"note": last_workflow.note, "created_at": last_workflow.created_at}
    field_issues = {issue["field"] for issue in issues}
    checks = [
        {"key": "identity", "label": "Код и название", "complete": not bool({"code", "title"} & field_issues), "action": "edit" if can_edit else None},
        {"key": "category", "label": "Категория", "complete": "category" not in field_issues, "action": "edit" if can_edit else None},
    ]
    for definition in context["definitions"]:
        if definition.required or f"data.custom.{definition.key}" in field_issues:
            checks.append({"key": f"custom.{definition.key}", "label": definition.label,
                           "complete": f"data.custom.{definition.key}" not in field_issues,
                           "action": "edit" if can_edit else None})
    checks.append({"key": "photo", "label": "Фотография",
                   "complete": accessible_photo if can_read_assets else None,
                   "status": "restricted" if not can_read_assets else "ready" if accessible_photo else "missing",
                   "message": "Проверка фотографии недоступна по вашим правам." if not can_read_assets else None,
                   "action": "upload" if can_upload else None})
    return {"id": str(item.pk), "version": item.version, "state": item.state,
            "checks": checks, "issues": issues, "missing_count": len(issues),
            "can_edit": can_edit, "can_upload": can_upload, "can_read_assets": can_read_assets, "can_submit": can_submit,
            "can_approve": can_approve, "can_review": can_review, "can_publish": can_publish,
            "next_action": next_action, "waiting_reason": waiting_reason,
            "last_rejection": last_rejection, "publication": publication}


def _records(request, org):
    return visible_items(request, org, Item.objects.filter(org=org).select_related(
        "collection", "publication__publisher")).order_by("-created_at", "-id")


@api_view(["GET"])
def readiness(request, org_id, pk):
    org = get_object_or_404(Organization, pk=org_id)
    membership = member(request.user, org)
    record = get_object_or_404(_records(request, org), pk=pk)
    return Response(_payload(request, record, membership, _context(request, org, [record], membership)))


@api_view(["GET"])
def workbench(request, org_id):
    org = get_object_or_404(Organization, pk=org_id)
    membership = member(request.user, org)
    queue = request.query_params.get("queue", "all")
    if queue not in {"all", "prepare", "review", "publish", "waiting"}:
        raise ValidationError({"queue": "Выберите prepare, review, publish или waiting."})
    records = list(_records(request, org))
    context = _context(request, org, records, membership)
    counts = {"prepare": 0, "review": 0, "publish": 0, "waiting": 0}
    summary = {"total": len(records), "draft": 0, "review": 0, "approved": 0, "archived": 0}
    tasks = []
    query = request.query_params.get("q", "").strip().casefold()
    for record in records:
        if record.state in summary:
            summary[record.state] += 1
        payload = _payload(request, record, membership, context)
        kind = {"complete": "prepare", "upload": "prepare", "submit": "prepare",
                "review": "review", "publish": "publish", "waiting": "waiting"}.get(payload["next_action"])
        if not kind:
            continue
        counts[kind] += 1
        if queue == "all" and kind == "waiting":
            continue
        if queue not in {"all", kind}:
            continue
        if query and query not in f"{record.title} {record.code} {record.collection.title}".casefold():
            continue
        tasks.append({"record": record, "payload": payload, "kind": kind})
    paginator = PageNumberPagination()
    page = paginator.paginate_queryset(tasks, request)
    results = []
    for task in page:
        record, payload = task["record"], task["payload"]
        reason = payload["waiting_reason"] or "; ".join(issue["message"] for issue in payload["issues"])
        if not reason:
            reason = {"submit": "Данные и фото готовы. Отправьте запись на проверку.",
                      "review": "Проверьте данные и утвердите ревизию либо верните её с причиной.",
                      "publish": "Данные утверждены. Запись готова к публикации."}.get(payload["next_action"], "")
        results.append({**ItemSerializer(record).data, "collection_title": record.collection.title,
                        "kind": task["kind"], "reason": reason, "next_action": payload["next_action"],
                        "missing_count": payload["missing_count"], "publication": payload["publication"],
                        "last_rejection": payload["last_rejection"]})
    response = paginator.get_paginated_response(results)
    response.data.update({"counts": counts, "summary": summary})
    return response
