from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.models import (
    Asset, AssetVersion, Assignment, Audit, Collection, FieldDefinition, Item,
    Membership, Organization, Publication, Revision, Role, Taxon, User,
)


pytestmark = pytest.mark.django_db


@pytest.fixture
def env(settings):
    settings.REQUIRE_MFA = False
    settings.AV_REQUIRED = False
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}}
    owner = User.objects.create_user(username="governance-owner")
    reviewer = User.objects.create_user(username="governance-reviewer")
    org = Organization.objects.create(name="Студия")
    Membership.objects.create(org=org, user=owner, is_owner=True, clearance=2)
    Membership.objects.create(org=org, user=reviewer, is_owner=True, clearance=2)
    collection = Collection.objects.create(org=org, title="Осень")
    category = Taxon.objects.create(org=org, kind="category", name="Жакет")
    client = APIClient()
    client.force_login(owner)
    return SimpleNamespace(owner=owner, reviewer=reviewer, org=org,
                           collection=collection, category=category, client=client)


def path(env, suffix):
    return f"/api/orgs/{env.org.pk}/{suffix}/"


def item(env, code="MD-1", **kwargs):
    return Item.objects.create(org=env.org, collection=env.collection,
                               category=env.category, author=env.owner,
                               code=code, title=code, **kwargs)


def ready_photo(env, record, actor=None, clearance=None):
    asset = Asset.objects.create(org=env.org, item=record, kind="photo", title="Фото",
                                 clearance=record.clearance if clearance is None else clearance,
                                 author=actor or env.owner)
    return AssetVersion.objects.create(org=env.org, asset=asset, number=1,
                                        actor=actor or env.owner, file="test/photo.png",
                                        checksum="a" * 64, mime="image/png", size=42,
                                        state="ready")


def test_readiness_lists_all_missing_requirements_and_disables_submit(env):
    record = item(env)
    record.category = None
    record.save()
    FieldDefinition.objects.create(org=env.org, key="composition", label="Состав",
                                    type="text", required=True)
    response = env.client.get(path(env, f"items/{record.pk}/readiness"))
    assert response.status_code == 200, response.content
    result = response.json()
    assert {issue["field"] for issue in result["issues"]} == {
        "category", "data.custom.composition", "assets.photo"
    }
    assert result["can_submit"] is False
    assert result["next_action"] == "complete"
    assert all({"code", "field", "message"} <= set(issue) for issue in result["issues"])
    assert {check["key"] for check in result["checks"]} >= {"category", "photo", "custom.composition"}


def test_owner_can_review_in_a_one_person_organization(env):
    Membership.objects.filter(org=env.org, user=env.reviewer).delete()
    record = item(env)
    ready_photo(env, record)
    item_path = f"items/{record.pk}"
    assert env.client.get(path(env, f"{item_path}/readiness")).json()["next_action"] == "submit"
    submitted = env.client.post(path(env, f"{item_path}/workflow/submit"), {"version": 1}, format="json")
    assert submitted.status_code == 200
    ready = env.client.get(path(env, f"{item_path}/readiness")).json()
    assert ready["can_approve"] and ready["next_action"] == "review"
    queue = env.client.get(path(env, "workbench"), {"queue": "review"}).json()
    assert [row["id"] for row in queue["results"]] == [str(record.pk)]
    approved = env.client.post(path(env, f"{item_path}/workflow/approve"), {"version": 2}, format="json")
    assert approved.status_code == 200 and approved.json()["state"] == "approved"
    assert Audit.objects.get(org=env.org, action="item.approve").actor == env.owner


def test_collection_scoped_approver_can_approve_own_model_and_only_in_scope(env):
    membership = Membership.objects.get(org=env.org, user=env.reviewer)
    membership.is_owner = False
    membership.save(update_fields=["is_owner"])
    role = Role.objects.create(org=env.org, name="Scoped reviewer", collection=env.collection,
                              permissions=["catalog.read", "catalog.approve", "assets.read"])
    Assignment.objects.create(org=env.org, member=membership, role=role)
    record = item(env, state="review")
    record.author = env.reviewer
    record.save(update_fields=["author"])
    ready_photo(env, record, actor=env.reviewer)
    outside_collection = Collection.objects.create(org=env.org, title="Outside")
    outside = Item.objects.create(org=env.org, collection=outside_collection, author=env.reviewer,
                                  title="Outside", code="OUTSIDE", state="review", category=env.category)
    ready_photo(env, outside, actor=env.reviewer)
    env.client.force_login(env.reviewer)
    queue = env.client.get(path(env, "workbench"), {"queue": "review"}).json()
    assert [row["id"] for row in queue["results"]] == [str(record.pk)]
    assert env.client.post(path(env, f"items/{outside.pk}/workflow/approve"), {"version": 1}, format="json").status_code == 404
    assert env.client.post(path(env, f"items/{record.pk}/workflow/approve"), {"version": 1}, format="json").status_code == 200


