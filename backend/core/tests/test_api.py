import io, json, struct, tempfile
import pytest
from PIL import Image
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from core.models import *
from core.views import seed_roles
from core.files import validate_glb
from rest_framework.exceptions import ValidationError

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def settings_override(settings):
    settings.REQUIRE_MFA = False
    settings.AV_REQUIRED = False
    settings.MEDIA_ROOT = tempfile.mkdtemp()
    settings.CACHES = {
        "default": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}
    }


@pytest.fixture
def env():
    u = User.objects.create_user(
        username="owner", email="owner@example.test", password="test-long-secret123"
    )
    other = User.objects.create_user(username="reviewer", email="review@example.test")
    org = Organization.objects.create(name="Studio A")
    org2 = Organization.objects.create(name="Studio B")
    Membership.objects.create(org=org, user=u, is_owner=True, clearance=2)
    Membership.objects.create(org=org, user=other, is_owner=True, clearance=2)
    c = Collection.objects.create(org=org, title="Коллекция")
    c2 = Collection.objects.create(org=org2, title="Чужая")
    cat = Taxon.objects.create(org=org, kind="category", name="Жакет")
    i = Item.objects.create(
        org=org, collection=c, code="MD-1", title="Жакет", author=u, category=cat
    )
    cl = APIClient()
    cl.force_login(u)
    return cl, u, other, org, org2, c, c2, cat, i


def url(org, s):
    return f"/api/orgs/{org.pk}/{s}/"


def photo():
    b = io.BytesIO()
    Image.new("RGB", (30, 30), "blue").save(b, "PNG")
    b.name = "photo.png"
    b.seek(0)
    return b


def test_organization_isolation(env):
    cl, u, v, o, o2, c, c2, cat, i = env
    assert cl.get(url(o2, "items")).status_code == 404
    r = cl.post(
        url(o, "items"),
        {"collection": str(c2.pk), "code": "hack", "title": "Leak"},
        format="json",
    )
    assert r.status_code == 400
    assert cl.get(url(o, "items")).json()["count"] == 1


def test_owner_can_approve_and_publish_own_item_with_required_photo(env):
    cl, u, v, o, o2, c, c2, cat, i = env
    assert (
        cl.post(
            url(o, f"items/{i.pk}/workflow/submit"), {"version": 1}, format="json"
        ).status_code
        == 400
    )
    r = cl.post(
        url(o, f"items/{i.pk}/assets"),
        {"kind": "photo", "file": photo()},
        format="multipart",
    )
    assert r.status_code == 201, r.content
    ver = r.json()["id"]
    assert (
        cl.post(
            url(o, f"items/{i.pk}/workflow/submit"), {"version": 1}, format="json"
        ).status_code
        == 200
    )
    assert (
        cl.post(
            url(o, f"items/{i.pk}/workflow/approve"), {"version": 2}, format="json"
        ).status_code
        == 200
    )
    r = cl.post(
        url(o, f"items/{i.pk}/publish"), {"version": 3, "assets": [ver]}, format="json"
    )
    assert r.status_code == 200, r.content
    anon = APIClient()
    p = anon.get("/api/public/catalog/").json()["results"][0]
    assert "data" not in p and "clearance" not in p
    assert anon.get(f"/api/public/files/{ver}/?download=1").status_code == 403
    assert anon.get(f"/api/public/files/{ver}/").status_code == 200
    assert anon.get(f"/api/files/{ver}/").status_code == 403
    assert anon.put(f"/api/public/catalog/{p['id']}/like/").status_code == 403
    assert cl.put(f"/api/public/catalog/{p['id']}/like/").status_code == 204
    assert cl.put(f"/api/public/catalog/{p['id']}/like/").status_code == 204
    assert Like.objects.count() == 1


