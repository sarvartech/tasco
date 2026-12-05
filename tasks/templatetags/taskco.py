from django import template
from django.utils.html import format_html

register = template.Library()

COLORS = ["#0d6efd", "#6610f2", "#d63384", "#fd7e14", "#198754", "#20c997", "#0dcaf0", "#6f42c1"]


@register.simple_tag
def avatar(user, size=28):
    """Xodim rasmi yoki ism bosh harflari bilan doira."""
    if user is None:
        return ""
    name = user.get_full_name() or user.username
    profile = getattr(user, "profile", None)
    if profile is not None and profile.avatar:
        return format_html('<img src="{}" alt="{}" title="{}" class="avatar" style="width:{}px;height:{}px">',
                           profile.avatar.url, name, name, size, size)
    initials = "".join(p[0] for p in name.split()[:2]).upper() or "?"
    color = COLORS[user.pk % len(COLORS)] if user.pk else COLORS[0]
    return format_html(
        '<span class="avatar avatar-initials" title="{}" style="width:{}px;height:{}px;background:{};font-size:{}px">{}</span>',
        name, size, size, color, max(int(size * 0.4), 9), initials)
