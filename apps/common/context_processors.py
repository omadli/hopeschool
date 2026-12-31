"""Global template context (site config, copy, language alternates, courses).

The DB-backed globals (singletons + short lists) are cached for a short TTL so
every public page does not re-hit SQLite for the same four queries. Language
alternates stay per-request (path-dependent). Cache is busted on relevant
model saves (see ``apps.common.signals``).
"""
from django.conf import settings
from django.core.cache import cache
from django.urls import translate_url

from apps.courses.models import Course
from apps.pages.models import HeroSection, SiteCopy
from apps.siteconfig.models import SiteConfig, SocialLink

# Bump the version suffix if the cached dict shape changes.
SITE_GLOBALS_CACHE_KEY = "hopeschool:site_globals:v1"
SITE_GLOBALS_TIMEOUT = 120  # seconds; saves also bust via signals


def invalidate_site_globals_cache(**_kwargs):
    """Drop the shared site-context globals (safe to call from signals)."""
    cache.delete(SITE_GLOBALS_CACHE_KEY)


def _load_site_globals():
    return {
        "site_config": SiteConfig.get_solo(),
        "hero_section": HeroSection.get_solo(),
        "site_copy": SiteCopy.get_solo(),
        # Materialise querysets so the cache stores a stable list, not a lazy QS.
        "social_links": list(SocialLink.objects.filter(is_active=True)),
        "lead_courses": list(
            Course.objects.filter(is_active=True).only("id", "name")
        ),
    }


def site_context(request):
    """Expose global site config, editable copy, language alternates and course
    list to every template."""
    current = request.get_full_path()
    alt_urls = [
        {"code": code, "name": name, "url": translate_url(current, code)}
        for code, name in settings.LANGUAGES
    ]
    globals_ = cache.get(SITE_GLOBALS_CACHE_KEY)
    if globals_ is None:
        globals_ = _load_site_globals()
        cache.set(SITE_GLOBALS_CACHE_KEY, globals_, SITE_GLOBALS_TIMEOUT)
    return {
        **globals_,
        "alt_urls": alt_urls,
    }
