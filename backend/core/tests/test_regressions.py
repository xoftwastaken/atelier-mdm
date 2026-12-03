import csv
import io
import re
from types import SimpleNamespace

import pytest
from PIL import Image
from django.utils import timezone
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from core.models import (
    Asset, AssetVersion, Assignment, Audit, Capsule, Collection, Instance,
    FieldDefinition, Item, ItemRequest, Loan, Look, LookItem, Membership, Organization,
    Notification, Operation, Publication, PublicationReport, Reservation, Revision, Role, Taxon, User,
)
from core.tasks import expire_reservations

pytestmark = pytest.mark.django_db


@pytest.fixture
def mdm(settings, tmp_path):
    settings.REQUIRE_MFA = False
    settings.AV_REQUIRED = False
    settings.MEDIA_ROOT = str(tmp_path)
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}}
    owner = User.objects.create_user(username="owner", email="owner@example.test")
    reviewer = User.objects.create_user(username="reviewer", email="reviewer@example.test")
    reader = User.objects.create_user(username="reader", email="reader@example.test")
    org = Organization.objects.create(name="Studio")
    Membership.objects.create(org=org, user=owner, is_owner=True, clearance=2)
    Membership.objects.create(org=org, user=reviewer, is_owner=True, clearance=2)
    membership = Membership.objects.create(org=org, user=reader, clearance=0)
    collection = Collection.objects.create(org=org, title="Collection")
    other_collection = Collection.objects.create(org=org, title="Other")
    category = Taxon.objects.create(org=org, kind="category", name="Category")
    item = Item.objects.create(
        org=org, collection=collection, category=category, code="MD-1",
        title="Master", author=owner, clearance=0,
    )
    client = APIClient()
    client.force_login(reader)
    return SimpleNamespace(**locals())


def url(mdm, tail):
    return f"/api/orgs/{mdm.org.pk}/{tail}/"


def grant(mdm, permissions, collection=None):
    role = Role.objects.create(org=mdm.org, name="Role", permissions=permissions, collection=collection)
    return Assignment.objects.create(org=mdm.org, member=mdm.membership, role=role)


def interval():
    start = timezone.now() + timezone.timedelta(days=2)
    return start, start + timezone.timedelta(hours=2)


def upload_photo(mdm, user):
    mdm.client.force_login(user)
    photo = io.BytesIO()
    Image.new("RGB", (30, 30), "blue").save(photo, "PNG")
    photo.name = "photo.png"
    photo.seek(0)
    response = mdm.client.post(url(mdm, f"items/{mdm.item.pk}/assets"), {"kind": "photo", "file": photo}, format="multipart")
    assert response.status_code == 201, response.content
    return response.json()["id"]


@pytest.mark.parametrize(("field", "value"), [("recipient", None), ("purpose", 42)])
def test_issue_rejects_non_text_without_changing_stock(mdm, field, value):
    mdm.client.force_login(mdm.owner)
    mdm.item.approved_revision = 1
    mdm.item.save(update_fields=["approved_revision"])
    instance = Instance.objects.create(org=mdm.org, item=mdm.item, inventory_no="ISSUE-QA")
    due, _ = interval()
    payload = {"version": 1, "recipient": "Хранитель", "purpose": "Примерка", "due_at": due.isoformat()}
    payload[field] = value
    response = mdm.client.post(
        url(mdm, f"instances/{instance.pk}/operations/issue"), payload,
        format="json", HTTP_IDEMPOTENCY_KEY="invalid-field",
    )
    assert response.status_code == 400
    instance.refresh_from_db()
    assert (instance.status, instance.version) == ("available", 1)
    assert not Loan.objects.filter(instance=instance).exists()
    assert not Operation.objects.filter(instance=instance).exists()


def test_inventory_move_service_retire_and_restore(mdm):
    mdm.client.force_login(mdm.owner)
    location = Taxon.objects.create(org=mdm.org, kind="location", name="Стеллаж № 2")
    instance = Instance.objects.create(org=mdm.org, item=mdm.item, inventory_no="MOVEMENT-QA")
    operations = [
        ("move", {"location": str(location.pk)}, "available"),
        ("service", {}, "service"),
        ("service", {}, "available"),
        ("retire", {}, "retired"),
        ("restore", {}, "available"),
    ]
    for version, (action, data, status) in enumerate(operations, 1):
        response = mdm.client.post(
            url(mdm, f"instances/{instance.pk}/operations/{action}"),
            {"version": version, **data}, format="json", HTTP_IDEMPOTENCY_KEY=f"movement-{version}",
        )
        assert response.status_code == 200, response.content
        instance.refresh_from_db()
        assert (instance.status, instance.version, instance.location_id) == (status, version + 1, location.pk)
    assert Operation.objects.filter(instance=instance).count() == len(operations)


def test_inventory_export_matches_filters_and_collection_permissions(mdm):
    endpoint = url(mdm, "instances/export")
    grant(mdm, ["inventory.read"])
    assert mdm.client.get(endpoint).status_code == 404
    role = Role.objects.create(org=mdm.org, name="Stockkeeper", collection=mdm.collection,
                               permissions=["inventory.manage"])
    Assignment.objects.create(org=mdm.org, member=mdm.membership, role=role)
    hidden = Item.objects.create(org=mdm.org, collection=mdm.other_collection, code="HIDDEN",
                                 title="Master", author=mdm.owner, clearance=0)
    restricted = Item.objects.create(org=mdm.org, collection=mdm.collection, code="SECRET",
                                     title="Master", author=mdm.owner, clearance=2)
    for item, number, status in [
        (mdm.item, "QA-1", "available"), (mdm.item, "QA-2", "issued"),
        (hidden, "QA-3", "available"), (restricted, "QA-4", "available"),
        (mdm.item, "OTHER", "available"),
    ]:
        Instance.objects.create(org=mdm.org, item=item, inventory_no=number, status=status)
    response = mdm.client.get(endpoint, {"q": "QA-", "status": "available"})
    assert response.status_code == 200
    assert response.headers["Content-Disposition"] == "attachment; filename=inventory.csv"
    records = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"), newline="")))
    assert [(row["Инвентарный номер"], row["Статус"]) for row in records] == [("QA-1", "Доступно")]
    assert Audit.objects.filter(org=mdm.org, action="inventory.exported").exists()


def test_catalog_export_and_manual_source_link(mdm):
    assert mdm.client.get(url(mdm, "export")).status_code == 404
    mdm.client.force_login(mdm.owner)
    source_url = url(mdm, f"items/{mdm.item.pk}/sources")
    link = {"source": "Склад", "key": "legacy-item-01"}
    assert mdm.client.post(source_url, link, format="json").status_code == 201
    assert mdm.client.post(source_url, link, format="json").status_code == 409
    assert [row["key"] for row in mdm.client.get(source_url).json()] == [link["key"]]
    mdm.item.title = "=1+1"
    mdm.item.save(update_fields=["title"])
    export = mdm.client.get(url(mdm, "export"))
    assert export.status_code == 200
    assert export.headers["Content-Disposition"] == "attachment; filename=catalog.csv"
    rows = list(csv.DictReader(io.StringIO(export.content.decode("utf-8-sig"), newline="")))
    assert [(row["code"], row["title"]) for row in rows] == [(mdm.item.code, "'=1+1")]
    assert Audit.objects.filter(org=mdm.org, action="catalog.exported").exists()


