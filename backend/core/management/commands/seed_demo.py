import os, json, math, struct, hashlib, re
from pathlib import Path
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Q
from allauth.account.models import EmailAddress
from core.models import *
from core.views import seed_roles
from core.services import snapshot


DEMO_ROLE_ACCOUNTS = {
    "designer": "Дизайнер",
    "keeper": "Хранитель",
    "publisher": "Публикатор",
    "coordinator": "Координатор",
    "auditor": "Аудитор",
    "moderator": "Модератор",
}


class Command(BaseCommand):
    demo_name = "Maison Atelier · демо"
    help = (
        "Create local demo data. DEBUG=1 and DEMO_PASSWORD (12+ characters) required."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--presentation-code",
            help="Add a ready-to-submit demo draft with a unique SHOW-* master code.",
        )
        parser.add_argument(
            "--role-accounts", action="store_true",
            help="Create separate local accounts for the preset roles.",
        )

    def _create_role_accounts(self, org, password):
        for login, name in DEMO_ROLE_ACCOUNTS.items():
            username = "demo_" + login
            email = login + "@atelier.test"
            if User.objects.filter(Q(username__iexact=username) | Q(email__iexact=email)).exists():
                continue
            role = Role.objects.get(org=org, collection__isnull=True, name=name)
            user = User.objects.create_user(username=username, email=email, password=password, display_name=name)
            EmailAddress.objects.create(user=user, email=email, verified=True, primary=True)
            membership = Membership.objects.create(org=org, user=user, clearance=1)
            Assignment.objects.create(org=org, member=membership, role=role)

    def _prepare_presentation(self, org, owner, code):
        model = Item.objects.filter(org=org, code__iexact=code).first()
        if model:
            self.stdout.write(f"{model.code} already exists ({model.state}). Kept as is.")
            return
        reference = Item.objects.filter(org=org, code="MD-0001", collection__archived=False).first()
        if not reference:
            raise CommandError("The demo model MD-0001 must belong to an active collection.")
        photo = (settings.BASE_DIR / "demo/jacket.jpg").read_bytes()
        model = Item.objects.create(
            org=org,
            collection=reference.collection,
            category=reference.category,
            code=code,
            title=f"Бомбер для показа · {code}",
            author=owner,
            clearance=1,
            data={
                "description": "Демонстрационная модель для согласования и публикации. Фото иллюстративное.",
                "color": "Терракотовый",
                "year": 2026,
                "custom": {"silhouette": "Свободный"},
            },
        )
        asset = Asset.objects.create(
            org=org, item=model, kind="photo", title="Бомбер · иллюстративное фото", author=owner,
        )
        AssetVersion.objects.create(
            org=org,
            asset=asset,
            number=1,
            file=ContentFile(photo, name="demo-jacket.jpg"),
            checksum=hashlib.sha256(photo).hexdigest(),
            size=len(photo),
            mime="image/jpeg",
            state="ready",
            actor=owner,
        )
        self.stdout.write(self.style.SUCCESS(f"{code}: draft with a ready photo."))

    def _fix_existing(self, owner, reviewer, org):
        """Приводит существующую установку к новой модели ролей:
        один владелец, согласующий по роли, отдельный админ платформы."""
        from django.core.management import call_command

        m_reviewer = Membership.objects.filter(org=org, user=reviewer).first()
        if m_reviewer and m_reviewer.is_owner:
            m_reviewer.is_owner = False
            m_reviewer.save(update_fields=["is_owner"])
        seed_roles(org)
        if m_reviewer:
            reviewer_role = Role.objects.get(org=org, name="Согласующий")
            Assignment.objects.get_or_create(
                org=org, member=m_reviewer, role=reviewer_role
            )
        siteadmin = User.objects.filter(username="siteadmin").first()
        if siteadmin:
            call_command("platform_role", siteadmin.email, "administrator")
        owner_group_names = [g.name for g in owner.groups.all()]
        if any(n.startswith("platform:") for n in owner_group_names):
            call_command("platform_role", owner.email, "administrator", "--revoke")

    @transaction.atomic
    def handle(self, *args, **options):
        password = os.getenv("DEMO_PASSWORD", "")
        if not settings.DEBUG or len(password) < 12:
            raise CommandError(
                "Only DEBUG=1; set DEMO_PASSWORD with at least 12 characters."
            )
        code = options.get("presentation_code")
        role_accounts = options["role_accounts"]
        if code and not re.fullmatch(r"SHOW-[A-Z0-9-]{1,32}", code):
            raise CommandError("Use a master code such as SHOW-001.")
        if code or role_accounts:
            existing = Organization.objects.filter(name=self.demo_name).first()
            if existing:
                membership = Membership.objects.select_related("user").filter(
                    org=existing, is_owner=True, user__email="owner@atelier.test",
                ).first()
                if not membership:
                    raise CommandError("The demo organization needs its original demo owner.")
                if code:
                    self._prepare_presentation(existing, membership.user, code)
                if role_accounts:
                    seed_roles(existing)
                    self._create_role_accounts(existing, password)
                return
        users = []
        for name in ["owner", "reviewer", "visitor", "siteadmin"]:
            u, created = User.objects.get_or_create(
                username=name,
                defaults={
                    "email": name + "@atelier.test",
                    # is_staff даёт только вход в /platform — сами права выдаёт platform_role
                    "is_staff": name == "siteadmin",
                },
            )
            if created:
                u.set_password(password)
                u.save()
                EmailAddress.objects.create(
                    user=u, email=u.email, verified=True, primary=True
                )
            users.append(u)
        owner, reviewer, visitor, siteadmin = users
        from django.core.management import call_command

        # Администратор платформы — отдельный аккаунт, не владелец модного дома.
        call_command("platform_role", siteadmin.email, "administrator")
        call_command("platform_role", owner.email, "administrator", "--revoke")
        org, created = Organization.objects.get_or_create(name=self.demo_name)
        if not created:
            self._fix_existing(owner, reviewer, org)
            if code:
                self._prepare_presentation(org, owner, code)
            self.stdout.write("Demo already exists. Existing passwords are not reset.")
            return
        Membership.objects.create(org=org, user=owner, is_owner=True, clearance=2)
        seed_roles(org)
        # Отдельный аккаунт для показа согласования по роли.
        m_reviewer = Membership.objects.create(
            org=org, user=reviewer, is_owner=False, clearance=2
        )
        reviewer_role = Role.objects.get(org=org, name="Согласующий")
        Assignment.objects.get_or_create(
            org=org, member=m_reviewer, role=reviewer_role
        )
        c = Collection.objects.create(
            org=org,
            title="Форма и движение",
            season="FW / 2026",
            description="Демонстрационная коллекция для проверки MDM-процессов.",
        )
        cat = Taxon.objects.create(org=org, kind="category", name="Верхняя одежда")
        loc = Taxon.objects.create(org=org, kind="location", name="Архив / стеллаж 01")
        cond = Taxon.objects.create(org=org, kind="condition", name="Исправен")
        Taxon.objects.create(org=org, kind="material", name="Хлопок")
        FieldDefinition.objects.create(
            org=org, key="silhouette", label="Силуэт", type="text"
        )
        for n, title in enumerate(
            [
                "Бомбер из хлопка",
                "Жакет с архитектурным плечом",
                "Пальто прямого силуэта",
            ],
            1,
        ):
            i = Item.objects.create(
                org=org,
                collection=c,
                code=f"MD-{n:04d}",
                title=title,
                category=cat,
                author=users[0],
                data={
                    "description": "Демонстрационная мастер-запись. Фото иллюстрирует предмет; тестовая GLB-геометрия предназначена только для проверки просмотрщика и не является цифровой копией этого бомбера.",
                    "color": "Терракотовый",
                    "year": 2026,
                    "custom": {"silhouette": "Свободный"},
                },
                clearance=1,
            )
            Instance.objects.create(
                org=org,
                item=i,
                inventory_no=f"INV-{n:04d}",
                size="M",
                location=loc,
                condition=cond,
            )
            if n != 1:
                continue
            a = Asset.objects.create(
                org=org,
                item=i,
                kind="photo",
                title="Бомбер · демонстрационное фото",
                author=users[0],
            )
            data = (settings.BASE_DIR / "demo/jacket.jpg").read_bytes()
            v = AssetVersion.objects.create(
                org=org,
                asset=a,
                number=1,
                file=ContentFile(data, name="demo-jacket.jpg"),
                checksum=hashlib.sha256(data).hexdigest(),
                size=len(data),
                mime="image/jpeg",
                state="ready",
                actor=users[0],
            )
            # Self-contained glTF test shape: flared fabric-like surface, not a production garment.
            vertices = []
            indices = []
            rings = [(0, 0.65), (0.5, 0.43), (0.9, 0.32), (1.3, 0.4), (1.55, 0.25)]
            segments = 48
            for y, r in rings:
                for k in range(segments):
                    t = 2 * math.pi * k / segments
                    w = 1 + 0.035 * math.sin(t * 12)
                    vertices.extend(
                        [r * math.cos(t) * w, y, r * math.sin(t) * 0.65 * w]
                    )
            for j in range(len(rings) - 1):
                for k in range(segments):
                    a0 = j * segments + k
                    b0 = j * segments + (k + 1) % segments
                    c0 = (j + 1) * segments + k
                    d0 = (j + 1) * segments + (k + 1) % segments
                    indices.extend([a0, c0, b0, b0, c0, d0])
            vb = struct.pack("<" + "f" * len(vertices), *vertices)
            ib = struct.pack("<" + "H" * len(indices), *indices)
            binary = vb + ib
            binary += b"\0" * ((-len(binary)) % 4)
            doc = {
                "asset": {"version": "2.0", "generator": "Atelier demo fixture"},
                "scene": 0,
                "scenes": [{"nodes": [0]}],
                "nodes": [{"mesh": 0}],
                "meshes": [
                    {
                        "primitives": [
                            {"attributes": {"POSITION": 0}, "indices": 1, "material": 0}
                        ]
                    }
                ],
                "materials": [
                    {
                        "doubleSided": True,
                        "pbrMetallicRoughness": {
                            "baseColorFactor": [0.65, 0.29, 0.15, 1],
                            "metallicFactor": 0,
                            "roughnessFactor": 0.9,
                        },
                    }
                ],
                "buffers": [{"byteLength": len(binary)}],
                "bufferViews": [
                    {
                        "buffer": 0,
                        "byteOffset": 0,
                        "byteLength": len(vb),
                        "target": 34962,
                    },
                    {
                        "buffer": 0,
                        "byteOffset": len(vb),
                        "byteLength": len(ib),
                        "target": 34963,
                    },
                ],
                "accessors": [
                    {
                        "bufferView": 0,
                        "componentType": 5126,
                        "count": len(vertices) // 3,
                        "type": "VEC3",
                        "min": [-0.7, 0, -0.5],
                        "max": [0.7, 1.55, 0.5],
                    },
                    {
                        "bufferView": 1,
                        "componentType": 5123,
                        "count": len(indices),
                        "type": "SCALAR",
                    },
                ],
            }
            js = json.dumps(doc, separators=(",", ":")).encode()
            js += b" " * ((-len(js)) % 4)
            glb = (
                struct.pack("<III", 0x46546C67, 2, 28 + len(js) + len(binary))
                + struct.pack("<II", len(js), 0x4E4F534A)
                + js
                + struct.pack("<II", len(binary), 0x004E4942)
                + binary
            )
            asset = Asset.objects.create(
                org=org,
                item=i,
                kind="glb",
                title="Тестовая геометрия · не копия изделия",
                author=users[0],
            )
            v3 = AssetVersion.objects.create(
                org=org,
                asset=asset,
                number=1,
                file=ContentFile(glb, name="test-shape.glb"),
                checksum=hashlib.sha256(glb).hexdigest(),
                size=len(glb),
                mime="model/gltf-binary",
                state="ready",
                actor=users[0],
            )
            i.approved_data = snapshot(i)
            i.approved_revision = 1
            i.state = "approved"
            i.version = 2
            i.save()
            Revision.objects.create(
                org=org,
                item=i,
                number=2,
                data=snapshot(i),
                actor=users[1],
                decision="approve",
                note="Демонстрационные данные seed_demo",
            )
            p = Publication.objects.create(
                org=org,
                item=i,
                snapshot={
                    "title": i.title,
                    "code": i.code,
                    "description": i.data["description"],
                    "color": "Терракотовый",
                    "year": 2026,
                    "organization": org.name,
                    "collection": c.title,
                    "collection_id": str(c.pk),
                },
                active=True,
                publisher=users[1],
            )
            p.assets.set([v, v3])
        if code:
            self._prepare_presentation(org, owner, code)
        if role_accounts:
            self._create_role_accounts(org, password)
        self.stdout.write(
            "Demo ready. Accounts: owner@atelier.test, reviewer@atelier.test, visitor@atelier.test. Password from DEMO_PASSWORD."
        )
