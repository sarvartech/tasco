from django import forms
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from . import perms
from .models import Attachment, Comment, Department, Priority, Profile, Proposal, Task, TaskTemplate

User = get_user_model()


class UserChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return obj.get_full_name() or obj.username


def active_users():
    return User.objects.filter(is_active=True).order_by("first_name", "last_name", "username")


def _bootstrap(form):
    for name, field in form.fields.items():
        if isinstance(field.widget, forms.CheckboxInput):
            field.widget.attrs.setdefault("class", "form-check-input")
        elif isinstance(field.widget, forms.Select):
            field.widget.attrs.setdefault("class", "form-select")
        else:
            field.widget.attrs.setdefault("class", "form-control")


class TaskForm(forms.ModelForm):
    assignee = UserChoiceField(queryset=active_users(), label=_("Ijrochi"))
    reviewer = UserChoiceField(queryset=active_users(), label=_("Qabul qiluvchi"))
    deadline = forms.DateTimeField(
        label=_("Muddat (deadline)"),
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
        input_formats=["%Y-%m-%dT%H:%M"],
    )

    class Meta:
        model = Task
        fields = ["department", "title", "description", "assignee", "reviewer", "priority", "deadline"]
        widgets = {"description": forms.Textarea(attrs={"rows": 5})}

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields["department"].queryset = perms.managed_departments(user)
        self.fields["department"].required = True
        self.fields["department"].empty_label = None
        assignable = perms.assignable_users(user)
        if self.instance.pk and self.instance.assignee_id:
            assignable = User.objects.filter(
                Q(pk__in=assignable.values("pk")) | Q(pk=self.instance.assignee_id)
            ).order_by("first_name", "last_name", "username")
        self.fields["assignee"].queryset = assignable
        self.fields["reviewer"].queryset = active_users()
        _bootstrap(self)

    def clean(self):
        data = super().clean()
        dept, assignee = data.get("department"), data.get("assignee")
        if dept and assignee and not self.user.is_staff:
            in_dept = dept.members().filter(pk=assignee.pk).exists()
            unchanged = self.instance.pk and self.instance.assignee_id == assignee.pk
            if not in_dept and not unchanged:
                self.add_error("assignee", _("Ijrochi tanlangan bo'limda ishlamaydi"))
        return data


class ProposalForm(forms.ModelForm):
    class Meta:
        model = Proposal
        fields = ["department", "title", "description", "priority"]
        widgets = {"description": forms.Textarea(attrs={"rows": 5})}
        help_texts = {"department": _("Taklif shu bo'lim rahbariga boradi")}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["department"].queryset = Department.objects.filter(head__isnull=False)
        self.fields["department"].empty_label = None
        _bootstrap(self)


class DecisionForm(forms.Form):
    note = forms.CharField(label=_("Izoh"), required=False, widget=forms.Textarea(attrs={"rows": 3, "class": "form-control"}))


class TemplateForm(forms.ModelForm):
    class Meta:
        model = TaskTemplate
        fields = ["department", "title", "description", "priority", "duration_hours", "is_active"]
        widgets = {"description": forms.Textarea(attrs={"rows": 5})}

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["department"].queryset = perms.managed_departments(user)
        self.fields["department"].empty_label = None
        _bootstrap(self)


class CommentForm(forms.ModelForm):
    class Meta:
        model = Comment
        fields = ["text"]
        widgets = {"text": forms.Textarea(attrs={"rows": 3, "class": "form-control", "placeholder": _("Izoh yozing...")})}
        labels = {"text": ""}


class AttachmentForm(forms.ModelForm):
    class Meta:
        model = Attachment
        fields = ["file"]
        widgets = {"file": forms.ClearableFileInput(attrs={"class": "form-control"})}
        labels = {"file": ""}


