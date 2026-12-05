"""Active Directory: domen login/paroli bilan kirish va xodimlarni sinxronlash (ldap3, sof Python).

Kirish jarayoni:
  1. Xizmat akkaunti (LDAP_BIND_USER) bilan ulanib, sAMAccountName bo'yicha xodim yozuvi topiladi.
  2. Shu yozuv DN'i va xodim kiritgan parol bilan qayta ulaniladi (parol AD'da tekshiriladi).
  3. Xodim ma'lumotlari TaskCo'ga yoziladi yoki yangilanadi.
Xizmat akkaunti berilmagan bo'lsa, xodim UPN (login@domen) bilan ulanadi va o'z yozuvini o'qiydi.
"""
import logging
import ssl
from io import BytesIO

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from .models import Department, Profile

log = logging.getLogger(__name__)
User = get_user_model()

ATTRS = ["sAMAccountName", "userPrincipalName", "givenName", "sn", "displayName", "mail", "title",
         "department", "memberOf", "userAccountControl", "thumbnailPhoto", "distinguishedName"]
ACCOUNT_DISABLED = 0x2

# Testlarda soxta (MOCK) serverni ulash uchun
_server_factory = None


def _server():
    import ldap3
    if _server_factory:
        return _server_factory()
    tls = None
    uri = settings.LDAP_SERVER_URI
    if uri.lower().startswith("ldaps://") or settings.LDAP_START_TLS:
        if settings.LDAP_CA_CERT:
            tls = ldap3.Tls(validate=ssl.CERT_REQUIRED, ca_certs_file=settings.LDAP_CA_CERT)
        else:
            tls = ldap3.Tls(validate=ssl.CERT_NONE)
    return ldap3.Server(uri, get_info=ldap3.NONE, tls=tls, connect_timeout=5)


def _connect(user, password):
    """Ulanadi va bind qiladi. Muvaffaqiyatsiz bo'lsa None."""
    import ldap3
    from ldap3.core.exceptions import LDAPException
    if not user or not password:
        return None
    strategy = ldap3.MOCK_SYNC if _server_factory else ldap3.SYNC
    try:
        conn = ldap3.Connection(_server(), user=user, password=password, client_strategy=strategy,
                                raise_exceptions=False, receive_timeout=10)
        if settings.LDAP_START_TLS and not _server_factory:
            conn.open()
            conn.start_tls()
        if not conn.bind():
            return None
        return conn
    except LDAPException as exc:
        log.warning("AD ulanish xatosi: %s", exc)
        return None


def service_connection():
    return _connect(settings.LDAP_BIND_USER, settings.LDAP_BIND_PASSWORD)


def _first(entry, name, default=""):
    val = entry.get(name)
    if isinstance(val, list):
        val = val[0] if val else default
    if isinstance(val, bytes) and name != "thumbnailPhoto":
        val = val.decode("utf-8", "ignore")
    return val if val not in (None, []) else default


def _entry_dict(raw):
    attrs = dict(raw["attributes"])
    attrs["distinguishedName"] = raw["dn"]
    return attrs


def _escape(value):
    from ldap3.utils.conv import escape_filter_chars
    return escape_filter_chars(value)


def normalize_username(username):
    """CORP\\ali, ali@corp.local, Ali -> ali"""
    username = (username or "").strip()
    if "\\" in username:
        username = username.split("\\", 1)[1]
    if "@" in username:
        username = username.split("@", 1)[0]
    return username.lower()


def find_user(conn, sam):
    flt = f"(&{settings.LDAP_USER_FILTER}(sAMAccountName={_escape(sam)}))"
    conn.search(settings.LDAP_BASE_DN, flt, attributes=ATTRS)
    rows = [r for r in conn.response if r.get("type") == "searchResEntry"]
    return _entry_dict(rows[0]) if rows else None


def _is_disabled(entry):
    try:
        return bool(int(_first(entry, "userAccountControl", 0) or 0) & ACCOUNT_DISABLED)
    except (TypeError, ValueError):
        return False


def _in_group(entry, group):
    if not group:
        return False
    group = group.lower()
    for dn in entry.get("memberOf") or []:
        dn = dn.decode() if isinstance(dn, bytes) else dn
        dn_l = dn.lower()
        if dn_l == group or dn_l.startswith(f"cn={group},"):
            return True
    return False


