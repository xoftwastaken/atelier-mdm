"""One set of quality rules for draft writes, transitions and readiness."""

import json
from datetime import date

from rest_framework.exceptions import ValidationError

from .models import AssetVersion, FieldDefinition, Taxon


def quality_context(org, item_ids=None, *, photo_clearance=None):
    taxons = list(Taxon.objects.filter(org=org, active=True).values_list("id", "kind"))
    photos = AssetVersion.objects.filter(asset__org=org, asset__kind="photo", state="ready")
    if item_ids is not None:
        photos = photos.filter(asset__item_id__in=item_ids)
    if photo_clearance is not None:
        photos = photos.filter(asset__clearance__lte=photo_clearance)
    return {
        "categories": {str(pk) for pk, kind in taxons if kind == "category"},
        "materials": {str(pk) for pk, kind in taxons if kind == "material"},
        "definitions": list(FieldDefinition.objects.filter(org=org, active=True).order_by("label", "key")),
        "photo_items": set(photos.values_list("asset__item_id", flat=True)),
    }


def quality_issues(item, final=False, *, context=None):
    """Return every applicable blocker, preserving the existing draft/final rules."""
    issues = []

    def add(code, field, message):
        issues.append({"code": code, "field": field, "message": message})

    for field, label in [("code", "код"), ("title", "название")]:
        value = getattr(item, field)
        if not isinstance(value, str) or not value.strip():
            add("required", field, f"Укажите {label}.")
    try:
        encoded = json.dumps(item.data, ensure_ascii=False, allow_nan=False)
    except (ValueError, TypeError, RecursionError):
        add("invalid_json", "data", "Атрибуты должны содержать корректные JSON-значения.")
    else:
        if len(encoded) > 30000:
            add("too_large", "data", "Слишком большой набор атрибутов.")
    context = context if context is not None else quality_context(item.org, [item.pk])
    if not isinstance(item.data, dict):
        add("invalid_type", "data", "Атрибуты должны быть объектом.")
        data = {}
    else:
        data = item.data
        permitted = {"description", "materials", "color", "year", "custom", "rights"}
        if set(data) - permitted:
            add("unknown_field", "data", "Неизвестные атрибуты модели.")
        for key, maxlen in [("description", 6000), ("color", 100), ("rights", 1000)]:
            value = data.get(key, "")
            if not isinstance(value, str) or len(value) > maxlen:
                add("invalid_type", f"data.{key}", f"Некорректное поле: {key}.")
        year = data.get("year")
        if year is not None and (type(year) != int or not 1600 <= year <= 2200):
            add("invalid_year", "data.year", "Год должен быть от 1600 до 2200.")
        materials = data.get("materials", [])
        if not isinstance(materials, list) or len(materials) > 30:
            add("invalid_type", "data.materials", "Некорректный список материалов.")
        elif any(str(mid) not in context["materials"] for mid in materials):
            add("unavailable_material", "data.materials", "Материал недоступен.")
    if item.category_id and str(item.category_id) not in context["categories"]:
        add("unavailable_category", "category", "Недопустимая категория.")
    custom = data.get("custom", {})
    if not isinstance(custom, dict):
        add("invalid_type", "data.custom", "Дополнительные атрибуты должны быть объектом.")
        custom = {}
    definitions = {definition.key: definition for definition in context["definitions"]}
    if set(custom) - set(definitions):
        add("unknown_field", "data.custom", "Неизвестные настраиваемые поля.")
    for key, definition in definitions.items():
        value = custom.get(key)
        if value is None or value == "":
            if final and definition.required:
                add("required", f"data.custom.{key}", f"Заполните поле: {definition.label}.")
            continue
        valid = (
            (definition.type == "text" and isinstance(value, str) and len(value) <= 2000)
            or (definition.type == "number" and type(value) in (int, float))
            or (definition.type == "boolean" and type(value) == bool)
            or (definition.type == "enum" and value in definition.options)
        )
        if definition.type == "date":
            try:
                date.fromisoformat(value)
                valid = True
            except (ValueError, TypeError):
                valid = False
        if not valid:
            add("invalid_type", f"data.custom.{key}", f"Неверный тип поля: {definition.label}.")
    if final:
        if not item.category_id:
            add("required", "category", "Укажите категорию.")
        if item.pk not in context["photo_items"]:
            add("photo_required", "assets.photo", "Добавьте хотя бы одну фотографию.")
    return issues


def validate_quality(item, final=False, *, context=None):
    issues = quality_issues(item, final, context=context)
    if issues:
        raise ValidationError(issues)
