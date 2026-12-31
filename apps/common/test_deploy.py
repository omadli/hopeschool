"""Production-hardening checks for ``config.settings``.

The security block in settings.py only activates when ``DEBUG=False``. Django's
test runner forces ``DEBUG=False`` *after* settings import, so the block is never
exercised by the in-process test suite. These tests therefore spawn a child
``manage.py`` with the production environment to assert the real behaviour:

* ``check --deploy`` reports zero security issues, and
* the fail-fast guards reject the insecure dev SECRET_KEY / wildcard hosts.
"""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from django.conf import settings
from django.db import connection
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext

from apps.analytics.middleware import VisitLogMiddleware
from apps.analytics.models import VisitLog

# A throwaway but non-"insecure" key so the SECRET_KEY guard passes.
_STRONG_KEY = "test-only-strong-key-" + "z" * 50

PROD_ENV = {
    "DEBUG": "False",
    "SECRET_KEY": _STRONG_KEY,
    "ALLOWED_HOSTS": "hopeschool.uz,www.hopeschool.uz",
}


def _run_manage(args, extra_env):
    """Run ``manage.py <args>`` in a child process with a production-like env."""
    env = dict(os.environ)
    env.update(extra_env)
    # The error messages contain U+02BB; force UTF-8 so capture never fails on
    # a cp1251 Windows console.
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, str(settings.BASE_DIR / "manage.py"), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        cwd=str(settings.BASE_DIR),
    )


class DeployHardeningTests(SimpleTestCase):
    def test_deploy_check_is_clean_in_production(self):
        proc = _run_manage(["check", "--deploy"], PROD_ENV)
        combined = proc.stdout + proc.stderr
        self.assertEqual(proc.returncode, 0, msg=combined)
        # The four HTTPS warnings Django raises without our hardening block.
        for code in ("W004", "W008", "W012", "W016"):
            self.assertNotIn(code, combined, msg=f"{code} still raised:\n{combined}")

    def test_insecure_secret_key_is_rejected(self):
        proc = _run_manage(
            ["check"],
            {**PROD_ENV, "SECRET_KEY": "django-insecure-dev-only-key"},
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("SECRET_KEY", proc.stderr)

    def test_wildcard_allowed_hosts_is_rejected(self):
        proc = _run_manage(["check"], {**PROD_ENV, "ALLOWED_HOSTS": "*"})
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("ALLOWED_HOSTS", proc.stderr)

    def test_debug_dev_keeps_http_cookies(self):
        """Sanity: with DEBUG=True the secure-cookie flags stay off (dev http)."""
        self.assertFalse(getattr(settings, "SESSION_COOKIE_SECURE", False))
        self.assertFalse(getattr(settings, "CSRF_COOKIE_SECURE", False))


class PageCacheTests(TestCase):
    """Opening a page must not write to the database, or it fails while SQLite is busy."""

    def test_page_views_skip_the_cache_table(self):
        for _visit in range(2):
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.client.get("/uz/").status_code, 200)
            for query in queries.captured_queries:
                self.assertNotIn("hopeschool_cache", query["sql"])

    def test_visit_is_logged_after_the_page_is_sent(self):
        request = RequestFactory().get("/uz/")
        response = VisitLogMiddleware(lambda _request: HttpResponse())(request)
        self.assertEqual(VisitLog.objects.count(), 0)
        response.close()
        self.assertEqual(VisitLog.objects.count(), 1)

    def test_saved_content_shows_up_in_every_worker(self):
        """Two caches stand for two workers: neither may keep the old page after a save."""
        from django.core.cache.backends.locmem import LocMemCache

        from apps.analytics.models import VisitLog
        from apps.common.fresh import cache_key
        from apps.siteconfig.models import SiteConfig, SocialLink

        with tempfile.TemporaryDirectory() as folder, override_settings(CONTENT_STAMP=Path(folder) / "stamp"):
            workers = [LocMemCache(f"worker-{n}", {"KEY_FUNCTION": cache_key}) for n in range(2)]

            def fill():
                for worker in workers:
                    worker.set("page", "old")

            def seen():
                return [worker.get("page") for worker in workers]

            fill()
            self.assertEqual(seen(), ["old", "old"])
            with self.captureOnCommitCallbacks(execute=True):
                VisitLog.objects.create(path="/uz/")
            self.assertEqual(seen(), ["old", "old"], "a visit is not content")

            with self.captureOnCommitCallbacks(execute=True):
                link = SocialLink.objects.create(url="https://t.me/x")
                self.assertEqual(seen(), ["old", "old"], "not before the commit")
            self.assertEqual(seen(), [None, None])

            for change in (SiteConfig.get_solo().save, link.delete):
                time.sleep(0.02)  # the file system's clock moves in steps
                fill()
                with self.captureOnCommitCallbacks(execute=True):
                    change()
                self.assertEqual(seen(), [None, None])

    def test_page_cache_is_in_memory(self):
        # The test runner swaps this cache for a dummy, so ask a real process.
        proc = _run_manage(
            ["shell", "-c", "from django.conf import settings; print(settings.CACHES['fragments']['BACKEND'])"],
            PROD_ENV,
        )
        self.assertIn("LocMemCache", proc.stdout, msg=proc.stderr)