def test_workbench_counts_full_dataset_and_paginates_tasks(env):
    for index in range(37):
        item(env, code=f"D-{index}")
    response = env.client.get(path(env, "workbench") + "?queue=prepare")
    assert response.status_code == 200, response.content
    result = response.json()
    assert result["count"] == result["counts"]["prepare"] == 37
    assert result["summary"] == {"total": 37, "draft": 37, "review": 0, "approved": 0, "archived": 0}
    assert len(result["results"]) == 30
    assert result["next"] is not None
    page_two = env.client.get(path(env, "workbench") + "?queue=prepare&page=2").json()
    assert len(page_two["results"]) == 7
    assert not {row["id"] for row in result["results"]} & {row["id"] for row in page_two["results"]}


def test_workbench_and_readiness_obey_collection_clearance_and_embargo(env):
    viewer = User.objects.create_user(username="scoped")
    member = Membership.objects.create(org=env.org, user=viewer, clearance=1, external=True)
    role = Role.objects.create(org=env.org, name="Scoped designer", collection=env.collection,
                                permissions=["catalog.read", "catalog.edit", "assets.read", "assets.edit"])
    Assignment.objects.create(org=env.org, member=member, role=role)
    visible = item(env, code="visible")
    secret = item(env, code="secret", clearance=2)
    embargo = item(env, code="embargo", embargo_until=timezone.now() + timedelta(days=1))
    other_collection = Collection.objects.create(org=env.org, title="Чужая коллекция")
    outside = Item.objects.create(org=env.org, collection=other_collection, category=env.category,
                                  author=env.owner, title="За пределами роли", code="outside")
    env.client.force_login(viewer)
    response = env.client.get(path(env, "workbench"))
    assert response.status_code == 200, response.content
    result = response.json()
    assert result["summary"]["total"] == result["counts"]["prepare"] == 1
    assert [row["id"] for row in result["results"]] == [str(visible.pk)]
    for hidden in [secret, embargo, outside]:
        assert env.client.get(path(env, f"items/{hidden.pk}/readiness")).status_code == 404
    assert "secret" not in response.content.decode()
    assert "outside" not in response.content.decode()


def test_expired_membership_cannot_read_governance(env):
    Membership.objects.filter(org=env.org, user=env.owner).update(expires_at=timezone.now() - timedelta(seconds=1))
    record = item(env)
    assert env.client.get(path(env, "workbench")).status_code == 404
    assert env.client.get(path(env, f"items/{record.pk}/readiness")).status_code == 404


def test_publication_state_excludes_live_and_scheduled_from_publish_queue(env):
    records = []
    for code in ["unpublished", "live", "scheduled", "withdrawn", "hidden"]:
        record = item(env, code=code, state="approved", approved_revision=1,
                      approved_data={"title": code, "code": code, "data": {}})
        ready_photo(env, record)
        records.append(record)
        if code != "unpublished":
            Publication.objects.create(org=env.org, item=record, publisher=env.owner,
                snapshot={"title": code}, active=code != "withdrawn",
                moderation_hidden=code == "hidden",
                scheduled_at=timezone.now() + timedelta(days=1) if code == "scheduled" else None)
    response = env.client.get(path(env, "workbench") + "?queue=publish")
    assert response.status_code == 200, response.content
    assert {row["code"] for row in response.json()["results"]} == {"unpublished", "withdrawn"}
    for record, status in zip(records, ["none", "live", "scheduled", "withdrawn", "hidden"]):
        result = env.client.get(path(env, f"items/{record.pk}/readiness")).json()
        assert result["publication"]["status"] == status
        if status == "hidden":
            assert result["can_publish"] is False
            photo = AssetVersion.objects.get(asset__item=record)
            rejected = env.client.post(path(env, f"items/{record.pk}/publish"),
                {"version": record.version, "assets": [str(photo.pk)]}, format="json")
            assert rejected.status_code == 409
            assert Publication.objects.get(item=record).moderation_hidden