def test_avatar_upload_preview_validation_and_removal(mdm):
    mdm.client.force_login(mdm.owner)
    content = io.BytesIO()
    Image.new("RGBA", (30, 40), (0, 100, 255, 170)).save(content, "PNG")
    upload = SimpleUploadedFile("avatar.png", content.getvalue(), content_type="image/png")
    response = mdm.client.post("/api/profile/avatar/", {"file": upload}, format="multipart")
    assert response.status_code == 201, response.content
    public_url = response.json()["avatar_url"]
    public = APIClient()
    served = public.get(public_url)
    assert served.status_code == 200
    with Image.open(io.BytesIO(b"".join(served.streaming_content))) as result:
        assert (result.format, result.size) == ("JPEG", (512, 512))
    invalid = SimpleUploadedFile("invalid.png", b"not an image", content_type="image/png")
    assert mdm.client.post("/api/profile/avatar/", {"file": invalid}, format="multipart").status_code == 400
    assert public.get(public_url).status_code == 200
    assert mdm.client.delete("/api/profile/avatar/").status_code == 200
    assert public.get(public_url).status_code == 404


def test_expiration_only_closes_active_elapsed_reservations(mdm):
    instance = Instance.objects.create(org=mdm.org, item=mdm.item, inventory_no="EXPIRY-QA")
    now = timezone.now()
    past = {"starts_at": now - timezone.timedelta(days=2), "ends_at": now - timezone.timedelta(days=1)}
    future = {"starts_at": now + timezone.timedelta(days=1), "ends_at": now + timezone.timedelta(days=2)}
    for status, dates in [("active", past), ("active", future), ("cancelled", past)]:
        Reservation.objects.create(org=mdm.org, instance=instance, user=mdm.owner, status=status, **dates)
    assert expire_reservations.run() == 1
    assert set(Reservation.objects.filter(instance=instance).values_list("status", flat=True)) == {
        "expired", "active", "cancelled",
    }


def test_scheduled_publication_appears_at_its_date(mdm):
    photo_id = upload_photo(mdm, mdm.owner)
    item_url = f"items/{mdm.item.pk}"
    for action, version in (("submit", 1), ("approve", 2)):
        response = mdm.client.post(url(mdm, f"{item_url}/workflow/{action}"),
                                   {"version": version}, format="json")
        assert response.status_code == 200, response.content

    start, _ = interval()
    response = mdm.client.post(url(mdm, f"{item_url}/publish"), {
        "version": 3, "assets": [photo_id], "scheduled_at": start.isoformat(),
    }, format="json")
    assert response.status_code == 200, response.content
    publication = Publication.objects.get(item=mdm.item)
    assert publication.scheduled_at == start
    public = APIClient()
    path = f"/api/public/catalog/{publication.pk}/"
    assert public.get(path).status_code == 404
    Publication.objects.filter(pk=publication.pk).update(scheduled_at=timezone.now() - timezone.timedelta(seconds=1))
    assert public.get(path).status_code == 200


@pytest.mark.parametrize("role,catalog,inventory,audit_log,moderation", [
    ("Дизайнер", True, False, False, False),
    ("Хранитель", True, True, False, False),
    ("Согласующий", True, False, False, False),
    ("Публикатор", True, False, False, False),
    ("Координатор", True, True, False, False),
    ("Аудитор", True, False, True, False),
    ("Модератор", False, False, False, True),
])
def test_presets_expose_only_relevant_organization_data(mdm, role, catalog, inventory, audit_log, moderation):
    from core.views import seed_roles

    seed_roles(mdm.org)
    Assignment.objects.create(org=mdm.org, member=mdm.membership, role=Role.objects.get(org=mdm.org, name=role))
    instance = Instance.objects.create(org=mdm.org, item=mdm.item, inventory_no="PRESET-1")
    upload_photo(mdm, mdm.owner)
    mdm.client.force_login(mdm.reader)

    for path, allowed in [
        (f"items/{mdm.item.pk}", catalog),
        (f"instances/{instance.pk}", inventory),
        ("audit", audit_log),
        ("moderation", moderation),
    ]:
        assert mdm.client.get(url(mdm, path)).status_code == (200 if allowed else 404)
    assert mdm.client.get(url(mdm, f"items/{mdm.item.pk}/assets")).status_code == (
        200 if role in {"Дизайнер", "Хранитель", "Согласующий", "Публикатор"} else 404
    )
    archive = mdm.client.post(url(mdm, f"items/{mdm.item.pk}/workflow/archive"), {"version": 1}, format="json")
    assert archive.status_code == 404
    mdm.item.refresh_from_db()
    assert mdm.item.state == "draft"
    assert mdm.client.get(url(mdm, "members")).status_code == 404


def test_presets_handoff_from_designer_to_reviewer_to_publisher(mdm):
    from core.views import seed_roles

    seed_roles(mdm.org)
    actors = {}
    for index, role in enumerate(["Дизайнер", "Согласующий", "Публикатор", "Модератор"]):
        actor = User.objects.create_user(username=f"workflow-{index}")
        membership = Membership.objects.create(org=mdm.org, user=actor, clearance=1)
        Assignment.objects.create(org=mdm.org, member=membership, role=Role.objects.get(org=mdm.org, name=role))
        actors[role] = actor
    designer = actors["Дизайнер"]
    item = f"items/{mdm.item.pk}"
    photo = upload_photo(mdm, designer)
    edit = mdm.client.patch(url(mdm, item), {"version": 1, "title": "Публичное название"}, format="json")
    assert edit.status_code == 200, edit.content
    assert mdm.client.post(url(mdm, f"{item}/workflow/submit"), {"version": 2}, format="json").status_code == 200
    assert mdm.client.get(url(mdm, "workbench"), {"queue": "review"}).json()["count"] == 0

    mdm.client.force_login(actors["Согласующий"])
    assert mdm.client.get(url(mdm, "workbench"), {"queue": "review"}).json()["count"] == 1
    assert mdm.client.post(url(mdm, f"{item}/workflow/approve"), {"version": 3}, format="json").status_code == 200
    publication = {"version": 4, "assets": [photo]}
    assert mdm.client.post(url(mdm, f"{item}/publish"), publication, format="json").status_code == 404

    mdm.client.force_login(actors["Публикатор"])
    assert mdm.client.get(url(mdm, "workbench"), {"queue": "publish"}).json()["count"] == 1
    published = mdm.client.post(url(mdm, f"{item}/publish"), publication, format="json")
    assert published.status_code == 200, published.content
    published_record = Publication.objects.get(pk=published.json()["id"])
    PublicationReport.objects.create(publication=published_record, user=mdm.owner, reason="Проверка")

    mdm.client.force_login(actors["Согласующий"])
    assert mdm.client.post(url(mdm, f"{item}/workflow/archive"), {"version": 4}, format="json").status_code == 404
    published_record.refresh_from_db()
    assert published_record.active

    mdm.client.force_login(designer)
    edit = mdm.client.patch(url(mdm, item), {"version": 4, "title": "Имя в черновике"}, format="json")
    assert edit.status_code == 200, edit.content
    mdm.client.force_login(actors["Модератор"])
    reports = mdm.client.get(url(mdm, "moderation")).json()["publication_reports"]
    assert reports[0]["publication_title"] == "Публичное название"
    assert "Имя в черновике" not in str(reports)


