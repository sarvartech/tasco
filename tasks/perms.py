"""Kim nima qila olishi: bo'lim rahbari vazifa beradi, qolganlar taklif qiladi."""
from django.contrib.auth import get_user_model
from django.db.models import Q

from .models import ChatRoom, Department

User = get_user_model()


def user_department(user):
    profile = getattr(user, "profile", None)
    return profile.department if profile else None


def managed_departments(user):
    """Foydalanuvchi vazifa bera oladigan bo'limlar."""
    if user.is_staff:
        return Department.objects.all()
    return Department.objects.filter(head=user)


def can_assign(user):
    return user.is_staff or Department.objects.filter(head=user).exists()


def is_head_of(user, department):
    return department is not None and department.head_id == user.id


def assignable_users(user):
    """Rahbar o'z bo'limi xodimlariga, admin hammaga vazifa bera oladi."""
    qs = User.objects.filter(is_active=True)
    if not user.is_staff:
        depts = managed_departments(user)
        qs = qs.filter(Q(profile__department__in=depts) | Q(pk=user.pk))
    return qs.distinct().order_by("first_name", "last_name", "username")


def can_manage_task(user, task):
    return user.is_staff or user.id == task.creator_id or is_head_of(user, task.department)


def can_review_task(user, task):
    return user.is_staff or user.id == task.reviewer_id or is_head_of(user, task.department)


def can_decide_proposal(user, proposal):
    return user.is_staff or is_head_of(user, proposal.department)


def chat_rooms_for(user):
    """Umumiy chat + foydalanuvchi a'zo yoki rahbar bo'lgan bo'lim chatlari (admin hammasini ko'radi)."""
    ChatRoom.objects.get_or_create(department=None)
    for d in Department.objects.filter(chat_room__isnull=True):
        ChatRoom.objects.get_or_create(department=d)
    rooms = ChatRoom.objects.select_related("department")
    if not user.is_staff:
        dept = user_department(user)
        rooms = rooms.filter(Q(department__isnull=True) | Q(department=dept) | Q(department__head=user))
    return rooms.order_by("department__name")


def can_use_room(user, room):
    if room.department_id is None or user.is_staff:
        return True
    dept = user_department(user)
    return room.department_id == getattr(dept, "id", None) or room.department.head_id == user.id
