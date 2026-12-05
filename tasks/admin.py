from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import Attachment, Comment, Profile, Task, TaskEvent

User = get_user_model()


class ProfileInline(admin.StackedInline):
    model = Profile
    can_delete = False
    fields = ["position", "telegram_chat_id"]


admin.site.unregister(User)


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    inlines = [ProfileInline]
    list_display = ["username", "first_name", "last_name", "email", "is_staff", "is_active"]


class CommentInline(admin.TabularInline):
    model = Comment
    extra = 0


class AttachmentInline(admin.TabularInline):
    model = Attachment
    extra = 0


class EventInline(admin.TabularInline):
    model = TaskEvent
    extra = 0
    readonly_fields = ["actor", "action", "note", "created_at"]
    can_delete = False


@admin.register(Task)
class TaskAdmin(admin.ModelAdmin):
    list_display = ["id", "title", "assignee", "reviewer", "priority", "status", "deadline"]
    list_filter = ["status", "priority", "assignee"]
    search_fields = ["title", "description"]
    inlines = [CommentInline, AttachmentInline, EventInline]
    autocomplete_fields = ["creator", "assignee", "reviewer"]
