from datetime import date, timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import kpi, workflow
from .management.commands.runbot import handle_update
from .management.commands.send_reminders import send_reminders
from .models import Notification, ChatMessage, ChatRoom, Department, Priority, Profile, Proposal, ProposalStatus, Status, Task, TaskTemplate

User = get_user_model()


@override_settings(TELEGRAM_BOT_TOKEN="test-token", STORAGES={
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
})
class BaseCase(TestCase):
    def setUp(self):
        self.boss = User.objects.create_user("boss", password="pw-123456", first_name="Bosh")
        self.worker = User.objects.create_user("worker", password="pw-123456", first_name="Ishchi")
        self.other = User.objects.create_user("other", password="pw-123456")
        self.dept = Department.objects.create(name="Tarmoq", head=self.boss)
        self.dept2 = Department.objects.create(name="Dasturlash", head=self.other)
        Profile.objects.filter(user=self.worker).update(telegram_chat_id=111, department=self.dept)
        Profile.objects.filter(user=self.boss).update(telegram_chat_id=222, department=self.dept)
        Profile.objects.filter(user=self.other).update(department=self.dept2)
        patcher = mock.patch("tasks.telegram.send_message")
        self.sent = patcher.start()
        self.addCleanup(patcher.stop)

    def make_task(self, **kw):
        data = dict(title="Server yangilash", department=self.dept, creator=self.boss, assignee=self.worker, reviewer=self.boss,
                    priority=Priority.HIGH, deadline=timezone.now() + timedelta(days=2))
        data.update(kw)
        return Task.objects.create(**data)

    def chats(self):
        from . import notify
        notify.deliver_pending()
        return [c.args[0] for c in self.sent.call_args_list]


class WorkflowTests(BaseCase):
    def test_full_cycle_with_return(self):
        t = self.make_task()
        with self.captureOnCommitCallbacks(execute=True):
            workflow.apply(self.worker, t, "start")
            workflow.apply(self.worker, t, "submit")
        self.assertEqual(t.status, Status.REVIEW)
        self.assertIn(222, self.chats())  # qabul qiluvchiga xabar

        with self.captureOnCommitCallbacks(execute=True):
            workflow.apply(self.boss, t, "return", "Log fayllarni ham tozalang")
        self.assertEqual(t.status, Status.IN_PROGRESS)
        self.assertEqual(t.return_count, 1)

        with self.captureOnCommitCallbacks(execute=True):
            workflow.apply(self.worker, t, "submit")
            workflow.apply(self.boss, t, "accept")
        self.assertEqual(t.status, Status.DONE)
        self.assertTrue(t.completed_on_time)
        self.assertEqual(t.events.count(), 5)

    def test_permissions(self):
        t = self.make_task()
        with self.assertRaises(PermissionDenied):
            workflow.apply(self.other, t, "start")
        with self.assertRaises(PermissionDenied):
            workflow.apply(self.worker, t, "accept")
        workflow.apply(self.worker, t, "submit")
        with self.assertRaises(ValueError):
            workflow.apply(self.boss, t, "return", "  ")


