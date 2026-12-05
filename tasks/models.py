import secrets

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

User = settings.AUTH_USER_MODEL

LANGUAGE_CHOICES = [("uz", "O'zbekcha"), ("ru", "Русский"), ("en", "English")]


class Department(models.Model):
    """Bo'lim. Rahbar (head) shu bo'limda vazifa beradigan yagona odam."""

    name = models.CharField(_("Nomi"), max_length=120, unique=True)
    head = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="headed_departments", verbose_name=_("Rahbar (vazifa beruvchi)"),
    )

    class Meta:
        ordering = ["name"]
        verbose_name = _("Bo'lim")
        verbose_name_plural = _("Bo'limlar")

    def __str__(self):
        return self.name

    def members(self):
        from django.contrib.auth import get_user_model
        return get_user_model().objects.filter(
            models.Q(profile__department=self) | models.Q(pk=self.head_id), is_active=True
        ).distinct()


def avatar_path(instance, filename):
    return f"avatars/{instance.user_id}-{secrets.token_hex(4)}.jpg"


class Profile(models.Model):
    """Xodim profili: bo'lim, lavozim, til va Telegram ulanishi."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    department = models.ForeignKey(
        Department, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="profiles", verbose_name=_("Bo'lim"),
    )
    position = models.CharField(_("Lavozim"), max_length=120, blank=True)
    avatar = models.ImageField(_("Rasm"), upload_to=avatar_path, blank=True)
    ldap_dn = models.CharField(_("AD yozuvi (DN)"), max_length=500, blank=True,
                               help_text=_("Bo'sh bo'lmasa, xodim Active Directory'dan olingan"))
    language = models.CharField(_("Til"), max_length=5, choices=LANGUAGE_CHOICES, default="uz")
    telegram_chat_id = models.BigIntegerField(_("Telegram chat ID"), null=True, blank=True, unique=True)
    telegram_link_code = models.CharField(max_length=32, blank=True, db_index=True)

    # Bot sozlamalari: xodim o'zi qaysi xabarlarni Telegram'da olishini tanlaydi
    tg_enabled = models.BooleanField(_("Telegram xabarlari yoqilgan"), default=True)
    notify_tasks = models.BooleanField(_("Menga berilgan yangi vazifalar"), default=True)
    notify_review = models.BooleanField(_("Tekshiruv, qabul va qaytarish"), default=True)
    notify_deadline = models.BooleanField(_("Deadline eslatmalari"), default=True)
    notify_proposals = models.BooleanField(_("Takliflar"), default=True)
    notify_comments = models.BooleanField(_("Vazifalarimdagi izohlar"), default=True)
    notify_chat = models.BooleanField(_("Chat xabarlari"), default=False)

    def wants_telegram(self, kind):
        if not (self.tg_enabled and self.telegram_chat_id):
            return False
        return getattr(self, f"notify_{kind}", True)

    class Meta:
        verbose_name = _("Profil")
        verbose_name_plural = _("Profillar")

    def __str__(self):
        return str(self.user)

    def new_link_code(self):
        self.telegram_link_code = secrets.token_urlsafe(12)
        self.save(update_fields=["telegram_link_code"])
        return self.telegram_link_code


class Priority(models.IntegerChoices):
    LOW = 1, _("Past")
    MEDIUM = 2, _("O'rta")
    HIGH = 3, _("Yuqori")
    CRITICAL = 4, _("Shoshilinch")


# KPI va yuklama hisobida har bir muhimlik darajasining og'irligi
PRIORITY_WEIGHT = {Priority.LOW: 1, Priority.MEDIUM: 2, Priority.HIGH: 3, Priority.CRITICAL: 5}


class Status(models.TextChoices):
    NEW = "new", _("Yangi")
    IN_PROGRESS = "in_progress", _("Jarayonda")
    REVIEW = "review", _("Tekshiruvda")
    DONE = "done", _("Bajarildi")
    CANCELLED = "cancelled", _("Bekor qilindi")


OPEN_STATUSES = (Status.NEW, Status.IN_PROGRESS, Status.REVIEW)


class Task(models.Model):
    title = models.CharField(_("Nomi"), max_length=255)
    description = models.TextField(_("Tavsif"), blank=True)
    department = models.ForeignKey(
        Department, on_delete=models.PROTECT, null=True, blank=True,
        related_name="tasks", verbose_name=_("Bo'lim"),
    )
    creator = models.ForeignKey(User, on_delete=models.PROTECT, related_name="created_tasks", verbose_name=_("Vazifa beruvchi"))
    assignee = models.ForeignKey(User, on_delete=models.PROTECT, related_name="assigned_tasks", verbose_name=_("Ijrochi"))
    reviewer = models.ForeignKey(User, on_delete=models.PROTECT, related_name="review_tasks", verbose_name=_("Qabul qiluvchi"))
    priority = models.PositiveSmallIntegerField(_("Muhimlik"), choices=Priority.choices, default=Priority.MEDIUM)
    status = models.CharField(_("Holat"), max_length=20, choices=Status.choices, default=Status.NEW, db_index=True)
    deadline = models.DateTimeField(_("Muddat (deadline)"))

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    started_at = models.DateTimeField(null=True, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    return_count = models.PositiveIntegerField(_("Qaytarilganlar soni"), default=0)

    reminded_before_deadline = models.BooleanField(default=False)
    reminded_overdue = models.BooleanField(default=False)

    class Meta:
        ordering = ["-priority", "deadline"]
        verbose_name = _("Vazifa")
        verbose_name_plural = _("Vazifalar")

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


class TaskTemplate(models.Model):
    """Bo'limning tayyor vazifa shabloni: o'xshash vazifani qayta yozmaslik uchun."""

    department = models.ForeignKey(Department, on_delete=models.CASCADE, related_name="templates", verbose_name=_("Bo'lim"))
    title = models.CharField(_("Nomi"), max_length=255)
    description = models.TextField(_("Tavsif"), blank=True)
    priority = models.PositiveSmallIntegerField(_("Muhimlik"), choices=Priority.choices, default=Priority.MEDIUM)
    duration_hours = models.PositiveIntegerField(_("Bajarish muddati (soat)"), default=24)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    is_active = models.BooleanField(_("Faol"), default=True)

    class Meta:
        ordering = ["department__name", "title"]
        verbose_name = _("Vazifa shabloni")
        verbose_name_plural = _("Vazifa shablonlari")

    def __str__(self):
        return f"{self.department}: {self.title}"


class ProposalStatus(models.TextChoices):
    PENDING = "pending", _("Ko'rib chiqilmoqda")
    APPROVED = "approved", _("Vazifaga aylantirildi")
    REJECTED = "rejected", _("Rad etildi")


class Proposal(models.Model):
    """Xodimning taklifi. Bo'lim rahbari uni vazifaga aylantiradi yoki rad etadi."""

    department = models.ForeignKey(Department, on_delete=models.CASCADE, related_name="proposals", verbose_name=_("Bo'lim"))
    author = models.ForeignKey(User, on_delete=models.PROTECT, related_name="proposals", verbose_name=_("Taklif beruvchi"))
    title = models.CharField(_("Nomi"), max_length=255)
    description = models.TextField(_("Tavsif"), blank=True)
    priority = models.PositiveSmallIntegerField(_("Muhimlik"), choices=Priority.choices, default=Priority.MEDIUM)
    status = models.CharField(_("Holat"), max_length=20, choices=ProposalStatus.choices, default=ProposalStatus.PENDING, db_index=True)
    decided_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.TextField(_("Izoh"), blank=True)
    task = models.OneToOneField(Task, on_delete=models.SET_NULL, null=True, blank=True, related_name="proposal")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = _("Taklif")
        verbose_name_plural = _("Takliflar")

    def __str__(self):
        return self.title