def test_coordinator_can_plan_without_seeing_private_stock_details(mdm):
    from core.views import seed_roles

    seed_roles(mdm.org)
    Assignment.objects.create(org=mdm.org, member=mdm.membership, role=Role.objects.get(org=mdm.org, name="Координатор"))
    instance = Instance.objects.create(org=mdm.org, item=mdm.item, inventory_no="PLAN-1", status="issued")
    starts, ends = interval()
    Loan.objects.create(org=mdm.org, instance=instance, recipient="Private recipient",
                        purpose="Private purpose", due_at=starts, actor=mdm.owner)
    Reservation.objects.create(org=mdm.org, instance=instance, user=mdm.owner, starts_at=starts, ends_at=ends)
    endpoint = url(mdm, f"instances/{instance.pk}/history")
    reader = mdm.client.get(endpoint)
    assert reader.status_code == 200
    assert reader.json()["can_manage"] is False
    assert set(reader.json()["loans"][0]) == {"due_at"}
    assert set(reader.json()["reservations"][0]) == {"id", "status", "starts_at", "ends_at"}
    report = mdm.client.get(url(mdm, "reports")).json()
    assert report["open_loans"] == report["reservations"] == []
    assert report["instance_summary"] == {"issued": 1}
    request = mdm.client.post(url(mdm, "requests"), {
        "instance": str(instance.pk), "purpose": "Показ",
        "starts_at": ends.isoformat(), "ends_at": (ends + timezone.timedelta(hours=1)).isoformat(),
    }, format="json")
    assert request.status_code == 201, request.content
    assert mdm.client.get(url(mdm, "requests")).json()[0]["can_cancel"]

    Membership.objects.filter(org=mdm.org, user=mdm.reviewer).update(is_owner=False)
    keeper = Membership.objects.get(org=mdm.org, user=mdm.reviewer)
    Assignment.objects.create(org=mdm.org, member=keeper, role=Role.objects.get(org=mdm.org, name="Хранитель"))
    mdm.client.force_login(mdm.reviewer)
    assert mdm.client.get(endpoint).json()["loans"][0]["recipient"] == "Private recipient"
    assert mdm.client.get(url(mdm, "reports")).json()["open_loans"][0]["purpose"] == "Private purpose"
    assert mdm.client.get(url(mdm, "requests")).json()[0]["can_decide"]


def test_submit_checks_photo_visibility_with_the_same_rules_as_workspace(mdm):
    grant(mdm, ["catalog.read", "catalog.edit", "assets.read"], mdm.collection)
    photo_id = upload_photo(mdm, mdm.owner)
    asset = Asset.objects.get(versions__pk=photo_id)
    asset.clearance = 2
    asset.save(update_fields=["clearance"])
    mdm.client.force_login(mdm.reader)
    item = f"items/{mdm.item.pk}"
    assert not mdm.client.get(url(mdm, f"{item}/readiness")).json()["can_submit"]
    blocked = mdm.client.post(url(mdm, f"{item}/workflow/submit"), {"version": 1}, format="json")
    assert blocked.status_code == 400
    assert blocked.json()[0]["field"] == "assets.photo"
    asset.clearance = 0
    asset.save(update_fields=["clearance"])
    assert mdm.client.get(url(mdm, f"{item}/readiness")).json()["can_submit"]
    assert mdm.client.post(url(mdm, f"{item}/workflow/submit"), {"version": 1}, format="json").status_code == 200


def test_inventory_filters_all_pages_within_collection_access(mdm):
    grant(mdm, ["inventory.read"], mdm.collection)
    location = Taxon.objects.create(org=mdm.org, kind="location", name="Storage")
    condition = Taxon.objects.create(org=mdm.org, kind="condition", name="Good")
    target = Instance.objects.create(
        org=mdm.org, item=mdm.item, inventory_no="AT-TARGET",
        location=location, condition=condition, status="service",
    )
    Instance.objects.bulk_create([
        Instance(org=mdm.org, item=mdm.item, inventory_no=f"AT-{number}")
        for number in range(31)
    ])
    outside = Item.objects.create(
        org=mdm.org, collection=mdm.other_collection, code="MD-2",
        title=mdm.item.title, author=mdm.owner, clearance=0,
    )
    Instance.objects.create(
        org=mdm.org, item=outside, inventory_no="AT-TARGET-OTHER", status="service",
    )
    page = mdm.client.get(url(mdm, "instances")).json()
    assert str(target.pk) not in {row["id"] for row in page["results"]}
    for query in ("at-target", mdm.item.title.lower()):
        response = mdm.client.get(url(mdm, "instances"), {"q": query, "status": "service"})
        assert response.status_code == 200
        rows = response.json()["results"]
        assert [row["id"] for row in rows] == [str(target.pk)]
        assert rows[0]["location_name"] == "Storage"
        assert rows[0]["condition_name"] == "Good"
        assert rows[0]["model_ready"] is False


def test_catalog_reader_cannot_delete_draft(mdm):
    grant(mdm, ["catalog.read"])
    response = mdm.client.delete(url(mdm, f"items/{mdm.item.pk}"))
    assert response.status_code == 404
    assert Item.objects.filter(pk=mdm.item.pk).exists()


def test_duplicate_preview_checks_both_versions_before_moving_links(mdm):
    source = mdm.item
    target = Item.objects.create(
        org=mdm.org, collection=source.collection, author=mdm.owner,
        code="MD-TARGET", title="  MASTER  ", clearance=0, data={"color": "Синий"},
    )
    Item.objects.create(
        org=mdm.org, collection=mdm.other_collection, author=mdm.owner,
        code="MD-OTHER", title=source.title,
    )
    instance = Instance.objects.create(org=mdm.org, item=source, inventory_no="MERGE-01")
    capsule = Capsule.objects.create(org=mdm.org, collection=source.collection, title="Capsule")
    shared = Look.objects.create(org=mdm.org, capsule=capsule, title="Shared")
    new = Look.objects.create(org=mdm.org, capsule=capsule, title="New")
    for look, item in [(shared, source), (shared, target), (new, source)]:
        LookItem.objects.create(org=mdm.org, look=look, item=item)

    mdm.client.force_login(mdm.owner)
    duplicates = mdm.client.get(url(mdm, "items/duplicates")).json()
    assert len(duplicates) == 1
    assert {row["id"] for row in duplicates[0]["candidates"]} == {str(source.pk), str(target.pk)}
    preview_url = url(mdm, f"items/{source.pk}/merge-preview")
    preview = mdm.client.get(preview_url, {"target": target.pk})
    assert preview.status_code == 200, preview.content
    data = preview.json()
    assert data["transfers"] == {"instances": 1, "assets": 0, "looks": 1, "reused_looks": 1, "sources": 0}
    instance.refresh_from_db()
    assert instance.item_id == source.pk

    target.version += 1
    target.save(update_fields=["version"])
    merge_url = url(mdm, f"items/{source.pk}/merge")
    body = {"version": data["source"]["version"], "target_version": data["target"]["version"], "target": str(target.pk)}
    assert mdm.client.post(merge_url, body, format="json").status_code == 409
    instance.refresh_from_db()
    assert instance.item_id == source.pk
    assert mdm.client.post(merge_url, {**body, "target_version": target.version}, format="json").status_code == 200
    instance.refresh_from_db()
    target.refresh_from_db()
    assert instance.item_id == target.pk
    assert target.state == "draft"
    assert target.data["color"] == "Синий"
    assert set(LookItem.objects.filter(item=target).values_list("look_id", flat=True)) == {shared.pk, new.pk}
    assert mdm.client.get(url(mdm, "items/duplicates")).json() == []


