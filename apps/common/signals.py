"""Signal receivers for apps.common (cache busting, etc.)."""
from django.db.models.signals import post_delete, post_save

from apps.common.context_processors import invalidate_site_globals_cache


def _connect_site_globals_invalidation():
    """Bust the site-context cache when any of its source models change."""
    # Lazy imports: models may not be ready when this module is first imported.
    from apps.courses.models import Course
    from apps.pages.models import HeroSection, SiteCopy
    from apps.siteconfig.models import SiteConfig, SocialLink

    models = (SiteConfig, SocialLink, HeroSection, SiteCopy, Course)
    for model in models:
        post_save.connect(
            invalidate_site_globals_cache,
            sender=model,
            dispatch_uid=f"site_globals_bust_save_{model._meta.label}",
        )
        post_delete.connect(
            invalidate_site_globals_cache,
            sender=model,
            dispatch_uid=f"site_globals_bust_delete_{model._meta.label}",
        )