class ViewTests(BaseCase):
    def test_create_task_notifies_assignee(self):
        self.client.login(username="boss", password="pw-123456")
        with self.captureOnCommitCallbacks(execute=True):
            resp = self.client.post(reverse("task_create"), {
                "department": self.dept.pk, "title": "Printer sozlash", "description": "3-qavat", "assignee": self.worker.pk,
                "reviewer": self.boss.pk, "priority": Priority.CRITICAL,
                "deadline": (timezone.localtime() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M"),
            })
        t = Task.objects.get()
        self.assertRedirects(resp, t.get_absolute_url())
        self.assertEqual(t.creator, self.boss)
        self.assertEqual(self.chats(), [111])

    def test_pages_render(self):
        t = self.make_task()
        self.client.login(username="worker", password="pw-123456")
        p = Proposal.objects.create(department=self.dept, author=self.worker, title="taklif")
        pages = [("board", []), ("task_list", []), ("task_detail", [t.pk]), ("workload", []), ("kpi", []),
                 ("profile", []), ("proposal_list", []), ("proposal_create", []), ("proposal_detail", [p.pk]),
                 ("chat", []), ("notifications", [])]
        for name, args in pages:
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200, name)
        self.assertEqual(self.client.get(reverse("task_create")).status_code, 302)
        self.client.login(username="boss", password="pw-123456")
        TaskTemplate.objects.create(department=self.dept, title="tpl")
        for lang in ("uz", "ru", "en"):
            self.client.cookies["django_language"] = lang
            for name, args in pages + [("task_create", []), ("template_list", []), ("template_create", []),
                                       ("task_edit", [t.pk])]:
                self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200, f"{lang} {name}")
        self.client.login(username="worker", password="pw-123456")
        self.assertEqual(self.client.get(reverse("task_edit", args=[t.pk])).status_code, 403)
        self.assertContains(self.client.get(reverse("board")), "Server yangilash")

    def test_login_required(self):
        resp = self.client.get(reverse("board"))
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse("login"), resp.url)

    def test_action_via_post(self):
        t = self.make_task()
        self.client.login(username="worker", password="pw-123456")
        self.client.post(reverse("task_action", args=[t.pk, "start"]))
        t.refresh_from_db()
        self.assertEqual(t.status, Status.IN_PROGRESS)


class ReminderTests(BaseCase):
    def test_deadline_and_overdue_reminders_sent_once(self):
        self.make_task(deadline=timezone.now() + timedelta(hours=5))
        self.make_task(deadline=timezone.now() - timedelta(hours=1))
        self.make_task(deadline=timezone.now() + timedelta(days=5))
        self.assertEqual(send_reminders(), 2)
        self.assertEqual(send_reminders(), 0)


class BotTests(BaseCase):
    def test_link_account(self):
        prof = self.other.profile
        code = prof.new_link_code()
        handle_update({"message": {"chat": {"id": 999, "type": "private"}, "text": f"/start {code}"}})
        prof.refresh_from_db()
        self.assertEqual(prof.telegram_chat_id, 999)
        self.assertEqual(prof.telegram_link_code, "")

    def test_bad_code(self):
        handle_update({"message": {"chat": {"id": 999, "type": "private"}, "text": "/start nope"}})
        self.assertFalse(Profile.objects.filter(telegram_chat_id=999).exists())


class KpiTests(BaseCase):
    def test_kpi_and_workload(self):
        now = timezone.now()
        Task.objects.create(title="a", creator=self.boss, assignee=self.worker, reviewer=self.boss,
                            priority=Priority.CRITICAL, status=Status.DONE, deadline=now + timedelta(hours=1),
                            submitted_at=now, completed_at=now)
        Task.objects.create(title="b", creator=self.boss, assignee=self.worker, reviewer=self.boss,
                            priority=Priority.LOW, status=Status.DONE, deadline=now - timedelta(days=1),
                            submitted_at=now, completed_at=now, return_count=1)
        self.make_task(priority=Priority.HIGH)
        rows = {r.user.username: r for r in kpi.kpi(date.today() - timedelta(days=1), date.today())}
        w = rows["worker"]
        self.assertEqual(w.completed, 2)
        self.assertEqual(w.on_time_pct, 50)
        self.assertEqual(w.return_rate_pct, 50)
        self.assertEqual(w.points, 5.5)
        self.assertEqual(w.score, 58)  # 60*0.5 + 25*0.5 + 15 = 57.5

        load = {r.user.username: r for r in kpi.workload()}
        self.assertEqual(load["worker"].new, 1)
        self.assertEqual(load["worker"].weighted, 3)


