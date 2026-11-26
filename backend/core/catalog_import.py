import hashlib
import json
from collections import Counter
from contextlib import nullcontext

from django.core import signing
from django.db import transaction
from rest_framework.exceptions import ValidationError

from . import services
from .errors import Conflict
from .models import Collection, ExternalID, Item, Organization
from .policy import audit, require, visible_items


SOURCE_PREFIX = "csv-source:"
PREVIEW_SALT = "atelier.csv-source-preview"


def row_problem(row, code, title):
    if None in row:
        return "Значений больше, чем столбцов. Проверьте разделители."
    if not code or not title:
        return "Заполните мастер-код и название."
    if "\x00" in code or "\x00" in title:
        return "Удалите недопустимые символы из кода и названия."
    if len(code) > 60 or len(title) > 160:
        return "Допустимо до 60 символов в коде и до 160 в названии."
    return None


def import_from_source(request, collection, rows, source, file_digest, commit):
    source = SOURCE_PREFIX + source.casefold()
    with transaction.atomic() if commit else nullcontext():
        if commit:
            Organization.objects.select_for_update().get(pk=collection.org_id)
            collection = Collection.objects.select_for_update().get(pk=collection.pk)
        if collection.archived:
            raise ValidationError("Выберите активную коллекцию.")
        membership = require(request, collection.org, "catalog.edit", collection)
        keys = [(row.get("external_id") or "").strip() for row in rows]
        bindings = dict(ExternalID.objects.filter(
            org=collection.org, source=source, key__in=keys,
        ).values_list("key", "item_id"))
        items = visible_items(
            request, collection.org,
            Item.objects.filter(pk__in=bindings.values(), collection=collection),
            "catalog.edit",
        )
        if commit:
            items = items.select_for_update().order_by("pk")
        items = {item.pk: item for item in items}

        seen_keys, seen_codes, seen_items = set(), set(), set()
        actions, errors = [], []
        for number, (row, key) in enumerate(zip(rows, keys), 2):
            code = (row.get("code") or "").strip()
            title = (row.get("title") or "").strip()
            problem = row_problem(row, code, title)
            item_id = bindings.get(key)
            item = items.get(item_id)
            if not problem:
                if not key or len(key) > 160 or "\x00" in key:
                    problem = "Укажите внешний ключ длиной до 160 символов."
                elif key in seen_keys or code.casefold() in seen_codes or item_id in seen_items:
                    problem = "Запись повторяется в файле по внешнему ключу или мастер-коду."
                elif item_id and (not item or item.merged_into_id or item.state == "archived"):
                    problem = "Связанная запись недоступна для импорта в эту коллекцию."
                elif item and item.code.casefold() != code.casefold():
                    problem = "Внешний ключ уже связан с другим мастер-кодом."
                elif item and item.title != title and item.state == "review":
                    problem = "Завершите согласование, прежде чем менять название."
                elif not item and Item.objects.filter(org=collection.org, code__iexact=code).exists():
                    problem = "Код уже есть в каталоге. Укажите его исходный внешний ключ."
            if problem:
                errors.append({"row": number, "error": problem})
            else:
                change = "unchanged" if item and item.title == title else "updated" if item else "created"
                actions.append((change, key, code, title, item))
            seen_keys.add(key)
            seen_codes.add(code.casefold())
            if item_id:
                seen_items.add(item_id)

        counts = Counter(action[0] for action in actions)
        result = {
            **{name: counts[name] for name in ("created", "updated", "unchanged")},
            "valid": len(actions), "errors": errors, "committed": False,
        }
        if errors:
            return result
        plan = [
            str(request.user.pk), str(collection.pk), source, file_digest,
            [(action, str(item.pk), item.version) if item else (action,) for action, _, _, _, item in actions],
        ]
        fingerprint = hashlib.sha256(json.dumps(plan).encode()).hexdigest()
        if not commit:
            return {**result, "preview": signing.dumps(fingerprint, salt=PREVIEW_SALT)}
        token = request.data.get("preview", "")
        if not isinstance(token, str) or len(token) > 512:
            raise Conflict("Проверьте файл ещё раз перед сохранением.")
        try:
            confirmed = signing.loads(token, salt=PREVIEW_SALT, max_age=1800)
        except signing.BadSignature:
            raise Conflict("Проверьте файл ещё раз перед сохранением.")
        if confirmed != fingerprint:
            raise Conflict("Файл или данные каталога изменились. Выполните проверку снова.")

        for action, key, code, title, item in actions:
            if action == "created":
                new_item = services.save_new_item(Item(
                    org=collection.org, collection=collection, code=code,
                    title=title, author=request.user, clearance=min(1, membership.clearance),
                ))
                ExternalID.objects.create(org=collection.org, item=new_item, source=source, key=key)
            elif action == "updated":
                services.edit_item(request, item, {"version": item.version, "title": title})
        if result["created"] or result["updated"]:
            audit(collection.org, request.user, "import.completed", collection, {
                "source": source, "created": result["created"], "updated": result["updated"],
            })
        return {**result, "committed": True}
