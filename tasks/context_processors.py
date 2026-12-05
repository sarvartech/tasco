from django.utils.translation import get_language

from .models import LANGUAGE_CHOICES, Notification, Proposal, ProposalStatus


def nav(request):
    user = getattr(request, "user", None)
    from django.conf import settings
    ctx = {"ldap_enabled": settings.LDAP_ENABLED, "ui_languages": LANGUAGE_CHOICES, "current_language": (get_language() or "uz")[:2]}
    if user and user.is_authenticated:
        from . import perms
        ctx["can_assign"] = perms.can_assign(user)
        ctx["unread_notifications"] = Notification.objects.filter(user=user, show_in_app=True, is_read=False).count()
        if ctx["can_assign"]:
            qs = Proposal.objects.filter(status=ProposalStatus.PENDING)
            if not user.is_staff:
                qs = qs.filter(department__head=user)
            ctx["pending_proposals"] = qs.count()
    return ctx
