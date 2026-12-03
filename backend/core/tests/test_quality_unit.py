from types import SimpleNamespace

import pytest
from rest_framework.exceptions import ValidationError

from core.quality import quality_issues, validate_quality


@pytest.fixture
def ready_record():
    record = SimpleNamespace(
        pk="model", code="AT-001", title="Жакет", category_id="jacket", data={}
    )
    context = {
        "categories": {"jacket"},
        "materials": {"cotton"},
        "definitions": [],
        "photo_items": {"model"},
    }
    return record, context


@pytest.mark.parametrize(
    ("year", "valid"),
    [(1599, False), (1600, True), (2200, True), (2201, False), (True, False)],
)
def test_model_year_boundaries(ready_record, year, valid):
    record, context = ready_record
    record.data["year"] = year
    issues = quality_issues(record, final=True, context=context)
    if valid:
        assert issues == []
    else:
        assert [(issue["field"], issue["code"]) for issue in issues] == [
            ("data.year", "invalid_year")
        ]


def test_draft_can_be_incomplete_but_final_validation_lists_all_blockers(ready_record):
    record, context = ready_record
    record.category_id = None
    context["photo_items"].clear()
    context["definitions"] = [
        SimpleNamespace(key="lining", label="Подкладка", type="text", required=True)
    ]
    assert quality_issues(record, context=context) == []
    with pytest.raises(ValidationError) as error:
        validate_quality(record, final=True, context=context)
    assert {issue["field"] for issue in error.value.detail} == {
        "category", "assets.photo", "data.custom.lining"
    }


def test_blank_title_is_rejected_even_for_a_draft(ready_record):
    record, context = ready_record
    record.title = " \t "
    issues = quality_issues(record, context=context)
    assert [(issue["field"], issue["code"]) for issue in issues] == [
        ("title", "required")
    ]
