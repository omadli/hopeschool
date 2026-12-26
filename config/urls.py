from django.conf import settings
from django.conf.urls.i18n import i18n_patterns
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.sitemaps.views import sitemap
from django.urls import include, path, re_path

from apps.analytics.views import dashboard_data, visit_seen
from apps.common.sitemaps import sitemaps
from apps.common.views import admin_web_manifest, robots_txt, web_manifest
from apps.leads.views import crm_form, lead_create

urlpatterns = [
    # Dedicated admin PWA manifest — kept under the obfuscated ADMIN_URL prefix
    # (and listed before the admin include so it is not swallowed by it) so the
    # real admin path it reveals stays as hidden as the admin itself.
    path(settings.ADMIN_URL + "app.webmanifest", admin_web_manifest, name="admin_web_manifest"),
    # Global admin-dashboard AJAX endpoint — same reasoning: must precede the
    # admin.site.urls catch-all or it would 404 inside the admin's own resolver.
    path(settings.ADMIN_URL + "dashboard-data/", dashboard_data, name="admin_dashboard_data"),
    path(settings.ADMIN_URL, admin.site.urls),
    path("i18n/", include("django.conf.urls.i18n")),  # set_language (outside i18n_patterns)
    path("ckeditor5/", include("django_ckeditor_5.urls")),
    path("tashrif/", visit_seen, name="visit_seen"),  # the page tells it was opened by a person
    path("ariza/", lead_create, name="lead_create"),  # lead submit (no lang prefix)
    re_path(r"^f/(?P<slug>[a-z0-9-]+)/?$", crm_form, name="crm_form"),  # forms made in the CRM

    # SEO (outside i18n_patterns: single canonical, no language prefix)
    path("sitemap.xml", sitemap, {"sitemaps": sitemaps},
         name="django.contrib.sitemaps.views.sitemap"),
    path("robots.txt", robots_txt, name="robots_txt"),
    path("site.webmanifest", web_manifest, name="web_manifest"),
]

urlpatterns += i18n_patterns(
    path("", include("apps.pages.urls")),
    path("", include("apps.courses.urls")),
    path("", include("apps.teachers.urls")),
    path("", include("apps.gallery.urls")),
    path("", include("apps.news.urls")),
    path("", include("apps.certificates.urls")),
    prefix_default_language=True,
)

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