def test_public_catalog_sorting_applies_before_pagination(mdm):
    from core.models import Like

    publications = []
    for number in range(25):
        item = Item.objects.create(
            org=mdm.org, collection=mdm.collection, code=f"SORT-{number}",
            title=f"Demo {number}", author=mdm.owner,
        )
        publications.append(Publication.objects.create(
            org=mdm.org, item=item, publisher=mdm.owner, active=True,
            snapshot={"title": item.title},
        ))
    Like.objects.create(publication=publications[0], user=mdm.reader)
    endpoint = "/api/public/catalog/"
    newest = mdm.client.get(endpoint).json()["results"]
    popular = mdm.client.get(endpoint, {"sort": "popular"}).json()["results"]
    oldest = mdm.client.get(endpoint, {"sort": "old"}).json()["results"]
    assert newest[0]["id"] == str(publications[-1].pk)
    assert popular[0]["id"] == str(publications[0].pk)
    assert popular[0]["likes"] == 1
    assert popular[1]["id"] == str(publications[-1].pk)
    assert oldest[0]["id"] == str(publications[0].pk)


def test_csv_preview_reports_rows_and_successful_commit_creates_drafts(mdm):
    from django.core.files.uploadedfile import SimpleUploadedFile

    mdm.client.force_login(mdm.owner)

    def upload(content, commit="false"):
        return mdm.client.post(url(mdm, "import"), {
            "collection": mdm.collection.pk,
            "file": SimpleUploadedFile("models.csv", content.encode("utf-8")),
            "commit": commit,
        }, format="multipart")

    bad = upload("code,title\nCSV-NEW,Model\nMISSING\ncsv-new,Different title\nMD-1,Existing")
    assert bad.status_code == 200, bad.content
    assert bad.json()["valid"] == 1
    assert [error["row"] for error in bad.json()["errors"]] == [3, 4, 5]
    assert not Item.objects.filter(code="CSV-NEW").exists()
    assert upload("code,title\nCSV-NEW").json()["errors"][0]["row"] == 2
    assert upload("code;title\nCSV-NEW;Model").status_code == 400

    valid = "code,title\nCSV-NEW,Model"
    assert upload(valid).json() == {"valid": 1, "errors": [], "committed": False}
    assert not Item.objects.filter(code="CSV-NEW").exists()
    assert upload(valid, "true").json()["committed"] is True
    item = Item.objects.get(code="CSV-NEW")
    assert item.state == "draft"
    assert Audit.objects.filter(action="item.created", object_id=item.pk, actor=mdm.owner).exists()
    assert upload(valid, "true").json()["committed"] is False


def test_source_import_replays_without_duplicates_and_rejects_stale_preview(mdm):
    from django.core.files.uploadedfile import SimpleUploadedFile
    from core.models import ExternalID

    mdm.client.force_login(mdm.owner)

    def upload(title, token="", code="SUP-01", collection=None):
        content = f"external_id,code,title\nA201,{code},{title}".encode("utf-8")
        return mdm.client.post(url(mdm, "import"), {
            "collection": collection or mdm.collection.pk, "source": "Поставщик",
            "file": SimpleUploadedFile("supplier.csv", content),
            "commit": "true" if token else "false", "preview": token,
        }, format="multipart")

    preview = upload("Первая версия").json()
    assert preview["created"] == 1
    assert not Item.objects.filter(code="SUP-01").exists()
    assert upload("Первая версия", preview["preview"]).json()["created"] == 1
    item = Item.objects.get(code="SUP-01")
    assert ExternalID.objects.get(item=item).key == "A201"
    assert Audit.objects.filter(action="item.created", object_id=item.pk, actor=mdm.owner).exists()
    same = upload("Первая версия").json()
    assert same["unchanged"] == 1
    assert upload("Первая версия", same["preview"]).json()["committed"]
    assert not Revision.objects.filter(item=item).exists()
    assert upload("Первая версия", code="OTHER-01").json()["errors"]
    assert upload("Первая версия", collection=mdm.other_collection.pk).json()["errors"]

    update = upload("Новое название").json()
    assert update["updated"] == 1
    item.version += 1
    item.data = {"color": "blue"}
    item.save(update_fields=["data", "version"])
    assert upload("Новое название", update["preview"]).status_code == 409
    new_preview = upload("Новое название").json()
    assert upload("Новое название", new_preview["preview"]).json()["updated"] == 1
    item.refresh_from_db()
    assert item.title == "Новое название" and item.data == {"color": "blue"}
    assert item.state == "draft" and Revision.objects.filter(item=item).count() == 1
    assert Item.objects.filter(code="SUP-01").count() == 1


def test_scoped_editor_can_delete_draft_and_audit_retains_id(mdm):
    grant(mdm, ["catalog.read", "catalog.edit"], mdm.collection)
    item_id = str(mdm.item.pk)
    response = mdm.client.delete(url(mdm, f"items/{item_id}"))
    assert response.status_code == 204, response.content
    assert Audit.objects.get(action="item.deleted").object_id == item_id


def test_scoped_inventory_manager_can_delete_unused_instance(mdm):
    grant(mdm, ["inventory.read", "inventory.manage"], mdm.collection)
    instance = Instance.objects.create(org=mdm.org, item=mdm.item, inventory_no="INV-1")
    instance_id = str(instance.pk)
    response = mdm.client.delete(url(mdm, f"instances/{instance.pk}"))
    assert response.status_code == 204, response.content
    assert Audit.objects.get(action="instance.deleted").object_id == instance_id


def test_assignment_delete_cannot_bypass_self_revocation_guard(mdm):
    assignment = grant(mdm, ["members.manage"])
    response = mdm.client.delete(url(mdm, f"assignments/{assignment.pk}"))
    assert response.status_code == 403
    assert Assignment.objects.filter(pk=assignment.pk).exists()


def test_auditor_can_find_access_changes_after_renames_and_revocation(mdm):
    mdm.client.force_login(mdm.owner)
    mdm.reader.display_name = "Employee at grant"
    mdm.reader.save(update_fields=["display_name"])
    created = mdm.client.post(url(mdm, "roles"), {
        "name": "Original role", "collection": str(mdm.collection.pk), "permissions": ["catalog.read"],
    }, format="json")
    assert created.status_code == 201
    role_id = created.json()["id"]
    assigned = mdm.client.post(url(mdm, "assignments"), {
        "member": str(mdm.membership.pk), "role": role_id,
    }, format="json")
    assert assigned.status_code == 201
    assert mdm.client.patch(url(mdm, f"roles/{role_id}"), {
        "name": "New role", "permissions": ["catalog.read", "assets.read"],
    }, format="json").status_code == 200
    changed = mdm.client.post(url(mdm, "members"), {
        "id": str(mdm.membership.pk), "clearance": 1, "external": True,
    }, format="json")
    assert changed.status_code == 200
    assert mdm.client.post(url(mdm, f"assignments/{assigned.json()['id']}/revoke")).status_code == 204
    mdm.reader.display_name = "New employee name"
    mdm.reader.save(update_fields=["display_name"])
    Audit.objects.bulk_create([Audit(org=mdm.org, actor=mdm.owner, action="item.edited",
                                    object_type="Item", object_id=str(mdm.item.pk)) for _ in range(205)])
    auditor = Membership.objects.get(org=mdm.org, user=mdm.reviewer)
    auditor.is_owner = False
    auditor.save(update_fields=["is_owner"])
    auditor_role = Role.objects.create(org=mdm.org, name="Audit", permissions=["audit.read"])
    Assignment.objects.create(org=mdm.org, member=auditor, role=auditor_role)
    mdm.client.force_login(mdm.reviewer)

    first = mdm.client.get(url(mdm, "audit"), {"page": 1}).json()
    assert len(first["results"]) == 30 and first["next"]
    history = mdm.client.get(url(mdm, "audit"), {"group": "access", "q": "Employee at grant"}).json()
    events = {row["action"]: row["detail"] for row in history["results"]}
    assert events["assignment.created"]["role"]["label"] == "Original role"
    assert events["assignment.revoked"]["role"]["label"] == "New role"
    assert events["assignment.revoked"]["role"]["collection"] == mdm.collection.title
    assert events["assignment.created"]["actor"]["id"] == mdm.owner.pk
    assert events["membership.updated"]["changes"] == {
        "clearance": {"before": 0, "after": 1}, "external": {"before": False, "after": True},
    }
    role_events = mdm.client.get(url(mdm, "audit"), {"group": "access", "q": "New role"}).json()["results"]
    update = next(row["detail"]["changes"] for row in role_events if row["action"] == "role.updated")
    assert update["permissions"] == {"before": ["catalog.read"], "after": ["assets.read", "catalog.read"]}
    mdm.client.force_login(mdm.reader)
    assert mdm.client.get(url(mdm, "audit"), {"group": "access"}).status_code == 404


