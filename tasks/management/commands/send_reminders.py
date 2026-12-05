from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from tasks import notify
from tasks.models import OPEN_STATUSES, Status, Task


def send_reminders():
    now = timezone.now()
    sent = 0
    active = Task.objects.filter(status__in=(Status.NEW, Status.IN_PROGRESS)).select_related("assignee", "creator")
    for task in active.filter(reminded_before_deadline=False, deadline__gt=now, deadline__lte=now + timedelta(hours=24)):
        notify.deadline_soon(task)
        task.reminded_before_deadline = True
        task.save(update_fields=["reminded_before_deadline"])
        sent += 1
    for task in Task.objects.filter(status__in=OPEN_STATUSES, reminded_overdue=False, deadline__lt=now).select_related("assignee", "creator"):
        notify.overdue(task)
        task.reminded_overdue = True
        task.save(update_fields=["reminded_overdue"])
        sent += 1
    return sent


class Command(BaseCommand):
    help = "Deadline yaqinlashgan va muddati o'tgan vazifalar bo'yicha eslatma yuboradi"

    def handle(self, *args, **opts):
        self.stdout.write(f"Yuborildi: {send_reminders()}")