def _save_photo(profile, data):
    from PIL import Image, ImageOps
    try:
        img = ImageOps.fit(Image.open(BytesIO(data)).convert("RGB"), (256, 256), Image.LANCZOS)
    except Exception:  # noqa: BLE001 - buzuq rasm sinxronlashni to'xtatmasin
        return
    buf = BytesIO()
    img.save(buf, "JPEG", quality=85)
    profile.avatar.save("avatar.jpg", ContentFile(buf.getvalue()), save=False)


@transaction.atomic
def upsert_user(entry):
    """AD yozuvidan TaskCo foydalanuvchisini yaratadi yoki yangilaydi."""
    username = normalize_username(_first(entry, "sAMAccountName"))
    if not username:
        return None
    user, created = User.objects.get_or_create(username=username)
    if created:
        user.set_unusable_password()  # parol faqat AD'da tekshiriladi
    user.first_name = _first(entry, "givenName")[:150]
    user.last_name = _first(entry, "sn")[:150]
    if not (user.first_name or user.last_name):
        user.first_name = _first(entry, "displayName")[:150]
    user.email = _first(entry, "mail")[:254]
    user.is_active = not _is_disabled(entry)
    if settings.LDAP_ADMIN_GROUP and not user.is_superuser:
        user.is_staff = _in_group(entry, settings.LDAP_ADMIN_GROUP)
    user.save()

    profile, _ = Profile.objects.get_or_create(user=user)
    profile.ldap_dn = entry["distinguishedName"][:500]
    profile.position = _first(entry, "title")[:120]
    dept_name = _first(entry, settings.LDAP_DEPARTMENT_ATTR).strip()[:120]
    if dept_name:
        dept = Department.objects.filter(name__iexact=dept_name).first()
        if dept is None and settings.LDAP_CREATE_DEPARTMENTS:
            dept = Department.objects.create(name=dept_name)
        if dept:
            profile.department = dept
    photo = _first(entry, "thumbnailPhoto", None)
    if photo and not profile.avatar:
        _save_photo(profile, photo)
    profile.save()
    return user


def sync_all():
    """Barcha AD xodimlarini import qiladi. AD'da yo'q yoki o'chirilganlarni nofaol qiladi."""
    conn = service_connection()
    if conn is None:
        raise RuntimeError("AD xizmat akkaunti bilan ulanib bo'lmadi (LDAP_BIND_USER / LDAP_BIND_PASSWORD)")
    stats = {"created": 0, "updated": 0, "disabled": 0, "deactivated_missing": 0}
    seen = set()
    entries = conn.extend.standard.paged_search(settings.LDAP_BASE_DN, settings.LDAP_USER_FILTER,
                                               attributes=ATTRS, paged_size=500, generator=True)
    for raw in entries:
        if raw.get("type") != "searchResEntry":
            continue
        entry = _entry_dict(raw)
        username = normalize_username(_first(entry, "sAMAccountName"))
        if not username:
            continue
        existed = User.objects.filter(username=username).exists()
        user = upsert_user(entry)
        seen.add(user.pk)
        if not user.is_active:
            stats["disabled"] += 1
        stats["updated" if existed else "created"] += 1
    missing = User.objects.filter(profile__ldap_dn__gt="", is_active=True).exclude(pk__in=seen)
    stats["deactivated_missing"] = missing.update(is_active=False)
    conn.unbind()
    log.info("AD sinxronlash %s: %s", timezone.now(), stats)
    return stats


class ADBackend(ModelBackend):
    """Domen login/paroli bilan kirish. Mahalliy admin akkauntlari ModelBackend orqali ishlashda davom etadi."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        if not settings.LDAP_ENABLED or not username or not password:
            return None
        sam = normalize_username(username)
        if settings.LDAP_BIND_USER:
            svc = service_connection()
            if svc is None:
                log.warning("AD: xizmat akkaunti bilan ulanib bo'lmadi")
                return None
            entry = find_user(svc, sam)
            svc.unbind()
            if entry is None or _is_disabled(entry):
                return None
            conn = _connect(entry["distinguishedName"], password)
            if conn is None:
                return None
            conn.unbind()
        else:
            upn = f"{sam}@{settings.LDAP_DOMAIN}" if settings.LDAP_DOMAIN else sam
            conn = _connect(upn, password)
            if conn is None:
                return None
            entry = find_user(conn, sam)
            conn.unbind()
            if entry is None or _is_disabled(entry):
                return None
        user = upsert_user(entry)
        return user if self.user_can_authenticate(user) else None
