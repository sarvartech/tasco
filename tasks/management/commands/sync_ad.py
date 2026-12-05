from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from tasks.ldap import service_connection, sync_all


class Command(BaseCommand):
    help = "Active Directory'dan xodimlarni import qiladi va yangilaydi"

    def add_arguments(self, parser):
        parser.add_argument("--check", action="store_true", help="Faqat ulanishni tekshiradi")

    def handle(self, *args, **opts):
        if not settings.LDAP_ENABLED:
            raise CommandError("LDAP_ENABLED=false. .env faylida AD sozlamalarini kiriting.")
        if opts["check"]:
            conn = service_connection()
            if conn is None:
                raise CommandError("AD'ga ulanib bo'lmadi: server manzili, xizmat akkaunti va parolni tekshiring")
            conn.search(settings.LDAP_BASE_DN, settings.LDAP_USER_FILTER, attributes=["sAMAccountName"], size_limit=5)
            names = [r["attributes"].get("sAMAccountName") for r in conn.response if r.get("type") == "searchResEntry"]
            self.stdout.write(self.style.SUCCESS(f"Ulanish ishlayapti. Namuna: {names}"))
            return
        try:
            stats = sync_all()
        except RuntimeError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(
            f"Yangi: {stats['created']}, yangilangan: {stats['updated']}, "
            f"AD'da o'chirilgan: {stats['disabled']}, AD'dan yo'qolgan (nofaol qilindi): {stats['deactivated_missing']}"))