def test_member_manager_can_assign_only_manageable_roles_and_members(mdm):
    manager_assignment = grant(mdm, ["members.manage", "catalog.read"])
    basic_role = Role.objects.create(org=mdm.org, name="Reader", permissions=["catalog.read"])
    privileged_role = Role.objects.create(org=mdm.org, name="Publisher", permissions=["catalog.publish"])
    user = User.objects.create_user(username="employee")
    employee = Membership.objects.create(org=mdm.org, user=user, clearance=0)
    assert mdm.client.get(url(mdm, "roles")).json()["count"] == 0
    available = mdm.client.get(url(mdm, "assignments/role-options"), {"member": employee.pk}).json()
    assert {role["id"] for role in available} == {str(basic_role.pk), str(manager_assignment.role_id)}
    assert mdm.client.post(url(mdm, "assignments"), {
        "member": employee.pk, "role": privileged_role.pk,
    }).status_code == 403
    assigned = mdm.client.post(url(mdm, "assignments"), {"member": employee.pk, "role": basic_role.pk})
    assert assigned.status_code == 201, assigned.content
    remaining = mdm.client.get(url(mdm, "assignments/role-options"), {"member": employee.pk}).json()
    assert [role["id"] for role in remaining] == [str(manager_assignment.role_id)]
    mdm.client.force_login(user)
    assert mdm.client.get(url(mdm, f"items/{mdm.item.pk}")).status_code == 200
    mdm.client.force_login(mdm.reader)
    stronger = Assignment.objects.create(org=mdm.org, member=employee, role=privileged_role)
    row = next(row for row in mdm.client.get(url(mdm, "members")).json() if row["id"] == str(employee.pk))
    assert row["can_manage"] is False
    assert mdm.client.post(url(mdm, "members"), {"id": employee.pk, "active": False}).status_code == 403
    assert mdm.client.post(url(mdm, f"assignments/{stronger.pk}/revoke")).status_code == 403
    mdm.client.force_login(mdm.owner)
    assert mdm.client.post(url(mdm, f"assignments/{stronger.pk}/revoke")).status_code == 204
    mdm.client.force_login(mdm.reader)
    assert mdm.client.post(url(mdm, f"assignments/{assigned.json()['id']}/revoke")).status_code == 204
    mdm.client.force_login(user)
    assert mdm.client.get(url(mdm, f"items/{mdm.item.pk}")).status_code == 404


def test_collection_role_scope_and_delegation_are_preserved(mdm):
    grant(mdm, ["roles.manage", "catalog.read"], mdm.collection)
    existing = Role.objects.create(org=mdm.org, name="Old", collection=mdm.collection, permissions=["catalog.read"])
    privileged = Role.objects.create(org=mdm.org, name="Privileged", collection=mdm.collection, permissions=["catalog.merge"])
    scopes = mdm.client.get(url(mdm, "roles/scopes")).json()
    assert [scope["id"] for scope in scopes] == [str(mdm.collection.pk)]
    assert mdm.client.patch(url(mdm, f"roles/{existing.pk}"), {"name": "Renamed"}).status_code == 200
    assert mdm.client.patch(url(mdm, f"roles/{privileged.pk}"), {"name": "Hidden"}).status_code == 404
    mdm.client.force_login(mdm.owner)
    moved = mdm.client.patch(url(mdm, f"roles/{existing.pk}"), {"collection": mdm.other_collection.pk})
    assert moved.status_code == 400
    existing.refresh_from_db()
    assert existing.collection == mdm.collection


@pytest.mark.parametrize("change", ["none", "role_changed", "issuer_revoked", "member_expired", "invite_revoked"])
def test_invitation_applies_only_the_authorized_role_at_acceptance(mdm, settings, mailoutbox, change):
    from allauth.account.models import EmailAddress

    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    grant(mdm, ["members.manage", "catalog.read"])
    role = Role.objects.create(org=mdm.org, name="Reader via invite", permissions=["catalog.read"])
    applicant = User.objects.create_user(username="invited", email="invited@example.test")
    EmailAddress.objects.create(user=applicant, email=applicant.email, verified=True, primary=True)
    sent = mdm.client.post(url(mdm, "invite"), {"email": applicant.email, "role": role.pk})
    assert sent.status_code == 201, sent.content
    token = re.search(r"token=([\w-]+)", mailoutbox[0].body).group(1)
    if change == "role_changed":
        role.permissions = []
        role.save(update_fields=["permissions"])
    elif change == "issuer_revoked":
        mdm.membership.active = False
        mdm.membership.save(update_fields=["active"])
    elif change == "member_expired":
        Membership.objects.create(org=mdm.org, user=applicant, clearance=0,
                                  expires_at=timezone.now() - timezone.timedelta(seconds=1))
    elif change == "invite_revoked":
        pending = mdm.client.get(url(mdm, "invite")).json()
        assert pending[0]["email"] == applicant.email
        assert mdm.client.post(url(mdm, f"invite/{pending[0]['id']}/revoke")).status_code == 204
        assert mdm.client.get(url(mdm, "invite")).json() == []
    mdm.client.force_login(applicant)
    accepted = mdm.client.post("/api/invitations/accept/", {"token": token}, format="json")
    if change != "none":
        assert accepted.status_code == (404 if change == "invite_revoked" else 403), accepted.content
        assert not Assignment.objects.filter(role=role, member__user=applicant).exists()
        return
    assert accepted.status_code == 200, accepted.content
    assert accepted.json()["organization"] == str(mdm.org.pk)
    membership = Membership.objects.get(org=mdm.org, user=applicant)
    assert membership.clearance == 0
    assert Assignment.objects.filter(role=role, member=membership).exists()
    assert mdm.client.post("/api/invitations/accept/", {"token": token}).status_code == 404


@pytest.mark.parametrize("restriction", ["clearance", "embargo"])
def test_revision_history_keeps_the_original_access_boundary(mdm, restriction):
    grant(mdm, ["catalog.read"], mdm.collection)
    mdm.membership.external = restriction == "embargo"
    mdm.membership.save(update_fields=["external"])
    old_scope = {
        "clearance": 2 if restriction == "clearance" else 0,
        "embargo_until": (timezone.now() + timezone.timedelta(days=2)).isoformat() if restriction == "embargo" else None,
    }
    Revision.objects.create(org=mdm.org, item=mdm.item, number=2, actor=mdm.owner,
                            decision="reject", note="Закрытые замечания", data={**old_scope, "title": "Закрытое название"})
    Revision.objects.create(org=mdm.org, item=mdm.item, number=3, actor=mdm.owner,
                            decision="edit", data={"clearance": 0, "embargo_until": None})
    endpoint = f"items/{mdm.item.pk}"
    visible = mdm.client.get(url(mdm, f"{endpoint}/history")).json()
    assert [revision["number"] for revision in visible] == [3]
    assert mdm.client.get(url(mdm, f"{endpoint}/readiness")).json()["last_rejection"] is None
    mdm.client.force_login(mdm.owner)
    assert mdm.client.get(url(mdm, f"{endpoint}/history")).json()[1]["note"] == "Закрытые замечания"


