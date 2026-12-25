import threading

from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

from .crm import send_to_crm
from .models import Lead
from .notifications import notify_new_lead


@receiver(post_save, sender=Lead, dispatch_uid="leads_notify_new_lead")
def lead_created(sender, instance, created, **kwargs):
    """On a new lead, notify Telegram and send it to the CRM after the commit.

    Each runs in its own daemon thread, so neither HTTP request delays or breaks
    the user's submission, nor waits for the other. This is the single place
    threads are spawned.
    """
    if not created:
        return

    def _dispatch():
        for target in (notify_new_lead, send_to_crm):
            threading.Thread(target=target, args=(instance,), daemon=True).start()

    transaction.on_commit(_dispatch)