class TaskFilterForm(forms.Form):
    department = forms.ModelChoiceField(queryset=Department.objects.all(), required=False, label=_("Bo'lim"), empty_label=_("Barcha bo'limlar"))
    assignee = UserChoiceField(queryset=active_users(), required=False, label=_("Ijrochi"), empty_label=_("Hamma ijrochilar"))
    priority = forms.TypedChoiceField(
        choices=[("", _("Barcha muhimliklar"))] + list(Priority.choices),
        required=False, coerce=int, empty_value=None, label=_("Muhimlik"),
    )
    mine = forms.BooleanField(required=False, label=_("Faqat menga tegishli"))
    q = forms.CharField(required=False, label=_("Qidiruv"))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["assignee"].queryset = active_users()
        self.fields["department"].queryset = Department.objects.all()
        for name, field in self.fields.items():
            if name == "mine":
                field.widget.attrs["class"] = "form-check-input"
            else:
                css = "form-select form-select-sm" if isinstance(field.widget, forms.Select) else "form-control form-control-sm"
                field.widget.attrs["class"] = css
        self.fields["q"].widget.attrs["placeholder"] = _("Qidiruv...")

    def apply(self, qs, user):
        if not self.is_valid():
            return qs
        d = self.cleaned_data
        if d.get("department"):
            qs = qs.filter(department=d["department"])
        if d.get("assignee"):
            qs = qs.filter(assignee=d["assignee"])
        if d.get("priority"):
            qs = qs.filter(priority=d["priority"])
        if d.get("mine"):
            qs = qs.filter(Q(assignee=user) | Q(reviewer=user) | Q(creator=user))
        if d.get("q"):
            qs = qs.filter(title__icontains=d["q"])
        return qs


class PeriodForm(forms.Form):
    start = forms.DateField(label=_("Boshlanish"), widget=forms.DateInput(attrs={"type": "date", "class": "form-control form-control-sm"}))
    end = forms.DateField(label=_("Tugash"), widget=forms.DateInput(attrs={"type": "date", "class": "form-control form-control-sm"}))


class BotSettingsForm(forms.ModelForm):
    telegram_chat_id = forms.IntegerField(
        label=_("Telegram chat ID"), required=False,
        help_text=_("Botga /start yozing: u sizning chat ID raqamingizni yuboradi. Shu raqamni bu yerga kiriting."),
    )

    class Meta:
        model = Profile
        fields = ["telegram_chat_id", "tg_enabled", "notify_tasks", "notify_review", "notify_deadline",
                  "notify_proposals", "notify_comments", "notify_chat", "language"]
        help_texts = {"notify_chat": _("Umumiy va bo'lim chatidagi har bir xabar. Ko'p xabar kelishi mumkin.")}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _bootstrap(self)

    def clean_telegram_chat_id(self):
        chat_id = self.cleaned_data.get("telegram_chat_id")
        if chat_id and Profile.objects.filter(telegram_chat_id=chat_id).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(_("Bu chat ID boshqa xodimga ulangan"))
        return chat_id


class AvatarForm(forms.Form):
    avatar = forms.ImageField(label=_("Rasm"))

    MAX_BYTES = 5 * 1024 * 1024

    def clean_avatar(self):
        f = self.cleaned_data["avatar"]
        if f.size > self.MAX_BYTES:
            raise forms.ValidationError(_("Rasm hajmi 5 MB dan oshmasin"))
        return f

    def save(self, profile):
        """Rasmni kvadrat qilib qirqadi, 256x256 ga kichraytiradi va JPEG qilib saqlaydi."""
        from io import BytesIO

        from django.core.files.base import ContentFile
        from PIL import Image, ImageOps

        img = ImageOps.exif_transpose(Image.open(self.cleaned_data["avatar"])).convert("RGB")
        img = ImageOps.fit(img, (256, 256), Image.LANCZOS)
        buf = BytesIO()
        img.save(buf, "JPEG", quality=85)
        old = profile.avatar.name if profile.avatar else None
        profile.avatar.save("avatar.jpg", ContentFile(buf.getvalue()), save=True)
        if old:
            profile.avatar.storage.delete(old)