@pytest.mark.parametrize("restriction", ["clearance", "embargo"])
def test_inventory_reports_and_labels_respect_item_visibility(mdm, restriction):
    grant(mdm, ["catalog.read", "inventory.read"])
    if restriction == "clearance":
        mdm.item.clearance = 2
    else:
        mdm.membership.external = True
        mdm.membership.save()
        mdm.item.embargo_until = timezone.now() + timezone.timedelta(days=1)
    mdm.item.save()
    instance = Instance.objects.create(org=mdm.org, item=mdm.item, inventory_no="SECRET", status="issued")
    Loan.objects.create(org=mdm.org, instance=instance, recipient="Private person", purpose="Private purpose", due_at=timezone.now() + timezone.timedelta(days=1), actor=mdm.owner)
    assert mdm.client.get(url(mdm, f"instances/{instance.pk}/label")).status_code == 404
    report = mdm.client.get(url(mdm, "reports"))
    assert report.status_code == 200
    assert report.json()["open_loans"] == []
    assert report.json()["quality"]["items_total"] == 0


def test_scoped_inventory_report_filters_collection(mdm):
    grant(mdm, ["inventory.read"], mdm.collection)
    Instance.objects.create(org=mdm.org, item=mdm.item, inventory_no="VISIBLE")
    hidden = Item.objects.create(org=mdm.org, collection=mdm.other_collection, code="OTHER", title="Other", author=mdm.owner, clearance=0)
    Instance.objects.create(org=mdm.org, item=hidden, inventory_no="HIDDEN")
    response = mdm.client.get(url(mdm, "reports"))
    assert response.status_code == 200
    assert response.json()["instance_summary"] == {"available": 1}
    assert response.json()["quality"]["items_total"] == 1


def test_look_links_hide_inaccessible_master(mdm):
    grant(mdm, ["catalog.read"])
    mdm.item.clearance = 2
    mdm.item.save()
    capsule = Capsule.objects.create(org=mdm.org, collection=mdm.collection, title="Capsule")
    look = Look.objects.create(org=mdm.org, capsule=capsule, title="Look")
    LookItem.objects.create(org=mdm.org, look=look, item=mdm.item)
    assert mdm.client.get(url(mdm, "look-items")).json()["count"] == 0


def test_requests_cannot_target_inaccessible_item(mdm):
    grant(mdm, ["inventory.request"])
    mdm.item.clearance = 2
    mdm.item.save()
    instance = Instance.objects.create(org=mdm.org, item=mdm.item, inventory_no="SECRET")
    start, end = interval()
    response = mdm.client.post(url(mdm, "requests"), {"instance": str(instance.pk), "purpose": "Shoot", "starts_at": start.isoformat(), "ends_at": end.isoformat()}, format="json")
    assert response.status_code == 404
    assert not ItemRequest.objects.exists()


def test_scoped_requester_can_create_request(mdm):
    grant(mdm, ["inventory.request"], mdm.collection)
    instance = Instance.objects.create(org=mdm.org, item=mdm.item, inventory_no="VISIBLE")
    start, end = interval()
    response = mdm.client.post(url(mdm, "requests"), {"instance": str(instance.pk), "purpose": "Shoot", "starts_at": start.isoformat(), "ends_at": end.isoformat()}, format="json")
    assert response.status_code == 201, response.content


def test_manager_cannot_read_or_reject_request_without_clearance(mdm):
    grant(mdm, ["inventory.manage"])
    mdm.item.clearance = 2
    mdm.item.save()
    instance = Instance.objects.create(org=mdm.org, item=mdm.item, inventory_no="SECRET")
    start, end = interval()
    request = ItemRequest.objects.create(org=mdm.org, instance=instance, requester=mdm.owner, purpose="Private", starts_at=start, ends_at=end)
    assert mdm.client.get(url(mdm, "requests")).json() == []
    response = mdm.client.post(url(mdm, f"requests/{request.pk}/decide"), {"decision": "reject", "note": "No"}, format="json")
    assert response.status_code == 404
    request.refresh_from_db()
    assert request.status == "pending"


def test_request_approval_reserves_for_requester(mdm):
    instance = Instance.objects.create(org=mdm.org, item=mdm.item, inventory_no="VISIBLE")
    start, end = interval()
    request = ItemRequest.objects.create(org=mdm.org, instance=instance, requester=mdm.reader, purpose="Shoot", starts_at=start, ends_at=end)
    mdm.client.force_login(mdm.owner)
    response = mdm.client.post(url(mdm, f"requests/{request.pk}/decide"), {"decision": "approve", "note": "Yes"}, format="json")
    assert response.status_code == 200, response.content
    assert Reservation.objects.get(instance=instance).user_id == mdm.reader.pk


def test_coordinator_options_and_keeper_decision_form_transaction(mdm):
    grant(mdm, ["inventory.request"], mdm.collection)
    instance = Instance.objects.create(org=mdm.org, item=mdm.item, inventory_no="READY")
    Instance.objects.create(org=mdm.org, item=mdm.item, inventory_no="SERVICE", status="service")
    options = mdm.client.get(url(mdm, "requests/options")).json()["results"]
    assert [row["inventory_no"] for row in options] == ["READY"]
    assert options[0]["item__title"] == mdm.item.title
    start = timezone.now() - timezone.timedelta(seconds=5)
    end = start + timezone.timedelta(hours=2)
    created = mdm.client.post(url(mdm, "requests"), {
        "instance": str(instance.pk), "purpose": "Photo shoot",
        "starts_at": start.isoformat(), "ends_at": end.isoformat(),
    }, format="json")
    assert created.status_code == 201, created.content
    own = mdm.client.get(url(mdm, "requests")).json()[0]
    assert own["can_cancel"] and not own["can_decide"]

    keeper = Membership.objects.get(org=mdm.org, user=mdm.reviewer)
    keeper.is_owner = False
    keeper.save(update_fields=["is_owner"])
    role = Role.objects.create(
        org=mdm.org, name="Keeper", collection=mdm.collection,
        permissions=["inventory.read", "inventory.manage"],
    )
    Assignment.objects.create(org=mdm.org, member=keeper, role=role)
    mdm.client.force_login(mdm.reviewer)
    pending = mdm.client.get(url(mdm, "requests")).json()[0]
    assert pending["can_decide"] and not pending["can_cancel"]
    assert mdm.client.post(
        url(mdm, f"requests/{own['id']}/decide"), {"decision": "approve", "note": ""}, format="json",
    ).status_code == 200
    reservation = Reservation.objects.get(instance=instance, user=mdm.reader)
    mdm.item.approved_revision = 1
    mdm.item.save(update_fields=["approved_revision"])
    issue = mdm.client.post(url(mdm, f"instances/{instance.pk}/operations/issue"), {
        "version": 1, "recipient": "Coordinator", "purpose": "Photo shoot",
        "due_at": (end - timezone.timedelta(minutes=5)).isoformat(),
        "reservation": str(reservation.pk),
    }, format="json", HTTP_IDEMPOTENCY_KEY="issue-approved-reservation")
    assert issue.status_code == 200, issue.content
    reservation.refresh_from_db()
    assert reservation.status == "fulfilled"
    assert Loan.objects.filter(instance=instance, returned_at__isnull=True).count() == 1


