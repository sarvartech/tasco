from django import forms
from django.contrib.auth import get_user_model

from .models import Attachment, Comment, Task

User = get_user_model()


class UserChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return obj.get_full_name() or obj.username


def active_users():
    return User.objects.filter(is_active=True).order_by("first_name", "last_name", "username")


class TaskForm(forms.ModelForm):
    assignee = UserChoiceField(queryset=active_users(), label="Ijrochi")
    reviewer = UserChoiceField(queryset=active_users(), label="Qabul qiluvchi")
    deadline = forms.DateTimeField(
        label="Muddat (deadline)",
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
        input_formats=["%Y-%m-%dT%H:%M"],
    )

    class Meta:
        model = Task
        fields = ["title", "description", "assignee", "reviewer", "priority", "deadline"]
        widgets = {"description": forms.Textarea(attrs={"rows": 5})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["assignee"].queryset = active_users()
        self.fields["reviewer"].queryset = active_users()
        for field in self.fields.values():
            css = "form-select" if isinstance(field.widget, forms.Select) else "form-control"
            field.widget.attrs.setdefault("class", css)


class CommentForm(forms.ModelForm):
    class Meta:
        model = Comment
        fields = ["text"]
        widgets = {"text": forms.Textarea(attrs={"rows": 3, "class": "form-control", "placeholder": "Izoh yozing..."})}
        labels = {"text": ""}


class AttachmentForm(forms.ModelForm):
    class Meta:
        model = Attachment
        fields = ["file"]
        widgets = {"file": forms.ClearableFileInput(attrs={"class": "form-control"})}
        labels = {"file": ""}


class TaskFilterForm(forms.Form):
    assignee = UserChoiceField(queryset=active_users(), required=False, label="Ijrochi", empty_label="Hamma ijrochilar")
    priority = forms.TypedChoiceField(
        choices=[("", "Barcha muhimliklar")] + list(Task._meta.get_field("priority").choices),
        required=False, coerce=int, empty_value=None, label="Muhimlik",
    )
    mine = forms.BooleanField(required=False, label="Faqat menga tegishli")
    q = forms.CharField(required=False, label="Qidiruv")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["assignee"].queryset = active_users()
        for name, field in self.fields.items():
            if name == "mine":
                field.widget.attrs["class"] = "form-check-input"
            else:
                css = "form-select form-select-sm" if isinstance(field.widget, forms.Select) else "form-control form-control-sm"
                field.widget.attrs["class"] = css
        self.fields["q"].widget.attrs["placeholder"] = "Qidiruv..."

    def apply(self, qs, user):
        if not self.is_valid():
            return qs
        d = self.cleaned_data
        if d.get("assignee"):
            qs = qs.filter(assignee=d["assignee"])
        if d.get("priority"):
            qs = qs.filter(priority=d["priority"])
        if d.get("mine"):
            from django.db.models import Q
            qs = qs.filter(Q(assignee=user) | Q(reviewer=user) | Q(creator=user))
        if d.get("q"):
            qs = qs.filter(title__icontains=d["q"])
        return qs


class PeriodForm(forms.Form):
    start = forms.DateField(label="Boshlanish", widget=forms.DateInput(attrs={"type": "date", "class": "form-control form-control-sm"}))
    end = forms.DateField(label="Tugash", widget=forms.DateInput(attrs={"type": "date", "class": "form-control form-control-sm"}))
