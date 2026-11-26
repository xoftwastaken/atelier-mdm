"""Exercise row locking on committed fixtures and independent PostgreSQL sessions."""

from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from threading import Barrier
import time

import pytest
from django.db import close_old_connections, connection, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from core.models import Collection, Instance, Item, Loan, Membership, Operation, Organization, Reservation, User


pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(connection.vendor != "postgresql", reason="Requires PostgreSQL row locks"),
]


@pytest.fixture
def inventory(settings):
    settings.REQUIRE_MFA = False
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}}
    owner = User.objects.create_user(username="concurrent-owner", email="concurrent@example.test")
    org = Organization.objects.create(name="Concurrent inventory")
    Membership.objects.create(org=org, user=owner, is_owner=True, clearance=2)
    collection = Collection.objects.create(org=org, title="Collection")
    item = Item.objects.create(org=org, collection=collection, code="LOCK-1", title="Master", author=owner, state="approved", approved_revision=1)
    instance = Instance.objects.create(org=org, item=item, inventory_no="LOCK-INV")
    return owner, org, instance


def locked_parallel_requests(instance, operation):
    """Queue both real database sessions behind a held row lock before racing."""
    ready = Queue()
    start = Barrier(3)

    def worker(index):
        close_old_connections()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '10s'")
                cursor.execute("SELECT pg_backend_pid()")
                ready.put(cursor.fetchone()[0])
            start.wait(timeout=5)
            return operation(index)
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        with transaction.atomic():
            Instance.objects.select_for_update().get(pk=instance.pk)
            futures = [pool.submit(worker, index) for index in range(2)]
            backend_ids = [ready.get(timeout=5) for _ in range(2)]
            start.wait(timeout=5)
            deadline = time.monotonic() + 5
            waiting = 0
            while time.monotonic() < deadline:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_stat_clear_snapshot()")
                    cursor.execute("SELECT count(*) FROM pg_stat_activity WHERE pid = ANY(%s) AND wait_event_type = 'Lock'", [backend_ids])
                    waiting = cursor.fetchone()[0]
                if waiting == 2:
                    break
                time.sleep(0.02)
            assert waiting == 2, "Both requests must reach PostgreSQL's row lock before it is released"
        return [future.result(timeout=10) for future in futures]


def test_parallel_issue_creates_one_open_loan(inventory):
    owner, org, instance = inventory
    data = {"version": 1, "recipient": "Recipient", "purpose": "Shoot", "due_at": (timezone.now() + timezone.timedelta(days=1)).isoformat()}

    def issue(index):
        client = APIClient()
        client.force_authenticate(user=owner)
        response = client.post(f"/api/orgs/{org.pk}/instances/{instance.pk}/operations/issue/", data, format="json", HTTP_IDEMPOTENCY_KEY=f"parallel-{index}")
        return response.status_code

    assert sorted(locked_parallel_requests(instance, issue)) == [200, 409]
    instance.refresh_from_db()
    assert instance.status == "issued"
    assert instance.version == 2
    assert Loan.objects.filter(instance=instance, returned_at__isnull=True).count() == 1
    assert Operation.objects.filter(instance=instance, kind="issue").count() == 1


def test_parallel_overlapping_reservations_create_one_reservation(inventory):
    owner, org, instance = inventory
    start = timezone.now() + timezone.timedelta(days=1)
    data = {"starts_at": start.isoformat(), "ends_at": (start + timezone.timedelta(hours=2)).isoformat()}

    def reserve(index):
        client = APIClient()
        client.force_authenticate(user=owner)
        response = client.post(f"/api/orgs/{org.pk}/instances/{instance.pk}/reserve/", data, format="json")
        return response.status_code

    assert sorted(locked_parallel_requests(instance, reserve)) == [201, 409]
    assert Reservation.objects.filter(instance=instance, status="active").count() == 1
