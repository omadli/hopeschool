"""Add VisitLog.is_bot and sort the existing rows. No row is deleted.

New visits are confirmed by the page's own script; old ones have no such proof,
so this is a best guess per visitor-day. A visitor counts as a person if they do
not name themselves a bot, never asked for robots.txt or sitemap.xml, and either
are in Uzbekistan, came from another site, or loaded the web manifest (which
only real browsers do).
"""
from django.db import migrations, models
from django.db.models import Q

from apps.analytics.bots import bot_name, is_bot

CRAWLER_PATHS = ("/robots.txt", "/sitemap.xml")


def sort_rows(apps, schema_editor):
    VisitLog = apps.get_model("analytics", "VisitLog")
    rows = VisitLog.objects.all()
    named = [a for a in rows.values_list("user_agent", flat=True).distinct() if is_bot(a)]
    for agent in named:
        rows.filter(user_agent=agent).update(
            is_bot=True, device_type="bot", browser=bot_name(agent))

    rest = rows.filter(is_bot=False)
    crawlers = rest.filter(path__in=CRAWLER_PATHS).values("visitor_id")
    outside = ~Q(referrer="") & ~Q(referrer__icontains="hopeschool")
    people = rest.filter(
        Q(country_code__in=("UZ", "ZZ")) | Q(path="/site.webmanifest") | outside
    ).exclude(visitor_id__in=crawlers).values_list("visitor_id", flat=True)
    # Read first: the update below changes what these queries match.
    people = set(people)
    others = [pk for pk, visitor in rest.values_list("pk", "visitor_id")
              if visitor not in people]
    for i in range(0, len(others), 500):
        rows.filter(pk__in=others[i:i + 500]).update(is_bot=True)


class Migration(migrations.Migration):

    dependencies = [("analytics", "0003_visitlog_visitor_id")]

    operations = [
        migrations.AddField(
            model_name="visitlog",
            name="is_bot",
            field=models.BooleanField(
                db_default=False, db_index=True, default=False, verbose_name="Bot"),
        ),
        migrations.RunPython(sort_rows, migrations.RunPython.noop),
    ]
