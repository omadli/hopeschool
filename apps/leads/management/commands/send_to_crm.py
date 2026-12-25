"""Exchange data with the CRM (run by send-to-crm.timer): first copy courses and
contacts from it, then retry the leads it has not received yet."""
import logging
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.leads.crm import send_to_crm
from apps.leads.models import Lead
from apps.siteconfig.from_crm import pull_from_crm

logger = logging.getLogger(__name__)

BATCH = 100
RECHECK_DAYS = 7


class Command(BaseCommand):
    help = "CRM'ga yetib bormagan arizalarni qayta yuboradi."

    def add_arguments(self, parser):
        parser.add_argument(
            "--old", action="store_true",
            help="Ulanishdan oldingi arizalarni ham yuboradi.",
        )

    def handle(self, *args, **options):
        if not settings.CRM_KEY:
            self.stdout.write("CRM_KEY berilmagan, hech narsa yuborilmaydi.")
            return
        try:
            if pull_from_crm():
                self.stdout.write("Kurs va aloqa ma'lumoti yangilandi.")
        except Exception:
            # Leads matter more: they are still sent, the copy waits for the next run.
            logger.exception("Could not copy data from the CRM")
        if options["old"]:
            Lead.objects.filter(crm_state=Lead.CrmState.OLD).update(
                crm_state=Lead.CrmState.WAIT
            )
        leads = Lead.objects.select_related("course", "source").order_by("pk")
        # A rejected lead (BAD) is not waiting any more, so it cannot block others.
        waiting = list(leads.filter(crm_state=Lead.CrmState.WAIT)[:BATCH])
        failed = [lead.pk for lead in waiting if not send_to_crm(lead)]
        # Once a day re-offer last week's leads: the CRM skips those it has, so
        # this only restores what it lost (for example after a backup restore).
        if not failed and cache.add("crm_recheck", 1, 24 * 60 * 60):
            since = timezone.now() - timedelta(days=RECHECK_DAYS)
            recent = leads.filter(crm_state=Lead.CrmState.SENT, created_at__gte=since)
            failed = [lead.pk for lead in recent if not send_to_crm(lead)]
            if failed:
                cache.delete("crm_recheck")
        self.stdout.write(f"Yuborildi: {len(waiting)}, xato: {len(failed)}")
        if failed:
            raise CommandError(f"CRM olmadi: {failed}")
