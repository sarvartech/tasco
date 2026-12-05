import secrets

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone

User = settings.AUTH_USER_MODEL


class Profile(models.Model):
    """Xodim profili: lavozim va Telegram ulanishi."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    position = models.CharField("Lavozim", max_length=120, blank=True)
    telegram_chat_id = models.BigIntegerField("Telegram chat ID", null=True, blank=True, unique=True)
    telegram_link_code = models.CharField(max_length=32, blank=True, db_index=True)

    class Meta:
        verbose_name = "Profil"
        verbose_name_plural = "Profillar"

    def __str__(self):
        return f"{self.user} profili"

    def new_link_code(self):
        self.telegram_link_code = secrets.token_urlsafe(12)
        self.save(update_fields=["telegram_link_code"])
        return self.telegram_link_code


class Priority(models.IntegerChoices):
    LOW = 1, "Past"
    MEDIUM = 2, "O'rta"
    HIGH = 3, "Yuqori"
    CRITICAL = 4, "Shoshilinch"


# KPI va yuklama hisobida har bir muhimlik darajasining og'irligi
PRIORITY_WEIGHT = {Priority.LOW: 1, Priority.MEDIUM: 2, Priority.HIGH: 3, Priority.CRITICAL: 5}


class Status(models.TextChoices):
    NEW = "new", "Yangi"
    IN_PROGRESS = "in_progress", "Jarayonda"
    REVIEW = "review", "Tekshiruvda"
    DONE = "done", "Bajarildi"
    CANCELLED = "cancelled", "Bekor qilindi"


OPEN_STATUSES = (Status.NEW, Status.IN_PROGRESS, Status.REVIEW)


class Task(models.Model):
    title = models.CharField("Nomi", max_length=255)
    description = models.TextField("Tavsif", blank=True)
    creator = models.ForeignKey(User, on_delete=models.PROTECT, related_name="created_tasks", verbose_name="Vazifa beruvchi")
    assignee = models.ForeignKey(User, on_delete=models.PROTECT, related_name="assigned_tasks", verbose_name="Ijrochi")
    reviewer = models.ForeignKey(User, on_delete=models.PROTECT, related_name="review_tasks", verbose_name="Qabul qiluvchi")
    priority = models.PositiveSmallIntegerField("Muhimlik", choices=Priority.choices, default=Priority.MEDIUM)
    status = models.CharField("Holat", max_length=20, choices=Status.choices, default=Status.NEW, db_index=True)
    deadline = models.DateTimeField("Muddat (deadline)")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    started_at = models.DateTimeField(null=True, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    return_count = models.PositiveIntegerField("Qaytarilganlar soni", default=0)

    reminded_before_deadline = models.BooleanField(default=False)
    reminded_overdue = models.BooleanField(default=False)

    class Meta:
        ordering = ["-priority", "deadline"]
        verbose_name = "Vazifa"
        verbose_name_plural = "Vazifalar"

    def __str__(self):
        return f"#{self.pk} {self.title}"

    def get_absolute_url(self):
        return reverse("task_detail", args=[self.pk])

    @property
    def is_open(self):
        return self.status in OPEN_STATUSES

    @property
    def is_overdue(self):
        return self.is_open and self.deadline < timezone.now()

    @property
    def completed_on_time(self):
        if self.status != Status.DONE or not self.completed_at:
            return None
        # Ish tekshiruvga vaqtida topshirilgan bo'lsa, ijrochi muddatga ulgurgan hisoblanadi
        finished = self.submitted_at or self.completed_at
        return finished <= self.deadline

    @property
    def weight(self):
        return PRIORITY_WEIGHT[Priority(self.priority)]


class Comment(models.Model):
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="comments")
    author = models.ForeignKey(User, on_delete=models.PROTECT)
    text = models.TextField("Izoh")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]


def attachment_path(instance, filename):
    return f"tasks/{instance.task_id}/{filename}"


class Attachment(models.Model):
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="attachments")
    uploaded_by = models.ForeignKey(User, on_delete=models.PROTECT)
    file = models.FileField("Fayl", upload_to=attachment_path)
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def filename(self):
        return self.file.name.rsplit("/", 1)[-1]


class TaskEvent(models.Model):
    """Vazifa tarixi: kim, qachon, nima qildi."""

    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="events")
    actor = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True)
    action = models.CharField(max_length=40)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
