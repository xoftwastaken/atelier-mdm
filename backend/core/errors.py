from django.core.exceptions import (
    ValidationError as DjangoValidationError,
    ObjectDoesNotExist,
)
from rest_framework.views import exception_handler as base
from rest_framework.exceptions import APIException, ValidationError, NotFound
from django.db.models.deletion import ProtectedError
from django.db import IntegrityError


class Conflict(APIException):
    status_code = 409
    default_detail = "Конфликт версии или состояния. Обновите данные."
    default_code = "conflict"


class StaleVersion(Conflict):
    default_detail = "Запись изменилась после открытия. Обновите данные."
    default_code = "stale_version"


def exception_handler(exc, context):
    if isinstance(exc, ProtectedError):
        exc = Conflict("Объект используется в других записях; удаление запрещено.")
    if isinstance(exc, IntegrityError):
        exc = Conflict("Нарушена уникальность или целостность данных.")
    if isinstance(exc, DjangoValidationError):
        exc = ValidationError(getattr(exc, "message_dict", exc.messages))
    if isinstance(exc, ObjectDoesNotExist):
        exc = NotFound("Объект недоступен.")
    response = base(exc, context)
    if isinstance(exc, StaleVersion):
        response.data["code"] = exc.default_code
    return response
