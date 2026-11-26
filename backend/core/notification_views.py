"""Read notifications without widening their catalogue audience."""
from django.db.models import Q
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .models import Notification
from .views import live, uid


def safe_notification_text(text, publication_id, snapshot):
    # Legacy request notices have no source reference with which to recheck access.
    if publication_id is None and text.startswith("Заявка на «"):
        for decision in ("согласована", "отклонена"):
            if text.endswith(" " + decision):
                return "Ваша заявка на изделие " + decision
        return "Решение по вашей заявке на изделие"
    if publication_id is not None:
        for prefix in ("Новая отметка «нравится» на публикации", "Новый комментарий к публикации"):
            if text.startswith(prefix + " «"):
                title = snapshot.get("title", "публикация") if isinstance(snapshot, dict) else "публикация"
                return f"{prefix} «{title}»"
    return text


@api_view(["GET", "POST"])
def notifications(request):
    visible = Notification.objects.filter(user=request.user).filter(
        Q(publication__isnull=True) | Q(publication__in=live())
    )
    if request.method == "POST":
        if request.data.get("all") is True:
            visible.filter(read=False).update(read=True)
        else:
            visible.filter(pk=uid(request.data.get("id"))).update(read=True)
        return Response(status=204)

    unread_count = visible.filter(read=False).count()
    if request.query_params.get("unread") == "1":
        visible = visible.filter(read=False)
    rows = list(visible.order_by("-created_at").values(
        "id", "text", "publication_id", "read", "created_at", "publication__snapshot"
    )[:100])
    for row in rows:
        snapshot = row.pop("publication__snapshot")
        row["text"] = safe_notification_text(row["text"], row["publication_id"], snapshot)
    return Response(rows, headers={"X-Unread-Count": str(unread_count)})