def test_readiness_returns_rejection_note_without_asset_details(env):
    record = item(env)
    ready_photo(env, record, clearance=2)
    Revision.objects.create(org=env.org, item=record, number=2, data={"clearance": 1, "embargo_until": None},
                             actor=env.reviewer, decision="reject", note="Уточните состав")
    viewer = User.objects.create_user(username="catalog-only")
    member = Membership.objects.create(org=env.org, user=viewer, clearance=1)
    role = Role.objects.create(org=env.org, name="Reader", permissions=["catalog.read"])
    Assignment.objects.create(org=env.org, member=member, role=role)
    env.client.force_login(viewer)
    response = env.client.get(path(env, f"items/{record.pk}/readiness"))
    assert response.status_code == 200, response.content
    result = response.json()
    assert result["last_rejection"]["note"] == "Уточните состав"
    assert "test/photo.png" not in response.content.decode()
    assert "checksum" not in response.content.decode()
    assert result["can_submit"] is False
    assert result["can_approve"] is False
    assert result["can_publish"] is False


def test_final_quality_reports_every_blocker_without_changing_draft_rules(env):
    from core.services import quality
    from rest_framework.exceptions import ValidationError

    record = item(env)
    record.category = None
    FieldDefinition.objects.create(org=env.org, key="composition", label="Состав",
                                    type="text", required=True)
    quality(record)
    with pytest.raises(ValidationError) as rejected:
        quality(record, final=True)
    assert {issue["field"] for issue in rejected.value.detail} == {
        "category", "data.custom.composition", "assets.photo"
    }


def test_quality_accumulates_invalid_values_without_crashing(env):
    from core.services import quality
    from rest_framework.exceptions import ValidationError

    record = item(env)
    record.data = {"color": 42, "year": True, "materials": ["not-a-uuid"], "custom": []}
    with pytest.raises(ValidationError) as rejected:
        quality(record)
    assert {issue["field"] for issue in rejected.value.detail} == {
        "data.color", "data.year", "data.materials", "data.custom"
    }


def test_new_approved_revision_of_live_publication_returns_to_publish_queue(env):
    record = item(env, state="approved", approved_revision=4, approved_data={"title": "Новая ревизия"})
    ready_photo(env, record)
    publication = Publication.objects.create(org=env.org, item=record, publisher=env.owner,
                                              snapshot={"title": "Предыдущая ревизия"}, active=True)
    Audit.objects.create(org=env.org, actor=env.owner, action="publication.updated",
                         object_type="Publication", object_id=str(publication.pk), detail={"revision": 1})
    response = env.client.get(path(env, "workbench") + "?queue=publish")
    assert response.status_code == 200, response.content
    assert response.json()["count"] == 1
    assert response.json()["results"][0]["publication"]["needs_update"] is True


def test_mixed_collection_roles_do_not_offer_ungranted_actions(env):
    viewer = User.objects.create_user(username="mixed")
    membership = Membership.objects.create(org=env.org, user=viewer, clearance=2)
    edit_role = Role.objects.create(org=env.org, name="Edit here", collection=env.collection,
                                     permissions=["catalog.read", "catalog.edit", "assets.read"])
    other = Collection.objects.create(org=env.org, title="Только проверка")
    approve_role = Role.objects.create(org=env.org, name="Approve there", collection=other,
                                        permissions=["catalog.read", "catalog.approve", "assets.read"])
    for role in [edit_role, approve_role]:
        Assignment.objects.create(org=env.org, member=membership, role=role)
    draft = item(env, code="own-draft")
    ready_photo(env, draft)
    record = Item.objects.create(org=env.org, collection=other, category=env.category,
                                 author=env.owner, code="other-review", title="Проверить", state="review")
    ready_photo(env, record)
    cannot_edit = Item.objects.create(org=env.org, collection=other, category=env.category,
                                      author=env.owner, code="other-draft", title="Нельзя изменить")
    env.client.force_login(viewer)
    result = env.client.get(path(env, "workbench")).json()
    assert result["counts"] == {"prepare": 1, "review": 1, "publish": 0, "waiting": 1}
    assert {row["id"] for row in result["results"]} == {str(draft.pk), str(record.pk)}
    readiness = env.client.get(path(env, f"items/{cannot_edit.pk}/readiness")).json()
    assert readiness["can_edit"] is False
    assert readiness["can_submit"] is False


