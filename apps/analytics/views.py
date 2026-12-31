from datetime import timedelta

from django.contrib.admin.views.decorators import staff_member_required
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.common.utils import client_ip

from .bots import is_bot
from .dashboard import build_dashboard_data
from .geoip import backfill_pending
from .middleware import visitor_hash
from .models import VisitLog

# Files only crawlers ask for: never a person's page view.
CRAWLER_PATHS = ("/robots.txt", "/sitemap.xml")


@csrf_exempt
@require_POST
def visit_seen(request):
    """Called by the page's script: a real browser opened it, so a person did.

    Can only ever change the caller's own visits of today, hence no CSRF check.
    """
    agent = request.META.get("HTTP_USER_AGENT", "")
    if not is_bot(agent):
        VisitLog.objects.filter(
            visitor_id=visitor_hash(client_ip(request), agent),
            created_at__gte=timezone.now() - timedelta(days=1),
            is_bot=True,
        ).exclude(path__in=CRAWLER_PATHS).update(is_bot=False)
    return HttpResponse(status=204)


@staff_member_required
def dashboard_data(request):
    """AJAX: render the dashboard content partial for the requested range."""
    # Opening/refreshing the dashboard is also when we notice countries are
    # still unresolved — kick a capped background backfill (see backfill_pending).
    backfill_pending()
    context = build_dashboard_data(
        request, request.GET.get("period"),
        request.GET.get("from"), request.GET.get("to"),
    )
    return render(request, "admin/_dashboard_content.html", context)
