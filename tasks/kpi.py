"""Yuklama va KPI hisob-kitoblari."""
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone

from .models import OPEN_STATUSES, PRIORITY_WEIGHT, Priority, Status, Task

User = get_user_model()


@dataclass
class Workload:
    user: object
    new: int = 0
    in_progress: int = 0
    review: int = 0
    overdue: int = 0
    weighted: int = 0

    @property
    def open_total(self):
        return self.new + self.in_progress + self.review


def workload():
    rows = {u.id: Workload(user=u) for u in User.objects.filter(is_active=True)}
    now = timezone.now()
    for t in Task.objects.filter(status__in=OPEN_STATUSES).only("assignee_id", "status", "priority", "deadline"):
        row = rows.get(t.assignee_id)
        if not row:
            continue
        if t.status == Status.NEW:
            row.new += 1
        elif t.status == Status.IN_PROGRESS:
            row.in_progress += 1
        else:
            row.review += 1
        if t.deadline < now:
            row.overdue += 1
        row.weighted += PRIORITY_WEIGHT[Priority(t.priority)]
    return sorted(rows.values(), key=lambda r: (-r.weighted, -r.open_total))


@dataclass
class Kpi:
    user: object
    completed: int = 0
    on_time: int = 0
    returned: int = 0
    points: float = 0
    overdue_open: int = 0
    durations: list = field(default_factory=list)

    @property
    def on_time_pct(self):
        return round(100 * self.on_time / self.completed) if self.completed else None

    @property
    def return_rate_pct(self):
        return round(100 * self.returned / self.completed) if self.completed else None

    @property
    def avg_hours(self):
        return round(sum(self.durations) / len(self.durations), 1) if self.durations else None

    @property
    def score(self):
        """0-100 oralig'idagi yakuniy ball.

        60% vaqtida bajarish, 25% birinchi urinishda qabul qilinish, 15% muddati o'tgan ochiq vazifalar yo'qligi.
        """
        if not self.completed and not self.overdue_open:
            return None
        on_time = (self.on_time / self.completed) if self.completed else 0
        first_pass = (1 - min(self.returned, self.completed) / self.completed) if self.completed else 0
        backlog = 1 / (1 + self.overdue_open)
        return round(60 * on_time + 25 * first_pass + 15 * backlog)


def period_bounds(start_date, end_date):
    tz = timezone.get_current_timezone()
    start = timezone.make_aware(datetime.combine(start_date, time.min), tz)
    end = timezone.make_aware(datetime.combine(end_date + timedelta(days=1), time.min), tz)
    return start, end


def kpi(start_date, end_date):
    start, end = period_bounds(start_date, end_date)
    rows = {u.id: Kpi(user=u) for u in User.objects.filter(is_active=True)}
    done = Task.objects.filter(status=Status.DONE, completed_at__gte=start, completed_at__lt=end)
    for t in done:
        row = rows.get(t.assignee_id)
        if not row:
            continue
        row.completed += 1
        weight = PRIORITY_WEIGHT[Priority(t.priority)]
        if t.completed_on_time:
            row.on_time += 1
            row.points += weight
        else:
            row.points += weight / 2
        row.returned += 1 if t.return_count else 0
        begin = t.started_at or t.created_at
        finish = t.submitted_at or t.completed_at
        row.durations.append(max((finish - begin).total_seconds(), 0) / 3600)
    now = timezone.now()
    for t in Task.objects.filter(status__in=OPEN_STATUSES, deadline__lt=now).only("assignee_id"):
        if t.assignee_id in rows:
            rows[t.assignee_id].overdue_open += 1
    return sorted(rows.values(), key=lambda r: (-(r.score or -1), -r.points))