def test_publisher_mfa_requirement_is_visible_before_attempting_publish(env, settings):
    record = item(env, state="approved", approved_revision=1, approved_data={"title": "Жакет"})
    ready_photo(env, record)
    settings.REQUIRE_MFA = True
    response = env.client.get(path(env, f"items/{record.pk}/readiness"))
    assert response.status_code == 200, response.content
    result = response.json()
    assert result["can_publish"] is False
    assert "MFA" in result["waiting_reason"]


def test_required_false_and_zero_are_valid_and_non_object_data_never_crashes(env):
    from core.quality import quality_issues

    record = item(env)
    ready_photo(env, record)
    FieldDefinition.objects.create(org=env.org, key="original", label="Оригинал", type="boolean", required=True)
    FieldDefinition.objects.create(org=env.org, key="weight", label="Вес", type="number", required=True)
    record.data = {"custom": {"original": False, "weight": 0}}
    assert quality_issues(record, final=True) == []
    record.data = []
    assert {issue["field"] for issue in quality_issues(record, final=True)} == {
        "data", "data.custom.original", "data.custom.weight"
    }


def test_reviewer_can_return_record_when_new_required_field_blocks_approval(env):
    record = item(env, state="review")
    ready_photo(env, record)
    FieldDefinition.objects.create(org=env.org, key="composition", label="Состав", type="text", required=True)
    env.client.force_login(env.reviewer)
    result = env.client.get(path(env, f"items/{record.pk}/readiness")).json()
    assert result["can_review"] is True
    assert result["can_approve"] is False
    assert result["next_action"] == "review"
    queue = env.client.get(path(env, "workbench") + "?queue=review").json()
    assert queue["count"] == 1


def test_review_workbench_uses_bounded_queries_for_one_hundred_records(env, django_assert_max_num_queries):
    Item.objects.bulk_create([
        Item(org=env.org, collection=env.collection, category=env.category,
             author=env.owner, code=f"REVIEW-{index}", title=f"Проверка {index}", state="review")
        for index in range(100)
    ])
    env.client.force_login(env.reviewer)
    with django_assert_max_num_queries(19):
        response = env.client.get(path(env, "workbench") + "?queue=review")
    assert response.status_code == 200, response.content
    assert response.json()["counts"]["review"] == response.json()["count"] == 100
    assert len(response.json()["results"]) == 30


@pytest.mark.parametrize("can_read_assets", [False, True])
def test_governance_does_not_reveal_restricted_photo_existence(env, can_read_assets):
    viewer = User.objects.create_user(username=f"restricted-photo-{can_read_assets}")
    membership = Membership.objects.create(org=env.org, user=viewer, clearance=1)
    permissions = ["catalog.read", "catalog.edit", "assets.edit"]
    if can_read_assets:
        permissions.append("assets.read")
    role = Role.objects.create(org=env.org, name="Prepare visible data", permissions=permissions)
    Assignment.objects.create(org=env.org, member=membership, role=role)
    record = item(env)
    env.client.force_login(viewer)
    readiness_before = env.client.get(path(env, f"items/{record.pk}/readiness")).json()
    workbench_before = env.client.get(path(env, "workbench")).json()
    ready_photo(env, record, clearance=2)
    readiness_after = env.client.get(path(env, f"items/{record.pk}/readiness")).json()
    workbench_after = env.client.get(path(env, "workbench")).json()
    assert readiness_before == readiness_after
    assert workbench_before == workbench_after
    assert readiness_after["can_submit"] is False
    photo_check = next(check for check in readiness_after["checks"] if check["key"] == "photo")
    if not can_read_assets:
        assert photo_check["complete"] is None
        assert photo_check["status"] == "restricted"
        assert "прав" in photo_check["message"]
    else:
        assert photo_check["complete"] is False
        assert "доступн" in next(issue["message"] for issue in readiness_after["issues"] if issue["field"] == "assets.photo")


def test_assets_only_contributor_receives_upload_task_without_catalog_edit(env):
    viewer = User.objects.create_user(username="photographer")
    membership = Membership.objects.create(org=env.org, user=viewer, clearance=1)
    role = Role.objects.create(org=env.org, name="Photographer", collection=env.collection,
                                permissions=["catalog.read", "assets.read", "assets.edit"])
    Assignment.objects.create(org=env.org, member=membership, role=role)
    record = item(env)
    env.client.force_login(viewer)
    result = env.client.get(path(env, f"items/{record.pk}/readiness")).json()
    assert result["can_edit"] is False
    assert result["can_upload"] is True
    assert result["can_submit"] is False
    assert result["next_action"] == "upload"
    workbench = env.client.get(path(env, "workbench") + "?queue=prepare").json()
    assert workbench["count"] == 1
    assert workbench["results"][0]["id"] == str(record.pk)
    assert workbench["results"][0]["next_action"] == "upload"


