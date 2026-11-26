"""Notification updates must retain the same audience as the public catalogue."""
from datetime import timedelta
import uuid

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.models import Collection, Item, Notification, Organization, Publication, User


pytestmark = pytest.mark.django_db


@pytest.fixture
def notifications_env(settings):
    settings.CACHES = {
        "default": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}
    }
    user = User.objects.create_user(username="notification-reader")
    other = User.objects.create_user(username="other-notification-reader")
    publisher = User.objects.create_user(username="notification-publisher")
    org = Organization.objects.create(name="Notification studio")
    collection = Collection.objects.create(org=org, title="Public collection")
    client = APIClient()
    client.force_login(user)

    def notice(*, recipient=None, read=False, publication=False, **visibility):
        published = None
        if publication:
            item = Item.objects.create(
                org=org, collection=collection, code=str(uuid.uuid4()),
                title="Published model", author=publisher,
                state=visibility.pop("state", "approved"),
                embargo_until=visibility.pop("embargo_until", None),
            )
            published = Publication.objects.create(
                org=org, item=item, publisher=publisher, snapshot={"title": "Model"},
                active=True, **visibility,
            )
        return Notification.objects.create(
            user=recipient or user, text="Collection update", read=read,
            publication=published,
        )

    return client, user, other, publisher, notice


def test_unread_filter_excludes_read_and_other_users_notifications(notifications_env):
    client, user, other, publisher, notice = notifications_env
    unread = notice()
    notice(read=True)
    notice(recipient=other)

    response = client.get("/api/notifications/?unread=1")

    assert response.status_code == 200
    assert [row["id"] for row in response.json()] == [str(unread.pk)]
    assert response.json()[0]["read"] is False
    assert response["X-Unread-Count"] == "1"


def test_all_read_updates_only_current_users_visible_notifications(notifications_env):
    client, user, other, publisher, notice = notifications_env
    visible = notice(publication=True)
    account_notice = notice()
    already_read = notice(read=True)
    hidden = notice(publication=True, moderation_hidden=True)
    somebody_elses = notice(recipient=other)

    response = client.post("/api/notifications/", {"all": True}, format="json")

    assert response.status_code == 204
    for record in (visible, account_notice, already_read):
        record.refresh_from_db()
        assert record.read is True
    for record in (hidden, somebody_elses):
        record.refresh_from_db()
        assert record.read is False
    assert client.get("/api/notifications/?unread=1").json() == []


@pytest.mark.parametrize("visibility", [
    {"moderation_hidden": True},
    {"scheduled_at": "future"},
    {"embargo_until": "future"},
    {"state": "archived"},
])
def test_hidden_publications_are_neither_listed_nor_marked_read(notifications_env, visibility):
    client, user, other, publisher, notice = notifications_env
    visibility = {
        key: timezone.now() + timedelta(days=1) if value == "future" else value
        for key, value in visibility.items()
    }
    hidden = notice(publication=True, **visibility)
    visible = notice(publication=True)

    assert [row["id"] for row in client.get("/api/notifications/").json()] == [str(visible.pk)]
    assert client.post("/api/notifications/", {"all": True}, format="json").status_code == 204
    hidden.refresh_from_db()
    assert hidden.read is False


@pytest.mark.parametrize("inactive", ["publication", "publisher"])
def test_inactive_publication_or_publisher_is_not_visible(notifications_env, inactive):
    client, user, other, publisher, notice = notifications_env
    hidden = notice(publication=True)
    if inactive == "publication":
        hidden.publication.active = False
        hidden.publication.save(update_fields=["active"])
    else:
        publisher.is_active = False
        publisher.save(update_fields=["is_active"])

    assert client.get("/api/notifications/").json() == []
    assert client.post("/api/notifications/", {"all": True}, format="json").status_code == 204
    hidden.refresh_from_db()
    assert hidden.read is False


def test_individual_read_retains_ownership_and_visibility_guards(notifications_env):
    client, user, other, publisher, notice = notifications_env
    own = notice()
    hidden = notice(publication=True, moderation_hidden=True)
    somebody_elses = notice(recipient=other)

    for record in (own, hidden, somebody_elses):
        response = client.post("/api/notifications/", {"id": str(record.pk)}, format="json")
        assert response.status_code == 204
    own.refresh_from_db()
    assert own.read is True
    for record in (hidden, somebody_elses):
        record.refresh_from_db()
        assert record.read is False


@pytest.mark.parametrize("payload", [{}, {"id": "bad-id"}, {"all": "true"}, {"all": False}])
def test_invalid_mark_request_cannot_accidentally_mark_everything(notifications_env, payload):
    client, user, other, publisher, notice = notifications_env
    own = notice()

    assert client.post("/api/notifications/", payload, format="json").status_code == 400
    own.refresh_from_db()
    assert own.read is False


def test_unread_filter_is_applied_before_the_hundred_row_limit(notifications_env):
    client, user, other, publisher, notice = notifications_env
    oldest_unread = notice()
    Notification.objects.bulk_create([
        Notification(user=user, text="Already read", read=True) for _ in range(100)
    ])

    assert len(client.get("/api/notifications/").json()) == 100
    assert client.get("/api/notifications/")["X-Unread-Count"] == "1"
    assert [row["id"] for row in client.get("/api/notifications/?unread=1").json()] == [str(oldest_unread.pk)]


def test_unread_count_includes_visible_rows_beyond_the_response_limit(notifications_env):
    client, user, other, publisher, notice = notifications_env
    Notification.objects.bulk_create([
        Notification(user=user, text="Unread update") for _ in range(105)
    ])
    notice(publication=True, moderation_hidden=True)
    notice(recipient=other)

    response = client.get("/api/notifications/?unread=1")

    assert len(response.json()) == 100
    assert response["X-Unread-Count"] == "105"
    assert client.post("/api/notifications/", {"all": True}, format="json").status_code == 204
    assert Notification.objects.filter(user=user, publication__isnull=True, read=False).count() == 0
    assert client.get("/api/notifications/")["X-Unread-Count"] == "0"


def test_anonymous_requests_cannot_read_or_change_notifications(notifications_env):
    client, user, other, publisher, notice = notifications_env
    own = notice()
    anonymous = APIClient()

    assert anonymous.get("/api/notifications/").status_code == 403
    assert anonymous.post("/api/notifications/", {"all": True}, format="json").status_code == 403
    own.refresh_from_db()
    assert own.read is False