def test_file_contributor_can_approve_with_approval_permission(mdm):
    upload_photo(mdm, mdm.reviewer)
    mdm.client.force_login(mdm.owner)
    assert mdm.client.post(url(mdm, f"items/{mdm.item.pk}/workflow/submit"), {"version": 1}, format="json").status_code == 200
    mdm.client.force_login(mdm.reviewer)
    response = mdm.client.post(url(mdm, f"items/{mdm.item.pk}/workflow/approve"), {"version": 2}, format="json")
    assert response.status_code == 200, response.content
    mdm.item.refresh_from_db()
    assert mdm.item.state == "approved"


def test_unarchive_returns_to_draft_for_review(mdm):
    mdm.item.state = "archived"
    mdm.item.save()
    mdm.client.force_login(mdm.owner)
    response = mdm.client.post(url(mdm, f"items/{mdm.item.pk}/workflow/unarchive"), {"version": 1}, format="json")
    assert response.status_code == 200, response.content
    assert response.json()["state"] == "draft"
    assert response.json()["approved_revision"] == 0


def test_merged_record_cannot_be_unarchived(mdm):
    target = Item.objects.create(org=mdm.org, collection=mdm.collection, code="TARGET", title="Target", author=mdm.owner)
    mdm.item.state = "archived"
    mdm.item.merged_into = target
    mdm.item.save()
    mdm.client.force_login(mdm.owner)
    response = mdm.client.post(url(mdm, f"items/{mdm.item.pk}/workflow/unarchive"), {"version": 1}, format="json")
    assert response.status_code == 404
    mdm.item.refresh_from_db()
    assert mdm.item.state == "archived"


@pytest.mark.parametrize("field,value", [("starts_at", None), ("ends_at", 7), ("starts_at", "2026-99-99T20:00:00Z")])
def test_reservation_malformed_datetime_is_client_error(mdm, field, value):
    instance = Instance.objects.create(org=mdm.org, item=mdm.item, inventory_no="INV-1")
    mdm.client.force_login(mdm.owner)
    start, end = interval()
    data = {"starts_at": start.isoformat(), "ends_at": end.isoformat(), field: value}
    response = mdm.client.post(url(mdm, f"instances/{instance.pk}/reserve"), data, format="json")
    assert response.status_code == 400
    assert not Reservation.objects.exists()


def test_previous_file_contributor_can_review_later_metadata_revision(mdm):
    upload_photo(mdm, mdm.reviewer)
    independent = User.objects.create_user(username="independent", email="independent@example.test")
    Membership.objects.create(org=mdm.org, user=independent, is_owner=True, clearance=2)
    mdm.client.force_login(mdm.owner)
    assert mdm.client.post(url(mdm, f"items/{mdm.item.pk}/workflow/submit"), {"version": 1}, format="json").status_code == 200
    mdm.client.force_login(independent)
    assert mdm.client.post(url(mdm, f"items/{mdm.item.pk}/workflow/approve"), {"version": 2}, format="json").status_code == 200
    mdm.client.force_login(mdm.owner)
    assert mdm.client.patch(url(mdm, f"items/{mdm.item.pk}"), {"version": 3, "title": "Later revision"}, format="json").status_code == 200
    assert mdm.client.post(url(mdm, f"items/{mdm.item.pk}/workflow/submit"), {"version": 4}, format="json").status_code == 200
    mdm.client.force_login(mdm.reviewer)
    response = mdm.client.post(url(mdm, f"items/{mdm.item.pk}/workflow/approve"), {"version": 5}, format="json")
    assert response.status_code == 200, response.content


@pytest.mark.parametrize("value", [7, "2026-99-99T20:00:00Z"])
@pytest.mark.parametrize("action", ["embargo", "issue", "publish"])
def test_malformed_datetime_inputs_do_not_raise_server_error(mdm, action, value):
    mdm.client.force_login(mdm.owner)
    if action == "embargo":
        response = mdm.client.patch(url(mdm, f"items/{mdm.item.pk}"), {"version": 1, "embargo_until": value}, format="json")
    elif action == "issue":
        mdm.item.approved_revision = 1
        mdm.item.save()
        instance = Instance.objects.create(org=mdm.org, item=mdm.item, inventory_no="INV-1")
        response = mdm.client.post(url(mdm, f"instances/{instance.pk}/operations/issue"), {"version": 1, "recipient": "Recipient", "purpose": "Shoot", "due_at": value}, format="json", HTTP_IDEMPOTENCY_KEY="bad-date")
    else:
        asset_id = upload_photo(mdm, mdm.owner)
        mdm.item.state = "approved"
        mdm.item.approved_data = {"title": "Master", "code": "MD-1", "data": {}}
        mdm.item.save()
        response = mdm.client.post(url(mdm, f"items/{mdm.item.pk}/publish"), {"version": 1, "assets": [asset_id], "scheduled_at": value}, format="json")
    assert response.status_code == 400


def test_look_mutation_requires_permission_on_both_collections(mdm):
    grant(mdm, ["catalog.read", "catalog.edit"], mdm.collection)
    capsule = Capsule.objects.create(org=mdm.org, collection=mdm.other_collection, title="Outside")
    look = Look.objects.create(org=mdm.org, capsule=capsule, title="Outside")
    response = mdm.client.post(url(mdm, "look-items"), {"look": str(look.pk), "item": str(mdm.item.pk)}, format="json")
    assert response.status_code == 404
    link = LookItem.objects.create(org=mdm.org, look=look, item=mdm.item)
    assert mdm.client.get(url(mdm, "look-items")).json()["count"] == 0
    assert mdm.client.delete(url(mdm, f"look-items/{link.pk}")).status_code == 404
    assert LookItem.objects.filter(pk=link.pk).exists()


@pytest.mark.parametrize("kind", ["field", "material"])
@pytest.mark.parametrize("source", ["current", "approved"])
@pytest.mark.parametrize("operation", ["delete", "deactivate"])
def test_referenced_dictionary_entries_cannot_be_removed(mdm, kind, source, operation):
    mdm.client.force_login(mdm.owner)
    if kind == "field":
        value = FieldDefinition.objects.create(org=mdm.org, key="composition", label="Composition", type="text")
        data = {"custom": {"composition": "Cotton"}}
        resource = "fields"
    else:
        value = Taxon.objects.create(org=mdm.org, kind="material", name="Cotton")
        data = {"materials": [str(value.pk)]}
        resource = "taxons"
    if source == "current":
        mdm.item.data = data
    else:
        mdm.item.approved_data = {"data": data}
    mdm.item.save()
    if operation == "delete":
        response = mdm.client.delete(url(mdm, f"{resource}/{value.pk}"))
        assert response.status_code == 409
    else:
        response = mdm.client.patch(url(mdm, f"{resource}/{value.pk}"), {"active": False}, format="json")
        assert response.status_code == 400
    value.refresh_from_db()
    assert value.active


def test_revision_snapshot_retains_policy_metadata(mdm):
    mdm.client.force_login(mdm.owner)
    embargo = (timezone.now() + timezone.timedelta(days=2)).isoformat()
    response = mdm.client.patch(url(mdm, f"items/{mdm.item.pk}"), {"version": 1, "clearance": 2, "embargo_until": embargo}, format="json")
    assert response.status_code == 200, response.content
    revision = Revision.objects.get(item=mdm.item)
    assert revision.data["clearance"] == 2
    assert revision.data["embargo_until"] == embargo


@pytest.mark.parametrize("value", ["3", "-1", "secret"])
def test_catalog_rejects_invalid_clearance_filter(mdm, value):
    mdm.client.force_login(mdm.owner)
    assert mdm.client.get(url(mdm, "items") + f"?clearance={value}").status_code == 400