class DepartmentRuleTests(BaseCase):
    def test_member_cannot_assign_and_is_sent_to_proposal(self):
        self.client.login(username="worker", password="pw-123456")
        resp = self.client.get(reverse("task_create"))
        self.assertRedirects(resp, reverse("proposal_create"))

    def test_head_cannot_assign_outside_department(self):
        self.client.login(username="boss", password="pw-123456")
        resp = self.client.post(reverse("task_create"), {
            "department": self.dept.pk, "title": "x", "assignee": self.other.pk, "reviewer": self.boss.pk,
            "priority": Priority.LOW, "deadline": "2030-01-01T10:00",
        })
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(Task.objects.exists())

    def test_head_of_department_can_accept(self):
        t = self.make_task(reviewer=self.other)  # boshqa qabul qiluvchi, lekin boss bo'lim rahbari
        workflow.apply(self.worker, t, "submit")
        workflow.apply(self.boss, t, "accept")
        self.assertEqual(t.status, Status.DONE)


class ProposalTests(BaseCase):
    def test_proposal_to_task_flow(self):
        self.client.login(username="worker", password="pw-123456")
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("proposal_create"), {
                "department": self.dept.pk, "title": "Wi-Fi kuchaytirish", "description": "2-qavat", "priority": Priority.HIGH})
        p = Proposal.objects.get()
        self.assertEqual(p.author, self.worker)
        self.assertIn(222, self.chats())  # rahbarga xabar

        self.client.login(username="other", password="pw-123456")
        self.assertEqual(self.client.get(reverse("task_create") + f"?proposal={p.pk}").status_code, 403)

        self.client.login(username="boss", password="pw-123456")
        resp = self.client.get(reverse("task_create") + f"?proposal={p.pk}")
        self.assertContains(resp, "Wi-Fi kuchaytirish")
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("task_create"), {
                "proposal": p.pk, "department": self.dept.pk, "title": p.title, "assignee": self.worker.pk,
                "reviewer": self.boss.pk, "priority": Priority.HIGH, "deadline": "2030-01-01T10:00"})
        p.refresh_from_db()
        self.assertEqual(p.status, ProposalStatus.APPROVED)
        self.assertEqual(p.task.creator, self.boss)

    def test_reject(self):
        p = Proposal.objects.create(department=self.dept, author=self.worker, title="x")
        self.client.login(username="boss", password="pw-123456")
        self.client.post(reverse("proposal_reject", args=[p.pk]), {"note": "Byudjet yo'q"})
        p.refresh_from_db()
        self.assertEqual(p.status, ProposalStatus.REJECTED)
        self.assertEqual(p.decision_note, "Byudjet yo'q")


class TemplateTests(BaseCase):
    def test_template_prefills_task_form(self):
        tpl = TaskTemplate.objects.create(department=self.dept, title="Yangi xodimga PC tayyorlash",
                                          description="OS, domen, pochta", priority=Priority.HIGH, duration_hours=48)
        self.client.login(username="boss", password="pw-123456")
        resp = self.client.get(reverse("task_create") + f"?template={tpl.pk}")
        self.assertContains(resp, "Yangi xodimga PC tayyorlash")
        self.assertContains(resp, "OS, domen, pochta")
        self.client.login(username="worker", password="pw-123456")
        self.assertEqual(self.client.get(reverse("template_create")).status_code, 403)

    def test_head_creates_template_only_for_own_department(self):
        self.client.login(username="boss", password="pw-123456")
        self.client.post(reverse("template_create"), {"department": self.dept2.pk, "title": "x", "priority": 2,
                                                      "duration_hours": 4, "is_active": "on"})
        self.assertFalse(TaskTemplate.objects.exists())
        self.client.post(reverse("template_create"), {"department": self.dept.pk, "title": "x", "priority": 2,
                                                      "duration_hours": 4, "is_active": "on"})
        self.assertEqual(TaskTemplate.objects.count(), 1)