class Comment(models.Model):
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="comments")
    author = models.ForeignKey(User, on_delete=models.PROTECT)
    text = models.TextField(_("Izoh"))
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]


def attachment_path(instance, filename):
    return f"tasks/{instance.task_id}/{filename}"


class Attachment(models.Model):
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="attachments")
    uploaded_by = models.ForeignKey(User, on_delete=models.PROTECT)
    file = models.FileField(_("Fayl"), upload_to=attachment_path)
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


class ChatRoom(models.Model):
    """Chat xonasi. department bo'sh bo'lsa, bu hamma uchun umumiy chat."""

    department = models.OneToOneField(Department, on_delete=models.CASCADE, null=True, blank=True, related_name="chat_room")

    class Meta:
        verbose_name = _("Chat")
        verbose_name_plural = _("Chatlar")

    def __str__(self):
        return self.department.name if self.department_id else str(_("Umumiy chat"))


class ChatMessage(models.Model):
    room = models.ForeignKey(ChatRoom, on_delete=models.CASCADE, related_name="messages")
    author = models.ForeignKey(User, on_delete=models.PROTECT)
    text = models.TextField(max_length=4000)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["id"]


class NotificationKind(models.TextChoices):
    TASKS = "tasks", _("Vazifalar")
    REVIEW = "review", _("Tekshiruv")
    DEADLINE = "deadline", _("Deadline")
    PROPOSALS = "proposals", _("Takliflar")
    COMMENTS = "comments", _("Izohlar")
    CHAT = "chat", _("Chat")


class Notification(models.Model):
    """Saytdagi bildirishnoma (qo'ng'iroqcha). Xuddi shu xabar Telegram'ga ham yuboriladi."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="notifications")
    kind = models.CharField(max_length=20, choices=NotificationKind.choices)
    text = models.TextField()
    url = models.CharField(max_length=300, blank=True)
    show_in_app = models.BooleanField(default=True)
    is_read = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    # Telegram navbati: bot jarayoni "pending" xabarlarni yuboradi
    tg_text = models.TextField(blank=True)
    tg_status = models.CharField(max_length=10, default="none", db_index=True)  # none / pending / sent / failed

    class Meta:
        ordering = ["-id"]
        verbose_name = _("Bildirishnoma")
        verbose_name_plural = _("Bildirishnomalar")