def test_catalog_pagination_and_state_clearance_filters(mdm):
    mdm.client.force_login(mdm.owner)
    Item.objects.bulk_create([
        Item(org=mdm.org, collection=mdm.collection, code=f"P-{n}", title=f"Paged {n}", author=mdm.owner, clearance=2, state="approved")
        for n in range(35)
    ])
    first = mdm.client.get(url(mdm, "items") + "?state=approved&clearance=2")
    assert first.status_code == 200
    assert first.json()["count"] == 35
    assert len(first.json()["results"]) == 30
    second = mdm.client.get(url(mdm, "items") + "?state=approved&clearance=2&page=2")
    assert len(second.json()["results"]) == 5
    assert not {row["id"] for row in first.json()["results"]} & {row["id"] for row in second.json()["results"]}
    assert mdm.client.get(url(mdm, "items") + "?state=approved&clearance=0").json()["count"] == 0


@pytest.mark.parametrize("scope", ["global", "collection"])
def test_usage_counts_only_accessible_catalog_and_inventory(mdm, scope):
    grant(mdm, ["catalog.read", "inventory.read"], mdm.collection if scope == "collection" else None)
    location = Taxon.objects.create(org=mdm.org, kind="location", name="Visible store")
    condition = Taxon.objects.create(org=mdm.org, kind="condition", name="Good")
    hidden_location = Taxon.objects.create(org=mdm.org, kind="location", name="Hidden store")
    mdm.item.data = {"custom": {"composition": "Visible"}}
    mdm.item.save()
    Instance.objects.create(org=mdm.org, item=mdm.item, inventory_no="VISIBLE", location=location, condition=condition)
    hidden = Item.objects.create(org=mdm.org, collection=mdm.collection, category=mdm.category, code="SECRET", title="Secret", author=mdm.owner, clearance=2, data={"custom": {"composition": "Hidden", "private": "Secret"}})
    Instance.objects.create(org=mdm.org, item=hidden, inventory_no="SECRET", location=hidden_location, condition=condition)
    if scope == "collection":
        outside = Item.objects.create(org=mdm.org, collection=mdm.other_collection, category=mdm.category, code="OUTSIDE", title="Outside", author=mdm.owner, clearance=0, data={"custom": {"composition": "Outside"}})
        Instance.objects.create(org=mdm.org, item=outside, inventory_no="OUTSIDE", location=hidden_location)
    response = mdm.client.get(url(mdm, "usage"))
    assert response.status_code == 200, response.content
    assert response.json() == {
        "taxons": {str(mdm.category.pk): 1, str(location.pk): 1, str(condition.pk): 1},
        "fields": {"composition": 1},
    }


def test_usage_does_not_count_inventory_without_inventory_permission(mdm):
    grant(mdm, ["catalog.read"])
    location = Taxon.objects.create(org=mdm.org, kind="location", name="Store")
    Instance.objects.create(org=mdm.org, item=mdm.item, inventory_no="INVENTORY", location=location)
    response = mdm.client.get(url(mdm, "usage"))
    assert response.status_code == 200
    assert response.json()["taxons"] == {str(mdm.category.pk): 1}


@pytest.mark.parametrize("restriction", ["clearance", "permission", "collection"])
def test_report_photo_quality_does_not_reveal_restricted_assets(mdm, restriction):
    grant(mdm, ["inventory.read"])
    if restriction == "clearance":
        grant(mdm, ["assets.read"])
    elif restriction == "collection":
        grant(mdm, ["assets.read"], mdm.other_collection)
    asset = Asset.objects.create(org=mdm.org, item=mdm.item, kind="photo", title="Restricted photo", clearance=2 if restriction == "clearance" else 0, author=mdm.owner)
    AssetVersion.objects.create(org=mdm.org, asset=asset, number=1, file="private/not-opened.png", checksum="a" * 64, size=20, mime="image/png", state="ready", actor=mdm.owner)
    response = mdm.client.get(url(mdm, "reports"))
    assert response.status_code == 200
    assert response.json()["quality"]["items_with_photo"] == 0
    mdm.client.force_login(mdm.owner)
    assert mdm.client.get(url(mdm, "reports")).json()["quality"]["items_with_photo"] == 1


@pytest.mark.parametrize("decision,want", [("approve", "Ваша заявка на изделие согласована"), ("reject", "Ваша заявка на изделие отклонена")])
def test_request_notification_after_access_revocation_contains_no_private_title(mdm, decision, want):
    mdm.item.title = "Private title after revocation"
    mdm.item.clearance = 2
    mdm.item.save()
    instance = Instance.objects.create(org=mdm.org, item=mdm.item, inventory_no="PRIVATE-INVENTORY")
    start, end = interval()
    item_request = ItemRequest.objects.create(org=mdm.org, instance=instance, requester=mdm.reader, purpose="Shoot", starts_at=start, ends_at=end)
    mdm.membership.active = False
    mdm.membership.save()
    mdm.client.force_login(mdm.owner)
    response = mdm.client.post(url(mdm, f"requests/{item_request.pk}/decide"), {"decision": decision, "note": "Decision"}, format="json")
    assert response.status_code == 200, response.content
    notice = Notification.objects.get(user=mdm.reader)
    assert notice.text == want
    for private in (mdm.item.title, mdm.item.code, instance.inventory_no, str(item_request.pk), str(instance.pk)):
        assert private not in notice.text
    mdm.client.force_login(mdm.reader)
    assert mdm.client.get("/api/notifications/").json()[0]["text"] == want


@pytest.mark.parametrize("reaction", ["like", "comment"])
def test_public_reaction_notification_uses_published_snapshot_title(mdm, reaction):
    publication = Publication.objects.create(org=mdm.org, item=mdm.item, publisher=mdm.owner, active=True, snapshot={"title": "Public snapshot title"})
    mdm.item.state = "approved"
    mdm.item.save()
    mdm.client.force_login(mdm.owner)
    response = mdm.client.patch(url(mdm, f"items/{mdm.item.pk}"), {"version": 1, "title": "Private draft title"}, format="json")
    assert response.status_code == 200
    mdm.client.force_login(mdm.reader)
    if reaction == "like":
        response = mdm.client.put(f"/api/public/catalog/{publication.pk}/like/")
        assert response.status_code == 204
    else:
        response = mdm.client.post(f"/api/public/comments/{publication.pk}/", {"text": "Comment"}, format="json")
        assert response.status_code == 201
    notice = Notification.objects.get(user=mdm.owner)
    assert "Public snapshot title" in notice.text
    assert "Private draft title" not in notice.text


@pytest.mark.parametrize("legacy_suffix,want", [("согласована", "Ваша заявка на изделие согласована"), ("отклонена", "Ваша заявка на изделие отклонена"), ("проверяется", "Решение по вашей заявке на изделие")])
def test_legacy_request_notifications_do_not_serialize_private_titles(mdm, legacy_suffix, want):
    Notification.objects.create(user=mdm.reader, text=f"Заявка на «Private title» {legacy_suffix}")
    response = mdm.client.get("/api/notifications/")
    assert response.status_code == 200
    assert response.json()[0]["text"] == want


@pytest.mark.parametrize("prefix", ["Новая отметка «нравится» на публикации", "Новый комментарий к публикации"])
def test_legacy_reaction_notifications_rebuild_title_from_public_snapshot(mdm, prefix):
    publication = Publication.objects.create(org=mdm.org, item=mdm.item, publisher=mdm.owner, active=True, snapshot={"title": "Public title"})
    Notification.objects.create(user=mdm.reader, publication=publication, text=f"{prefix} «Private title»")
    response = mdm.client.get("/api/notifications/")
    assert response.status_code == 200
    assert response.json()[0]["text"] == f"{prefix} «Public title»"