class ChatTests(BaseCase):
    def test_general_and_department_rooms(self):
        self.client.login(username="worker", password="pw-123456")
        self.assertEqual(self.client.get(reverse("chat")).status_code, 200)
        general = ChatRoom.objects.get(department=None)
        own = ChatRoom.objects.get(department=self.dept)
        foreign = ChatRoom.objects.get(department=self.dept2)
        r = self.client.post(reverse("chat_messages", args=[general.pk]), {"text": "Salom hammaga"})
        self.assertEqual(r.json()["messages"][0]["text"], "Salom hammaga")
        self.client.post(reverse("chat_messages", args=[own.pk]), {"text": "Bo'lim uchun"})
        self.assertEqual(self.client.post(reverse("chat_messages", args=[foreign.pk]), {"text": "x"}).status_code, 403)
        self.assertEqual(ChatMessage.objects.count(), 2)
        last = ChatMessage.objects.filter(room=general).last().id
        self.assertEqual(self.client.get(reverse("chat_messages", args=[general.pk]) + f"?after={last}").json()["messages"], [])


class LanguageTests(BaseCase):
    def test_switch_language(self):
        self.client.login(username="worker", password="pw-123456")
        self.client.post(reverse("set_language"), {"language": "ru", "next": "/"})
        self.assertEqual(Profile.objects.get(user=self.worker).language, "ru")
        self.assertContains(self.client.get(reverse("board")), "Доска")
        self.client.post(reverse("set_language"), {"language": "en", "next": "/"})
        self.assertContains(self.client.get(reverse("board")), "Board")

    def test_profile_language_used_without_cookie(self):
        Profile.objects.filter(user=self.worker).update(language="ru")
        self.client.login(username="worker", password="pw-123456")
        self.assertContains(self.client.get(reverse("board")), "Новая")

    def test_telegram_in_user_language(self):
        Profile.objects.filter(user=self.worker).update(language="en")
        t = self.make_task()
        from . import notify
        notify.task_assigned(t)
        notify.deliver_pending()
        self.assertIn("You have a new task", self.sent.call_args.args[1])


class BotSettingsTests(BaseCase):
    def settings_post(self, **extra):
        data = {"telegram_chat_id": "", "tg_enabled": "on", "notify_tasks": "on", "notify_review": "on",
                "notify_deadline": "on", "notify_proposals": "on", "notify_comments": "on", "language": "uz"}
        data.update(extra)
        return self.client.post(reverse("profile"), {k: v for k, v in data.items() if v is not None})

    def test_user_enters_chat_id_and_tests(self):
        self.client.login(username="other", password="pw-123456")
        self.assertEqual(self.client.get(reverse("profile")).status_code, 200)
        self.settings_post(telegram_chat_id="555")
        self.assertEqual(Profile.objects.get(user=self.other).telegram_chat_id, 555)
        self.sent.return_value = {"message_id": 1}
        self.client.post(reverse("profile"), {"action": "test"})
        self.assertEqual(self.sent.call_args.args[0], 555)

    def test_chat_id_must_be_unique(self):
        self.client.login(username="other", password="pw-123456")
        resp = self.settings_post(telegram_chat_id="111")  # worker'ga tegishli
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(Profile.objects.get(user=self.other).telegram_chat_id)

    def test_disabled_kind_is_not_sent_but_shown_in_app(self):
        self.client.login(username="worker", password="pw-123456")
        self.settings_post(telegram_chat_id="111", notify_tasks=None)
        with self.captureOnCommitCallbacks(execute=True):
            workflow.created(self.boss, self.make_task())
        self.assertEqual(self.chats(), [])
        n = Notification.objects.get(user=self.worker)
        self.assertTrue(n.show_in_app)
        resp = self.client.get(reverse("notifications"))
        self.assertContains(resp, "Server yangilash")
        self.client.get(reverse("notification_open", args=[n.pk]))
        n.refresh_from_db()
        self.assertTrue(n.is_read)

    def test_global_switch_off(self):
        Profile.objects.filter(user=self.worker).update(tg_enabled=False)
        with self.captureOnCommitCallbacks(execute=True):
            workflow.created(self.boss, self.make_task())
        self.assertEqual(self.chats(), [])

    def test_comment_notifies_other_participants(self):
        t = self.make_task()
        self.client.login(username="worker", password="pw-123456")
        self.client.post(reverse("task_comment", args=[t.pk]), {"text": "Kabel kerak"})
        self.assertEqual(self.chats(), [222])

    def test_chat_opt_in(self):
        room = ChatRoom.objects.create(department=None)
        self.client.login(username="worker", password="pw-123456")
        self.client.post(reverse("chat_messages", args=[room.pk]), {"text": "salom"})
        self.assertEqual(self.chats(), [])
        Profile.objects.filter(user=self.boss).update(notify_chat=True)
        self.client.post(reverse("chat_messages", args=[room.pk]), {"text": "salom 2"})
        self.assertEqual(self.chats(), [222])
        self.assertFalse(Notification.objects.filter(kind="chat", show_in_app=True).exists())

    def test_bot_start_shows_chat_id(self):
        handle_update({"message": {"chat": {"id": 777, "type": "private"}, "text": "/start"}})
        self.assertIn("777", self.sent.call_args.args[1])


