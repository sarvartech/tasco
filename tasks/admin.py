from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import (Attachment, ChatMessage, ChatRoom, Comment, Department, Profile, Proposal, Task, TaskEvent,
                     TaskTemplate)

User = get_user_model()


class ProfileInline(admin.StackedInline):
    model = Profile
    can_delete = False
    fields = ["department", "position", "language", "telegram_chat_id", "tg_enabled", "notify_tasks", "notify_review",
              "notify_deadline", "notify_proposals", "notify_comments", "notify_chat"]


admin.site.unregister(User)


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    inlines = [ProfileInline]
    list_display = ["username", "first_name", "last_name", "department", "is_staff", "is_active"]
    list_filter = ["profile__department", "is_staff", "is_active"]

    @admin.display(description="Bo'lim / Отдел")
    def department(self, obj):
        prof = getattr(obj, "profile", None)
        return prof.department if prof else None


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    list_display = ["name", "head", "member_count"]
    search_fields = ["name"]
    autocomplete_fields = ["head"]

    @admin.display(description="Xodimlar / Сотрудники")
    def member_count(self, obj):
        return obj.profiles.count()


@admin.register(TaskTemplate)
class TaskTemplateAdmin(admin.ModelAdmin):
    list_display = ["title", "department", "priority", "duration_hours", "is_active"]
    list_filter = ["department", "is_active"]
    search_fields = ["title"]


@admin.register(Proposal)
class ProposalAdmin(admin.ModelAdmin):
    list_display = ["title", "department", "author", "status", "created_at"]
    list_filter = ["status", "department"]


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
    list_display = ["id", "title", "department", "assignee", "reviewer", "priority", "status", "deadline"]
    list_filter = ["status", "priority", "department", "assignee"]
    search_fields = ["title", "description"]
    inlines = [CommentInline, AttachmentInline, EventInline]
    autocomplete_fields = ["creator", "assignee", "reviewer"]


@admin.register(ChatMessage)
class ChatMessageAdmin(admin.ModelAdmin):
    list_display = ["room", "author", "text", "created_at"]
    list_filter = ["room"]


admin.site.register(ChatRoom)