def test_active_publisher_can_replace_publication_from_inactive_publisher(env):
    record = item(env, state="approved", approved_revision=1,
                  approved_data={"title": "Жакет", "code": "MD-1", "data": {}})
    photo = ready_photo(env, record)
    Publication.objects.create(org=env.org, item=record, publisher=env.owner,
                                snapshot={"title": "Жакет"}, active=True)
    env.owner.is_active = False
    env.owner.save(update_fields=["is_active"])
    env.client.force_login(env.reviewer)
    result = env.client.get(path(env, f"items/{record.pk}/readiness")).json()
    assert result["publication"]["status"] == "unavailable"
    assert result["can_publish"] is True
    assert result["next_action"] == "publish"
    workbench = env.client.get(path(env, "workbench") + "?queue=publish").json()
    assert workbench["count"] == 1
    published = env.client.post(path(env, f"items/{record.pk}/publish"),
                                {"version": record.version, "assets": [str(photo.pk)]}, format="json")
    assert published.status_code == 200, published.content
    refreshed = env.client.get(path(env, f"items/{record.pk}/readiness")).json()
    assert refreshed["publication"]["status"] == "live"


@pytest.mark.parametrize("can_read_assets", [False, True])
def test_publication_respects_publisher_file_access(env, can_read_assets):
    publisher = User.objects.create_user(username="scoped-publisher")
    membership = Membership.objects.create(org=env.org, user=publisher, clearance=1)
    permissions = ["catalog.read", "catalog.publish"]
    if can_read_assets:
        permissions.append("assets.read")
    role = Role.objects.create(org=env.org, collection=env.collection, name="Publisher", permissions=permissions)
    Assignment.objects.create(org=env.org, member=membership, role=role)
    record = item(env, state="approved", approved_revision=1,
                  approved_data={"title": "Жакет", "code": "MD-1", "data": {}})
    visible = ready_photo(env, record, clearance=1)
    restricted = ready_photo(env, record, clearance=2)
    endpoint = path(env, f"items/{record.pk}/publish")
    env.client.force_login(publisher)

    blocked = env.client.post(endpoint, {"version": 1, "assets": [str(visible.pk), str(restricted.pk)]}, format="json")
    assert blocked.status_code == (400 if can_read_assets else 404)
    assert not Publication.objects.filter(item=record).exists()

    response = env.client.post(endpoint, {"version": 1, "assets": [str(visible.pk)]}, format="json")
    assert response.status_code == (200 if can_read_assets else 404), response.content
    if can_read_assets:
        assert list(Publication.objects.get(item=record).assets.all()) == [visible]


@pytest.fixture
def merged_review(env):
    source = item(env, code="MERGE-SOURCE")
    ready_photo(env, source, actor=env.reviewer)
    target = item(env, code="MERGE-TARGET")
    ready_photo(env, target)
    submitted = env.client.post(path(env, f"items/{target.pk}/workflow/submit"),
                                {"version": target.version}, format="json")
    assert submitted.status_code == 200, submitted.content
    env.client.force_login(env.reviewer)
    approved = env.client.post(path(env, f"items/{target.pk}/workflow/approve"),
                               {"version": submitted.json()["version"]}, format="json")
    assert approved.status_code == 200, approved.content
    env.client.force_login(env.owner)
    merged = env.client.post(path(env, f"items/{source.pk}/merge"),
                             {"version": source.version, "target": str(target.pk)}, format="json")
    assert merged.status_code == 200, merged.content
    target.refresh_from_db()
    submitted = env.client.post(path(env, f"items/{target.pk}/workflow/submit"),
                                {"version": target.version}, format="json")
    assert submitted.status_code == 200, submitted.content
    target.refresh_from_db()
    return target


def test_merged_draft_remains_reviewable_by_the_file_contributor(env, merged_review):
    env.client.force_login(env.reviewer)
    ready = env.client.get(path(env, f"items/{merged_review.pk}/readiness")).json()
    assert ready["can_approve"] and ready["next_action"] == "review"
    response = env.client.post(path(env, f"items/{merged_review.pk}/workflow/approve"),
                               {"version": merged_review.version}, format="json")
    assert response.status_code == 200, response.content
    assert response.json()["state"] == "approved"
