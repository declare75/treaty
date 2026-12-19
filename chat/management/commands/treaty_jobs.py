import os
import time
from datetime import timedelta
import requests
from django.core.management.base import BaseCommand
from django.db import close_old_connections
from django.db.models import F
from django.utils import timezone
from chat import billing, push
from chat.models import Hold, Operation, Notice, PushJob, CustomUser


class Command(BaseCommand):
    help = "Release undisputed lesson reserves, reconcile payments and send scheduled Web Push."

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true")

    def handle(self, *args, **options):
        while True:
            close_old_connections()
            self.run_jobs()
            if not options["loop"]:
                break
            time.sleep(60)

    def run_jobs(self):
        now = timezone.now()
        CustomUser.objects.filter(is_active=False,blocked_until__lte=now).update(is_active=True,blocked_until=None)
        missed = Hold.objects.filter(status="held",lesson__status="scheduled",
            lesson__date_time__lte=now-F("lesson__duration"))
        for lesson_id in list(missed.values_list("lesson_id",flat=True)):
            billing.refund_missed(lesson_id)
        for pk in Hold.objects.filter(status="held",release_at__lte=now).values_list("pk",flat=True):
            billing.settle(pk)
        for op in Operation.objects.filter(status="pending",external__isnull=False):
            try:
                billing.reconcile(op.pk,billing.provider(op))
            except (ValueError,requests.RequestException,KeyError):
                self.stderr.write(f"Не удалось подтвердить операцию {op.pk}")
        if not (os.getenv("VAPID_PRIVATE_KEY") and os.getenv("VAPID_CONTACT")):
            return
        for event in Notice.objects.filter(pushed=False,read=False,due__lte=now,
                due__gt=now-timedelta(minutes=30)).select_related("lesson"):
            if event.reminder and (event.lesson.status!="scheduled" or event.lesson.date_time<=now):
                continue
            if push.deliver(event.user_id,event.title,"/chats/notices/"):
                Notice.objects.filter(pk=event.pk).update(pushed=True)
        PushJob.objects.filter(created__lt=now-timedelta(minutes=30)).delete()
        for job in PushJob.objects.order_by("pk")[:200]:
            if push.deliver(job.user_id,job.title,job.path):
                job.delete()