@override_settings(TELEGRAM_BOT_TOKEN="test-token")
class TelegramCallTests(TestCase):
    def test_long_poll_timeout_goes_to_telegram_not_http(self):
        from . import telegram
        with mock.patch("tasks.telegram.requests.post") as post:
            post.return_value.json.return_value = {"ok": True, "result": []}
            self.assertEqual(telegram.call("getUpdates", http_timeout=15, timeout=3, offset=5), [])
        self.assertEqual(post.call_args.kwargs["json"], {"timeout": 3, "offset": 5})
        self.assertEqual(post.call_args.kwargs["timeout"], 15)


class AvatarAndLayoutTests(BaseCase):
    def _png(self, size=(600, 400)):
        from io import BytesIO

        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image
        buf = BytesIO()
        Image.new("RGB", size, (30, 120, 200)).save(buf, "PNG")
        return SimpleUploadedFile("me.png", buf.getvalue(), content_type="image/png")

    def test_avatar_upload_resize_and_remove(self):
        import shutil
        import tempfile
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        with self.settings(MEDIA_ROOT=tmp):
            self.client.login(username="worker", password="pw-123456")
            self.client.post(reverse("profile"), {"action": "avatar", "avatar": self._png()})
            prof = Profile.objects.get(user=self.worker)
            self.assertTrue(prof.avatar)
            from PIL import Image
            with Image.open(prof.avatar.path) as im:
                self.assertEqual(im.size, (256, 256))
            self.assertContains(self.client.get(reverse("board")), prof.avatar.url)
            self.client.post(reverse("profile"), {"action": "avatar_remove"})
            self.assertFalse(Profile.objects.get(user=self.worker).avatar)

    def test_rejects_non_image(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        self.client.login(username="worker", password="pw-123456")
        self.client.post(reverse("profile"), {"action": "avatar", "avatar": SimpleUploadedFile("x.png", b"not an image")})
        self.assertFalse(Profile.objects.get(user=self.worker).avatar)

    def test_sidebar_and_theme_controls_rendered(self):
        self.client.login(username="worker", password="pw-123456")
        html = self.client.get(reverse("board")).content.decode()
        for marker in ('id="sidebar"', 'data-action="collapse"', 'data-action="theme"', 'data-action="swap-side"',
                       "sidebar-resizer", "circuit.svg", "avatar-initials"):
            self.assertIn(marker, html)


@override_settings(LDAP_ENABLED=True, LDAP_SERVER_URI="ldap://fake", LDAP_DOMAIN="corp.local",
                   LDAP_BASE_DN="OU=Staff,DC=corp,DC=local", LDAP_BIND_USER="CN=svc,OU=Service,DC=corp,DC=local",
                   LDAP_BIND_PASSWORD="svc-pw", LDAP_USER_FILTER="(objectClass=user)",
                   LDAP_ADMIN_GROUP="TaskCo-Admins", LDAP_DEPARTMENT_ATTR="department", LDAP_CREATE_DEPARTMENTS=True,
                   AUTHENTICATION_BACKENDS=["tasks.ldap.ADBackend", "django.contrib.auth.backends.ModelBackend"])
class ActiveDirectoryTests(TestCase):
    def setUp(self):
        import ldap3
        from . import ldap as ad
        self.server = ldap3.Server("fake", get_info=ldap3.OFFLINE_AD_2012_R2)
        seed = ldap3.Connection(self.server, user="CN=svc,OU=Service,DC=corp,DC=local", password="svc-pw",
                                client_strategy=ldap3.MOCK_SYNC)
        seed.strategy.add_entry("CN=svc,OU=Service,DC=corp,DC=local", {"userPassword": "svc-pw", "objectClass": "user"})
        self.add = lambda dn, attrs: seed.strategy.add_entry(dn, attrs)
        self.add("CN=Ali Valiyev,OU=Staff,DC=corp,DC=local", {
            "objectClass": "user", "sAMAccountName": "ali", "userPassword": "Ali-pass1", "givenName": "Ali",
            "sn": "Valiyev", "mail": "ali@corp.local", "title": "Tizim administratori", "department": "Tarmoq",
            "userAccountControl": "512", "memberOf": ["CN=TaskCo-Admins,OU=Groups,DC=corp,DC=local"]})
        self.add("CN=Olim Karimov,OU=Staff,DC=corp,DC=local", {
            "objectClass": "user", "sAMAccountName": "olim", "userPassword": "Olim-pass1", "givenName": "Olim",
            "sn": "Karimov", "department": "Dasturlash", "userAccountControl": "514"})  # o'chirilgan akkaunt
        ad._server_factory = lambda: self.server
        self.addCleanup(setattr, ad, "_server_factory", None)

    def test_login_with_domain_password_creates_user(self):
        for login in ("ali", "CORP\\ali", "ali@corp.local"):
            self.assertTrue(self.client.login(username=login, password="Ali-pass1"), login)
        u = User.objects.get(username="ali")
        self.assertEqual((u.first_name, u.last_name, u.email), ("Ali", "Valiyev", "ali@corp.local"))
        self.assertTrue(u.is_staff)
        self.assertFalse(u.has_usable_password())
        self.assertEqual(u.profile.department.name, "Tarmoq")
        self.assertEqual(u.profile.position, "Tizim administratori")

    def test_wrong_password_and_disabled_account(self):
        self.assertFalse(self.client.login(username="ali", password="wrong"))
        self.assertFalse(self.client.login(username="olim", password="Olim-pass1"))
        self.assertFalse(self.client.login(username="nobody", password="x"))

    def test_local_admin_still_works(self):
        User.objects.create_superuser("admin", "", "local-pw-123")
        self.assertTrue(self.client.login(username="admin", password="local-pw-123"))

    def test_sync_imports_and_deactivates(self):
        from . import ldap as ad
        gone = User.objects.create_user("eski")
        Profile.objects.filter(user=gone).update(ldap_dn="CN=Eski,OU=Staff,DC=corp,DC=local")
        stats = ad.sync_all()
        self.assertEqual(stats["created"], 2)
        self.assertEqual(stats["disabled"], 1)
        self.assertEqual(stats["deactivated_missing"], 1)
        self.assertFalse(User.objects.get(username="olim").is_active)
        self.assertFalse(User.objects.get(username="eski").is_active)
        self.assertEqual(set(Department.objects.values_list("name", flat=True)), {"Tarmoq", "Dasturlash"})
        self.assertEqual(ad.sync_all()["updated"], 2)
