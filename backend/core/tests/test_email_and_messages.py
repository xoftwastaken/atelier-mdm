import re
import uuid

import pytest
from allauth.account.models import EmailAddress
from django.conf import settings as django_settings
from django.contrib.auth.models import Permission
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import NoReverseMatch, reverse
from rest_framework.test import APIClient

from core.models import Assignment, Capsule, Collection, Instance, Item, Look, LookItem, Membership, Organization, Publication, Role, User

pytestmark = pytest.mark.django_db


def code_from_email():
    return next(line.strip() for line in mail.outbox[-1].body.splitlines()
                if re.fullmatch(r"[A-Z0-9-]{4,12}", line.strip()))


def test_required_name_email_codes_and_no_alternative_login(client, settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    credentials = {"email": "visitor@example.test", "password1": "New-sample-secret-2026",
                   "password2": "New-sample-secret-2026"}
    assert client.post(reverse("account_signup"), credentials).status_code == 200
    assert not User.objects.filter(email=credentials["email"]).exists()
    response = client.post(reverse("account_signup"), {**credentials, "username": "fashion_reader"})
    assert response.status_code == 302, response.content
    assert not EmailAddress.objects.get(email=credentials["email"]).verified
    page = client.get(reverse("account_email_verification_sent"))
    assert "Код действителен в течение 10 минут." in page.content.decode()
    assert "демо-почте" not in page.content.decode()
    assert client.post(reverse("account_email_verification_sent"), {"code": code_from_email()}).status_code == 302
    assert EmailAddress.objects.get(email=credentials["email"]).verified

    client.logout()
    assert client.post(reverse("account_reset_password"), {"email": credentials["email"]}).status_code == 302
    assert client.post(reverse("account_confirm_password_reset_code"), {"code": code_from_email()}).status_code == 302
    new_password = "Different-sample-secret-2026"
    assert client.post(reverse("account_complete_password_reset"), {
        "password1": new_password, "password2": new_password,
    }).status_code == 302
    assert User.objects.get(email=credentials["email"]).check_password(new_password)
    assert client.post(reverse("account_login"), {
        "login": credentials["email"], "password": new_password,
    }).status_code == 302
    assert client.session.get("_auth_user_id")

    for name in ("account_change_phone", "socialaccount_connections"):
        with pytest.raises(NoReverseMatch):
            reverse(name)


def test_new_organization_can_publish_its_first_model(settings, tmp_path):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.MEDIA_ROOT = str(tmp_path)
    settings.REQUIRE_MFA = False
    settings.AV_REQUIRED = False
    owner, admin, reviewer, visitor = (APIClient() for _ in range(4))
    email = "first-house@example.test"
    password = "Local-test-password-4026"
    assert owner.post(reverse("account_signup"), {
        "username": "first_house", "email": email, "password1": password, "password2": password,
    }).status_code == 302
    assert owner.post(reverse("account_email_verification_sent"), {"code": code_from_email()}).status_code == 302
    if not owner.get("/api/session/").json()["user"]:
        owner.post(reverse("account_login"), {"login": email, "password": password})
    application = owner.post("/api/applications/", {
        "name": "Новый модный дом", "description": "Первая коллекция для показа",
    }, format="json")
    assert application.status_code == 201, application.content
    request_id = application.json()["id"]
    assert owner.get("/api/applications/?own=1").json()[0]["organization_id"] is None
    platform_admin = User.objects.create_user(username="platform_rehearsal")
    platform_admin.user_permissions.add(Permission.objects.get(content_type__app_label="core", codename="review_organizations"))
    admin.force_login(platform_admin)
    assert admin.post(f"/api/applications/{request_id}/review/", {"decision": "approve"}, format="json").status_code == 200
    organization_id = owner.get("/api/applications/?own=1").json()[0]["organization_id"]
    assert organization_id == owner.get("/api/session/").json()["organizations"][0]["id"]
    base = f"/api/orgs/{organization_id}/"
    collection = owner.post(base + "collections/", {"title": "Первый показ"}, format="json").json()
    category = owner.post(base + "taxons/", {"kind": "category", "name": "Верхняя одежда"}, format="json").json()
    created = owner.post(base + "items/", {
        "collection": collection["id"], "category": category["id"], "code": "FIRST-1", "title": "Жакет",
    }, format="json")
    assert created.status_code == 201, created.content
    item = created.json()
    path = base + f"items/{item['id']}/"
    assert not owner.get(path + "readiness/").json()["can_submit"]
    photo = owner.post(path + "assets/", {
        "kind": "photo",
        "file": SimpleUploadedFile("jacket.jpg", (django_settings.BASE_DIR / "demo/jacket.jpg").read_bytes(), "image/jpeg"),
    }, format="multipart")
    assert photo.status_code == 201, photo.content
    peer = User.objects.create_user(username="first_house_reviewer", email="peer@example.test")
    EmailAddress.objects.create(user=peer, email=peer.email, primary=True, verified=True)
    role = Role.objects.get(org_id=organization_id, name="Согласующий")
    assert owner.post(base + "invite/", {"email": peer.email, "role": str(role.pk)}, format="json").status_code == 201
    token = re.search(r"token=([\w-]+)", mail.outbox[-1].body).group(1)
    reviewer.force_login(peer)
    assert reviewer.post("/api/invitations/accept/", {"token": token}, format="json").status_code == 200
    review = owner.post(path + "workflow/submit/", {"version": item["version"]}, format="json").json()
    assert owner.get(path + "readiness/").json()["can_approve"]
    approved = reviewer.post(path + "workflow/approve/", {"version": review["version"]}, format="json")
    assert approved.status_code == 200, approved.content
    published = owner.post(path + "publish/", {
        "version": approved.json()["version"], "assets": [photo.json()["id"]],
    }, format="json")
    assert published.status_code == 200, published.content
    public = visitor.get(f"/api/public/catalog/{published.json()['id']}/").json()
    assert public["title"] == "Жакет"
    assert visitor.get(public["assets"][0]["url"]).status_code == 200


@pytest.fixture
def house():
    owner = User.objects.create_user(username="house_owner", email="house@example.test")
    visitor = User.objects.create_user(username="guest_visitor", email="guest@example.test")
    employee = User.objects.create_user(username="house_staff", email="staff@example.test")
    org = Organization.objects.create(name="Maison")
    Membership.objects.create(org=org, user=owner, is_owner=True)
    membership = Membership.objects.create(org=org, user=employee)
    collection = Collection.objects.create(org=org, title="Spring")
    item = Item.objects.create(org=org, collection=collection, author=owner, code="AT-100", title="Coat")
    Publication.objects.create(org=org, item=item, publisher=owner, active=True, snapshot={"title": "Coat"})
    return org, owner, visitor, employee, membership


def test_dialog_scope_reply_and_read_marker(house):
    org, owner, visitor, employee, membership = house
    client = APIClient()
    request = {"organization": org.pk, "text": "  Можно записаться на примерку?  ", "client_id": uuid.uuid4()}
    assert client.post("/api/messages/", request, format="json").status_code == 403
    client.force_login(visitor)
    sent = client.post("/api/messages/", request, format="json")
    assert sent.status_code == 201, sent.json()
    thread = sent.json()["id"]
    assert client.post("/api/messages/", request, format="json").status_code == 200
    assert client.post("/api/messages/", {**request, "text": "Другое"}, format="json").status_code == 409
    personal = f"/api/messages/{thread}/"
    team = f"/api/orgs/{org.pk}/messages/"
    assert len(client.get(personal).json()["messages"]) == 1
    assert client.get(team).status_code == 404

    client.force_login(employee)
    assert client.get(personal).status_code == 404
    assert client.get(team).status_code == 404
    role = Role.objects.create(org=org, name="Переписка", permissions=["messages.manage"])
    Assignment.objects.create(org=org, member=membership, role=role)
    rows = client.get(team).json()["results"]
    assert rows[0]["unread"] is True
    assert visitor.email not in str(rows)
    assert client.post(f"{team}{thread}/read/", {"message": sent.json()["message"]["id"]}, format="json").status_code == 204
    assert client.get(team).json()["results"][0]["unread"] is False
    reply = client.post(f"{team}{thread}/", {
        "text": "Да, напишите удобную дату.", "client_id": uuid.uuid4(),
    }, format="json")
    assert reply.status_code == 201
    assert reply.json()["message"]["from_house"] is True

    client.force_login(visitor)
    assert client.get("/api/messages/").json()["results"][0]["unread"] is True
    assert client.get(personal).json()["messages"][-1]["text"] == "Да, напишите удобную дату."

    membership.active = False
    membership.save(update_fields=["active"])
    client.force_login(employee)
    assert client.get(f"{team}{thread}/").status_code == 404
    client.force_login(owner)
    assert client.get(f"{team}{thread}/").status_code == 200


def test_house_inbox_and_personal_inbox_stay_separate_for_the_same_employee(house):
    org, owner, visitor, employee, membership = house
    role = Role.objects.create(org=org, name="Входящие", permissions=["messages.manage"])
    Assignment.objects.create(org=org, member=membership, role=role)
    other_house = Organization.objects.create(name="Другой дом")
    collection = Collection.objects.create(org=other_house, title="Вторая коллекция")
    item = Item.objects.create(org=other_house, collection=collection, title="Модель", code="OTHER", author=owner)
    Publication.objects.create(org=other_house, item=item, publisher=owner, active=True, snapshot={"title": "Модель"})
    client = APIClient()
    client.force_login(visitor)
    incoming = client.post("/api/messages/", {
        "organization": str(org.pk), "text": "Вопрос для вашей команды", "client_id": str(uuid.uuid4()),
    }, format="json").json()["id"]
    client.force_login(employee)
    personal = client.post("/api/messages/", {
        "organization": str(other_house.pk), "text": "Мой личный вопрос", "client_id": str(uuid.uuid4()),
    }, format="json").json()["id"]
    team = f"/api/orgs/{org.pk}/messages/"
    assert [row["id"] for row in client.get(team).json()["results"]] == [incoming]
    assert [row["id"] for row in client.get("/api/messages/").json()["results"]] == [personal]
    assert client.get(f"/api/messages/{incoming}/").status_code == 404
    assert client.get(f"{team}{personal}/").status_code == 404


def test_item_usage_does_not_reveal_other_collection_or_stock(house):
    org, owner, visitor, employee, membership = house
    item = Item.objects.get(org=org)
    other_collection = Collection.objects.create(org=org, title="Недоступная коллекция")
    for collection, title in [(item.collection, "Видимый образ"), (other_collection, "Скрытый образ")]:
        capsule = Capsule.objects.create(org=org, collection=collection, title=title)
        look = Look.objects.create(org=org, capsule=capsule, title=title)
        LookItem.objects.create(org=org, look=look, item=item)
    Instance.objects.create(org=org, item=item, inventory_no="INV-ONLY-KEEPER")
    role = Role.objects.create(org=org, collection=item.collection, name="Каталог", permissions=["catalog.read"])
    Assignment.objects.create(org=org, member=membership, role=role)
    client = APIClient()
    endpoint = f"/api/orgs/{org.pk}/items/{item.pk}/usage/"
    client.force_login(employee)
    visible = client.get(endpoint)
    assert visible.status_code == 200, visible.content
    assert [look["title"] for look in visible.json()["looks"]] == ["Видимый образ"]
    assert visible.json()["look_count"] == 1
    assert visible.json()["instances"] is None
    client.force_login(owner)
    full = client.get(endpoint).json()
    assert full["look_count"] == 2
    assert full["instances"][0]["inventory_no"] == "INV-ONLY-KEEPER"


def test_only_house_can_close_dialog_and_both_sides_can_read_history(house):
    org, owner, visitor, employee, membership = house
    client = APIClient()
    first = {"organization": org.pk, "text": "Примерка", "client_id": uuid.uuid4()}
    second = {**first, "text": "Уточнение", "client_id": uuid.uuid4()}
    client.force_login(visitor)
    thread = client.post("/api/messages/", first, format="json").json()["id"]
    personal = f"/api/messages/{thread}/"
    team = f"/api/orgs/{org.pk}/messages/{thread}/"
    assert client.post(team + "status/", {"closed": True}, format="json").status_code == 404
    client.force_login(owner)
    assert client.post(team + "status/", {"closed": True}, format="json").json()["closed"] is True
    assert client.post(team, second, format="json").status_code == 409
    client.force_login(visitor)
    assert client.post("/api/messages/", second, format="json").status_code == 409
    assert client.post(personal, first, format="json").status_code == 200
    assert client.get(personal).json()["closed"] is True
    assert len(client.get(personal).json()["messages"]) == 1
    client.force_login(owner)
    assert client.post(team + "status/", {"closed": False}, format="json").json()["closed"] is False
    client.force_login(visitor)
    assert client.post(personal, second, format="json").status_code == 201
