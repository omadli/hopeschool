"""Admin edits show up on the site at once, although each worker caches in its own RAM.

Every saved content row touches one small file. Its time is a part of each cache
key, so all workers stop seeing the old entries on their next request. Reading
the time is one `stat`, without the database.
"""
import os
from pathlib import Path

from django.conf import settings
from django.db import transaction

CONTENT_APPS = {
    "certificates", "courses", "gallery", "news", "pages", "siteconfig", "teachers", "testimonials",
}


def cache_key(key, prefix, version):
    """KEY_FUNCTION of the "fragments" and "solo" caches."""
    try:
        stamp = os.stat(settings.CONTENT_STAMP).st_mtime_ns
    except FileNotFoundError:
        stamp = 0
    # A page being built during the save can still store old HTML under the new
    # key; the 60 s timeout is the ceiling for that.
    return f"{prefix}:{version}:{stamp}:{key}"


def content_changed(sender, **_kwargs):
    # m2m_changed sends the join table: it lives in the same app.
    if sender._meta.app_label in CONTENT_APPS:
        # After the commit: earlier, a worker would cache the old row again.
        transaction.on_commit(Path(settings.CONTENT_STAMP).touch, robust=True)
