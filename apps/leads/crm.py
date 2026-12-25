"""Deliver leads to the CRM (crm.hopeschool.uz).

A lead is always saved here first. The post_save signal then sends it from a
background thread; if the CRM is unreachable the lead stays ``WAIT`` and
``manage.py send_to_crm`` (run by a timer) retries it. The CRM remembers our
lead id, so sending the same lead again never creates a second one.
"""
import hashlib
import hmac
import json
import logging
import time
from urllib.parse import parse_qs, urlparse

import requests
from django.conf import settings

from .models import Lead

logger = logging.getLogger(__name__)


def _ad(referrer):
    """Campaign name from the page URL (?utm_campaign= / ?utm_source=)."""
    if not referrer.startswith(("http://", "https://")):
        return referrer
    try:
        query = parse_qs(urlparse(referrer).query)
    except ValueError:
        return ""
    return (query.get("utm_campaign") or query.get("utm_source") or [""])[0]


def _payload(lead):
    # The CRM is Uzbek-only and matches courses by name; the visitor may have
    # submitted the form in another language.
    course = (lead.course.name_uz or lead.course.name) if lead.course else ""
    return {
        # The time keeps ids unique even if this database is restored from a
        # backup and starts handing out the same numbers again.
        "id": f"{lead.pk}-{int(lead.created_at.timestamp())}",
        "name": lead.full_name,
        "phone": lead.phone,
        "note": lead.message,
        "course": course,
        "source": lead.source.slug if lead.source else "",
        "source_name": lead.source.name if lead.source else "",
        "ad": _ad(lead.referrer),
        "at": int(lead.created_at.timestamp()),
    }


def sign(key, at, body):
    """hex(HMAC-SHA256(key, "<at>.<body>")) — must match the CRM's site.rs."""
    return hmac.new(key.encode(), f"{at}.".encode() + body, hashlib.sha256).hexdigest()


def send_to_crm(lead):
    """Send one lead. Returns True once the CRM has it. Never raises."""
    if not settings.CRM_KEY:
        return False
    try:
        # Sign the exact bytes that go on the wire.
        body = json.dumps(_payload(lead), ensure_ascii=False).encode()
        at = int(time.time())
        resp = requests.post(
            f"{settings.CRM_URL}/api/open/site",
            data=body,
            headers={
                "Content-Type": "application/json",
                "X-Imzo": f"{at}.{sign(settings.CRM_KEY, at, body)}",
            },
            timeout=10,
            allow_redirects=False,
        )
        if resp.status_code not in (200, 422):
            logger.warning("CRM returned %s for lead %s", resp.status_code, lead.pk)
            return False
        # 422: the data itself is wrong (e.g. a phone typed in the admin), so a
        # retry cannot help. Anything else is temporary.
        ok = resp.status_code == 200
        if not ok:
            logger.error("CRM rejected lead %s: %s", lead.pk, resp.text[:300])
        # update(), not save(): the Telegram thread writes the same row.
        Lead.objects.filter(pk=lead.pk).update(
            crm_state=Lead.CrmState.SENT if ok else Lead.CrmState.BAD
        )
        return ok
    except Exception:
        logger.exception("Could not send lead %s to the CRM", lead.pk)
        return False
