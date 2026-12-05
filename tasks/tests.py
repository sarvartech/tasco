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
from .models import Priority, Profile, Status, Task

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
        Profile.objects.filter(user=self.worker).update(telegram_chat_id=111)
        Profile.objects.filter(user=self.boss).update(telegram_chat_id=222)
        patcher = mock.patch("tasks.telegram.send_message")
        self.sent = patcher.start()
        self.addCleanup(patcher.stop)

    def make_task(self, **kw):
        data = dict(title="Server yangilash", creator=self.boss, assignee=self.worker, reviewer=self.boss,
                    priority=Priority.HIGH, deadline=timezone.now() + timedelta(days=2))
        data.update(kw)
        return Task.objects.create(**data)

    def chats(self):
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
                "title": "Printer sozlash", "description": "3-qavat", "assignee": self.worker.pk,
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
        for name, args in [("board", []), ("task_list", []), ("task_detail", [t.pk]), ("workload", []),
                           ("kpi", []), ("profile", []), ("task_create", [])]:
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200, name)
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
