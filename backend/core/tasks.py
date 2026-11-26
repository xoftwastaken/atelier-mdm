from celery import shared_task
from django.utils import timezone
from .models import Reservation


@shared_task
def expire_reservations():
    return Reservation.objects.filter(
        status="active", ends_at__lt=timezone.now()
    ).update(status="expired")