def test_conflict_and_bad_uuid(env):
    cl, u, v, o, o2, c, c2, cat, i = env
    r = cl.patch(
        url(o, f"items/{i.pk}"), {"version": 1, "title": "Новое"}, format="json"
    )
    assert r.status_code == 200, r.content
    stale = cl.patch(
        url(o, f"items/{i.pk}"), {"version": 1, "title": "Старое"}, format="json"
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "stale_version"
    i.refresh_from_db()
    assert i.title == "Новое"
    assert (
        cl.patch(
            url(o, f"items/{i.pk}"),
            {"version": 2, "category": "not-uuid"},
            format="json",
        ).status_code
        == 400
    )


def test_tenant_role_assignment(env):
    cl, u, v, o, o2, c, c2, cat, i = env
    r = cl.post(
        url(o, "roles"),
        {"name": "Роль", "permissions": ["catalog.read"], "collection": str(c2.pk)},
        format="json",
    )
    assert r.status_code == 400
    r = cl.post(
        url(o, "roles"), {"name": "Нельзя", "permissions": ["superuser"]}, format="json"
    )
    assert r.status_code == 400
    r = cl.post(
        url(o, "roles"),
        {"name": "Нельзя", "permissions": ["members.manage"], "collection": str(c.pk)},
        format="json",
    )
    assert r.status_code == 400


def test_mfa_enforced(env, settings):
    cl, u, v, o, o2, c, c2, cat, i = env
    settings.REQUIRE_MFA = True
    assert (
        cl.post(
            url(o, "roles"),
            {"name": "Роль", "permissions": ["catalog.read"]},
            format="json",
        ).status_code
        == 403
    )


def test_inventory_idempotency(env):
    cl, u, v, o, o2, c, c2, cat, i = env
    i.approved_revision = 1
    i.save()
    ins = Instance.objects.create(org=o, item=i, inventory_no="INV-1")
    due = (timezone.now() + timezone.timedelta(days=1)).isoformat()
    data = {"version": 1, "recipient": "Анна", "purpose": "Съёмка", "due_at": due}
    path = url(o, f"instances/{ins.pk}/operations/issue")
    first = cl.post(path, data, format="json", HTTP_IDEMPOTENCY_KEY="one")
    assert first.status_code == 200, first.content
    assert (
        cl.post(path, data, format="json", HTTP_IDEMPOTENCY_KEY="one").json()
        == first.json()
    )
    assert (
        cl.post(path, data, format="json", HTTP_IDEMPOTENCY_KEY="two").status_code
        == 409
    )
    assert Loan.objects.filter(returned_at__isnull=True).count() == 1


def test_taxon_cycle(env):
    cl, u, v, o, o2, c, c2, cat, i = env
    assert (
        cl.patch(
            url(o, f"taxons/{cat.pk}"), {"parent": str(cat.pk)}, format="json"
        ).status_code
        == 400
    )


def test_csv_dryrun(env):
    cl, u, v, o, o2, c, c2, cat, i = env
    f = io.BytesIO(b"code,title\nNEW,New\n")
    f.name = "data.csv"
    assert (
        cl.post(
            url(o, "import"), {"collection": str(c.pk), "file": f}, format="multipart"
        ).json()["committed"]
        is False
    )
    assert Item.objects.count() == 1


def test_no_public_drafts(env):
    cl, u, v, o, o2, c, c2, cat, i = env
    assert APIClient().get("/api/public/catalog/").json()["count"] == 0
    assert cl.get(url(o2, "members")).status_code == 404


def test_collection_role_and_clearance(env):
    cl, u, v, o, o2, c, c2, cat, i = env
    m = Membership.objects.get(user=v, org=o)
    m.is_owner = False
    m.clearance = 0
    m.save()
    r = Role.objects.create(
        org=o, collection=c, name="Reader", permissions=["catalog.read"]
    )
    Assignment.objects.create(org=o, member=m, role=r)
    cl.force_login(v)
    assert cl.get(url(o, "items")).json()["count"] == 0
    i.clearance = 0
    i.save()
    assert cl.get(url(o, "items")).json()["count"] == 1
    assert (
        cl.patch(
            url(o, f"items/{i.pk}"), {"version": 1, "title": "x"}, format="json"
        ).status_code
        == 404
    )
    m.active = False
    m.save()
    assert cl.get(url(o, "items")).status_code == 404


def test_glb_external_uri():
    d = json.dumps(
        {"asset": {"version": "2.0"}, "buffers": [{"uri": "https://attacker.invalid/"}]}
    ).encode()
    d += b" " * ((-len(d)) % 4)
    glb = (
        struct.pack("<III", 0x46546C67, 2, 20 + len(d))
        + struct.pack("<II", len(d), 0x4E4F534A)
        + d
    )
    with pytest.raises(ValidationError):
        validate_glb(glb)


def test_upload_invalid_photo(env):
    cl, u, v, o, o2, c, c2, cat, i = env
    f = io.BytesIO(b"<script>alert(1)</script>")
    f.name = "evil.jpg"
    assert (
        cl.post(
            url(o, f"items/{i.pk}/assets"),
            {"kind": "photo", "file": f},
            format="multipart",
        ).status_code
        == 400
    )


def test_anonymous_csrf_and_authenticated_csrf(env):
    cl, u, v, o, o2, c, c2, cat, i = env
    browser = APIClient(enforce_csrf_checks=True)
    browser.force_login(u)
    assert (
        browser.post(
            url(o, "collections"), {"title": "CSRF"}, format="json"
        ).status_code
        == 403
    )
    token = browser.get("/api/session/").json()["csrf"]
    assert (
        browser.post(
            url(o, "collections"),
            {"title": "CSRF"},
            format="json",
            HTTP_X_CSRFTOKEN=token,
        ).status_code
        == 201
    )


def test_forbidden_source_delegation(env):
    cl, u, v, o, o2, c, c2, cat, i = env
    m = Membership.objects.get(user=v, org=o)
    m.is_owner = False
    m.save()
    r = Role.objects.create(
        org=o, name="Delegate", permissions=["roles.manage", "catalog.read"]
    )
    Assignment.objects.create(org=o, member=m, role=r)
    cl.force_login(v)
    assert cl.post(
        url(o, "roles"),
        {"name": "Elevated", "permissions": ["catalog.publish"]},
        format="json",
    ).status_code in [403, 404]


def test_embargo_external_and_expired(env):
    cl, u, v, o, o2, c, c2, cat, i = env
    m = Membership.objects.get(user=v, org=o)
    m.external = True
    m.save()
    i.embargo_until = timezone.now() + timezone.timedelta(days=2)
    i.save()
    cl.force_login(v)
    assert cl.get(url(o, "items")).json()["count"] == 0
    m.external = False
    m.expires_at = timezone.now() - timezone.timedelta(seconds=1)
    m.save()
    assert cl.get(url(o, "items")).status_code == 404


def test_report_moderation_and_public_snapshot(env):
    cl, u, v, o, o2, c, c2, cat, i = env
    p = Publication.objects.create(
        org=o, item=i, publisher=u, snapshot={"title": "Public"}, active=True
    )
    r = cl.post(f"/api/public/comments/{p.pk}/", {"text": "Мнение"}, format="json")
    assert r.status_code == 201
    cid = r.json()["id"]
    assert (
        cl.post(f"/api/comments/{cid}/", {"reason": "Спам"}, format="json").status_code
        == 201
    )
    reports = cl.get(url(o, "moderation")).json()
    assert len(reports["comments"]) == 1
    assert (
        cl.post(
            url(o, "moderation"),
            {"id": reports["comments"][0]["id"], "hide": True},
            format="json",
        ).status_code
        == 204
    )
    assert APIClient().get(f"/api/public/comments/{p.pk}/").json() == []
    p.active = False
    p.save()
    assert APIClient().get(f"/api/public/catalog/{p.pk}/").status_code == 404


def test_reservations_overlap_and_cancellation(env):
    cl, u, v, o, o2, c, c2, cat, i = env
    ins = Instance.objects.create(org=o, item=i, inventory_no="R-1")
    d = {
        "starts_at": (timezone.now() + timezone.timedelta(hours=1)).isoformat(),
        "ends_at": (timezone.now() + timezone.timedelta(hours=3)).isoformat(),
    }
    path = url(o, f"instances/{ins.pk}/reserve")
    r = cl.post(path, d, format="json")
    assert r.status_code == 201
    assert cl.post(path, d, format="json").status_code == 409
    assert (
        cl.post(
            url(o, f"reservations/{r.json()['id']}/cancel"), {}, format="json"
        ).status_code
        == 204
    )
    assert cl.post(path, d, format="json").status_code == 201


def test_revisions_keep_public_snapshot(env):
    cl, u, v, o, o2, c, c2, cat, i = env
    i.state = "approved"
    i.approved_revision = 1
    i.approved_data = {"title": "Approved"}
    i.save()
    p = Publication.objects.create(
        org=o, item=i, publisher=u, snapshot={"title": "Published"}, active=True
    )
    assert (
        cl.patch(
            url(o, f"items/{i.pk}"),
            {"version": 1, "title": "Private draft"},
            format="json",
        ).status_code
        == 200
    )
    assert (
        APIClient().get(f"/api/public/catalog/{p.pk}/").json()["title"] == "Published"
    )


def test_glb_malformed_asset():
    for asset in [None, [], 7, "2.0"]:
        data = json.dumps({"asset": asset}).encode()
        data += b" " * ((-len(data)) % 4)
        glb = (
            struct.pack("<III", 0x46546C67, 2, 20 + len(data))
            + struct.pack("<II", len(data), 0x4E4F534A)
            + data
        )
        with pytest.raises(ValidationError):
            validate_glb(glb)


def test_clamav_fail_closed(settings):
    from core.files import scan

    settings.AV_REQUIRED = True
    settings.CLAMD_HOST = "127.0.0.1"
    settings.CLAMD_PORT = 1
    with pytest.raises(ValidationError):
        scan(b"test")


def test_audit_cannot_update(env):
    cl, u, v, o, o2, c, c2, cat, i = env
    event = Audit.objects.create(
        org=o, actor=u, action="test", object_type="Item", object_id=str(i.pk)
    )
    event.action = "overwrite"
    with pytest.raises(ValueError):
        event.save()


def test_application_approval_requires_staff(env):
    cl, u, v, o, o2, c, c2, cat, i = env
    a = Application.objects.create(user=u, name="New", description="Studio")
    assert (
        cl.post(
            f"/api/applications/{a.pk}/review/", {"decision": "approve"}, format="json"
        ).status_code
        == 403
    )
    u.is_staff = True
    u.save()
    assert (
        cl.post(
            f"/api/applications/{a.pk}/review/", {"decision": "approve"}, format="json"
        ).status_code
        == 403
    )
    from django.contrib.auth.models import Permission

    u.user_permissions.add(Permission.objects.get(codename="review_organizations"))
    assert (
        cl.post(
            f"/api/applications/{a.pk}/review/", {"decision": "approve"}, format="json"
        ).status_code
        == 200
    )
    assert Membership.objects.get(org__application=a, user=u).is_owner


def grant_platform(user, *codes):
    from django.contrib.auth.models import Permission

    user.user_permissions.add(
        *Permission.objects.filter(content_type__app_label="core", codename__in=codes)
    )


def make_publication(env):
    cl, u, v, o, o2, c, c2, cat, i = env
    p = Publication.objects.create(
        org=o,
        item=i,
        publisher=u,
        active=True,
        snapshot={"title": i.title, "code": i.code, "organization": o.name},
    )
    from django.core.files.base import ContentFile

    a = Asset.objects.create(org=o, item=i, kind="photo", title="Фото", author=u)
    av = AssetVersion.objects.create(
        org=o,
        asset=a,
        number=1,
        file=ContentFile(photo().read(), name="test.png"),
        checksum="a" * 64,
        size=100,
        mime="image/png",
        state="ready",
        actor=u,
    )
    p.assets.add(av)
    return p, av


def test_profile_whitelist_and_validation(env):
    cl, u, *_ = env
    assert APIClient().get("/api/profile/").status_code == 403
    for data in [
        {"is_staff": True},
        {"website": "javascript:alert(1)"},
        {"website": "https://"},
    ]:
        assert cl.patch("/api/profile/", data, format="json").status_code == 400
    r = cl.patch(
        "/api/profile/",
        {"display_name": "Анна", "bio": "Дизайнер", "website": "https://example.org"},
        format="json",
    )
    assert r.status_code == 200, r.content
    u.refresh_from_db()
    assert u.display_name == "Анна" and not u.is_staff


def test_platform_permissions_are_not_tenant_or_staff(env):
    cl, u, *_ = env
    assert cl.get("/api/platform/overview/").status_code == 403
    u.is_staff = True
    u.save()
    assert cl.get("/api/platform/publications/").status_code == 403
    grant_platform(u, "moderate_platform")
    assert cl.get("/api/platform/publications/").status_code == 200
    assert cl.get("/api/platform/users/").status_code == 403
    assert cl.get("/api/session/").json()["user"]["platform_permissions"] == [
        "moderate_platform"
    ]


def test_platform_mfa_required(env, settings):
    cl, u, *_ = env
    grant_platform(u, "moderate_platform")
    settings.REQUIRE_MFA = True
    assert cl.get("/api/platform/publications/").status_code == 403


def test_publication_reports_hide_files_restore_and_audit(env):
    cl, u, *_ = env
    p, av = make_publication(env)
    anon = APIClient()
    assert "code" not in anon.get(f"/api/public/catalog/{p.pk}/").json()
    assert (
        anon.post(
            f"/api/public/catalog/{p.pk}/report/", {"reason": "спам"}, format="json"
        ).status_code
        == 403
    )
    for _ in range(2):
        assert (
            cl.post(
                f"/api/public/catalog/{p.pk}/report/",
                {"reason": "Нарушение"},
                format="json",
            ).status_code
            == 201
        )
    assert PublicationReport.objects.count() == 1
    path = f"/api/platform/publications/{p.pk}/action/"
    assert (
        cl.post(
            path, {"action": "hide", "reason": "проверка"}, format="json"
        ).status_code
        == 403
    )
    grant_platform(u, "moderate_platform")
    assert (
        cl.post(
            path, {"action": "hide", "reason": "проверка"}, format="json"
        ).status_code
        == 204
    )
    assert anon.get(f"/api/public/catalog/{p.pk}/").status_code == 404
    assert anon.get(f"/api/public/files/{av.pk}/").status_code == 404
    assert anon.get("/api/public/catalog/").json()["count"] == 0
    assert cl.get(f"/api/platform/files/{av.pk}/").status_code == 200
    assert not PublicationReport.objects.filter(resolved=False).exists()
    assert PlatformEvent.objects.count() == 1
    assert (
        cl.post(
            path, {"action": "restore", "reason": "Допустимо"}, format="json"
        ).status_code
        == 204
    )
    assert anon.get(f"/api/public/files/{av.pk}/").status_code == 200
    Publication.objects.filter(pk=p.pk).update(active=False)
    assert (
        cl.post(
            path, {"action": "restore", "reason": "Допустимо"}, format="json"
        ).status_code
        == 204
    )
    assert anon.get(f"/api/public/catalog/{p.pk}/").status_code == 404


def test_platform_preview_cannot_read_unpublished_asset(env):
    cl, u, v, o, *_ = env
    p, av = make_publication(env)
    grant_platform(u, "moderate_platform")
    from django.core.files.base import ContentFile

    private = AssetVersion.objects.create(
        org=o,
        asset=av.asset,
        number=2,
        file=ContentFile(photo().read(), name="private.png"),
        checksum="b" * 64,
        size=100,
        mime="image/png",
        state="ready",
        actor=u,
    )
    assert cl.get(f"/api/platform/files/{private.pk}/").status_code == 404


def test_comment_moderation_respects_author_deletion(env):
    cl, u, v, *_ = env
    p, av = make_publication(env)
    c = Comment.objects.create(user=v, publication=p, text="Мнение")
    Report.objects.create(user=u, comment=c, reason="Жалоба")
    grant_platform(u, "moderate_platform")
    path = f"/api/platform/comments/{c.pk}/action/"
    assert (
        cl.post(
            path, {"action": "hide", "reason": "Нарушение"}, format="json"
        ).status_code
        == 204
    )
    assert APIClient().get(f"/api/public/comments/{p.pk}/").json() == []
    Comment.objects.filter(pk=c.pk).update(hidden=True)
    assert (
        cl.post(
            path, {"action": "restore", "reason": "Проверено"}, format="json"
        ).status_code
        == 204
    )
    assert APIClient().get(f"/api/public/comments/{p.pk}/").json() == []
    assert not Report.objects.filter(resolved=False).exists()


def test_ban_revokes_access_and_does_not_auto_restore_content(env):
    cl, u, v, *_ = env
    p, av = make_publication(env)
    grant_platform(v, "manage_platform_users")
    victim = APIClient()
    victim.force_login(u)
    Comment.objects.create(user=u, publication=p, text="Текст")
    cl.force_login(v)
    assert (
        cl.post(
            f"/api/platform/users/{v.pk}/action/",
            {"action": "ban", "reason": "нет"},
            format="json",
        ).status_code
        == 403
    )
    path = f"/api/platform/users/{u.pk}/action/"
    assert (
        cl.post(
            path, {"action": "ban", "reason": "Нарушение правил"}, format="json"
        ).status_code
        == 204
    )
    assert victim.get("/api/profile/").status_code == 403
    assert APIClient().get(f"/api/public/catalog/{p.pk}/").status_code == 404
    assert (
        cl.post(
            path, {"action": "unban", "reason": "Проверено"}, format="json"
        ).status_code
        == 204
    )
    assert APIClient().get(f"/api/public/catalog/{p.pk}/").status_code == 404
    assert PlatformEvent.objects.filter(action="user.ban").count() == 1


def test_republishing_does_not_bypass_platform_hold(env):
    cl, u, v, o, o2, c, c2, cat, i = env
    p, av = make_publication(env)
    i.state = "approved"
    i.approved_data = {"title": i.title, "code": i.code, "data": {}}
    i.save()
    Publication.objects.filter(pk=p.pk).update(
        moderation_hidden=True, moderation_reason="Проверка"
    )
    r = cl.post(
        url(o, f"items/{i.pk}/publish"),
        {"version": i.version, "assets": [str(av.pk)]},
        format="json",
    )
    assert r.status_code == 409, r.content
    p.refresh_from_db()
    assert (
        p.moderation_hidden
        and APIClient().get(f"/api/public/catalog/{p.pk}/").status_code == 404
    )
    assert p.moderation_reason == "Проверка"


def test_platform_event_append_only_and_recorded_session_revocation(env):
    from allauth.usersessions.models import UserSession
    from django.contrib.sessions.models import Session

    cl, u, v, *_ = env
    victim = APIClient()
    victim.force_login(u)
    key = victim.session.session_key
    UserSession.objects.get_or_create(
        session_key=key, defaults={"user": u, "ip": "127.0.0.1", "user_agent": "test"}
    )
    grant_platform(v, "manage_platform_users")
    cl.force_login(v)
    assert (
        cl.post(
            f"/api/platform/users/{u.pk}/action/",
            {"action": "ban", "reason": "Нарушение"},
            format="json",
        ).status_code
        == 204
    )
    assert not Session.objects.filter(session_key=key).exists()
    e = PlatformEvent.objects.get(action="user.ban")
    with pytest.raises(ValueError):
        e.save()
    with pytest.raises(ValueError):
        e.delete()
