"""Copy the public data kept in the CRM: courses, prices, branches, contacts.

The CRM is where staff edit these; the site keeps its own copy, so pages never
wait for the CRM and keep working while it is down. ``manage.py send_to_crm``
(run by a timer) calls :func:`pull_from_crm`.

Rules:
  * An empty value in the CRM never clears what the site already shows.
  * Only the fields listed here are touched. Descriptions, pictures, icons and
    reviewed translations stay under the site admin.
  * Nothing is written when nothing changed.
"""
import logging
import re
import time

import requests
from django.conf import settings
from django.core.cache import cache, caches
from django.core.cache.utils import make_template_fragment_key
from django.db.models import Max
from django.utils.text import slugify

from apps.common.translation import target_languages, translate_text
from apps.common.utils import normalize_phone
from apps.courses.models import Course
from apps.leads.crm import sign

from .models import Branch, SiteConfig, SocialLink

logger = logging.getLogger(__name__)

PRICE_NOTE = {"uz": "soʻm/oy", "ru": "сум/месяц", "en": "soum/month"}


def _key(name):
    """Compare names the way the CRM does: it writes ' where the site has ʻ."""
    return re.sub("[ʻʼ‘’`]", "'", name.strip().lower())


def _uz(text):
    """The site's spelling of oʻ/gʻ and the apostrophe sign."""
    text = re.sub("(?<=[OoGg])['‘’`]", "ʻ", text.strip())
    return re.sub("['‘’`]", "ʼ", text)


def _translate(text, lang):
    """Machine translation that backs off for an hour after a failure.

    The free translator refuses bursts; asking again for every text on every
    run would hold up the leads sent by the same command and prolong the ban.
    """
    if cache.get("crm_translator_down"):
        return ""
    translated = translate_text(text, lang)
    if not translated:
        cache.set("crm_translator_down", 1, 60 * 60)
    return translated


def _link(url):
    return url if url.startswith("https://") else ""


def _fetch():
    """The CRM's answer, checked completely before anything is written."""
    at = int(time.time())
    resp = requests.get(
        f"{settings.CRM_URL}/api/open/site",
        headers={"X-Imzo": f"{at}.{sign(settings.CRM_KEY, at, b'')}"},
        timeout=10,
        allow_redirects=False,
    )
    if resp.status_code != 200:
        raise ValueError(f"CRM returned {resp.status_code}")
    data = resp.json()
    return {
        "phone": normalize_phone(data["phone"].strip()),
        "phone2": normalize_phone(data["phone2"].strip()),
        "hours": _uz(data["hours"]),
        "channel": _link(data["channel"]),
        "group": _link(data["group"]),
        "courses": [
            {
                "id": int(c["id"]),
                "name": _uz(c["name"]),
                "price": None if c["price"] is None else int(c["price"]),
                "shown": c["shown"] is True,
            }
            for c in data["courses"]
        ],
        "branches": [
            {
                "id": int(b["id"]),
                "name": _uz(b["name"]),
                "address": _uz(b["address"]),
                "map_url": _link(b["map_url"]),
            }
            for b in data["branches"]
        ],
    }


def _put(obj, texts=None, **values):
    """Set what differs and save only that. Returns True if anything changed.

    ``texts`` are translated fields: a new Uzbek text drops the old translations
    and gets machine ones. If the translator is down they stay empty (the page
    falls back to Uzbek) and a later run tries again.
    """
    fields = {name for name, value in values.items() if getattr(obj, name) != value}
    for name in fields:
        setattr(obj, name, values[name])
    for name, text in (texts or {}).items():
        langs = target_languages("uz")
        old = getattr(obj, f"{name}_uz") or ""
        if _key(old) != _key(text):
            setattr(obj, f"{name}_uz", text)
            for lang in langs:
                setattr(obj, f"{name}_{lang}", "")
            fields |= {name, f"{name}_uz", *(f"{name}_{lang}" for lang in langs)}
        for lang in langs:
            if text and not getattr(obj, f"{name}_{lang}"):
                translated = _translate(text, lang)
                if translated:
                    max_length = obj._meta.get_field(name).max_length
                    setattr(obj, f"{name}_{lang}", translated[:max_length])
                    fields.add(f"{name}_{lang}")
    if obj._state.adding:
        obj.save()
    elif fields:
        if hasattr(obj, "updated_at"):
            fields.add("updated_at")
        # Not a full save: an admin may be editing other fields of this row.
        obj.save(update_fields=fields)
    return bool(fields)


def _free_slug(name, crm_id):
    slug = slugify(_key(name).replace("'", "")) or f"kurs-{crm_id}"
    return f"{slug}-{crm_id}" if Course.objects.filter(slug=slug).exists() else slug


def _courses(rows):
    changed = False
    live = {c["id"] for c in rows if c["shown"]}
    # Shown ones first: a course that was archived and added again under the
    # same name must take over the site's page, not get a second, empty one.
    for c in sorted(rows, key=lambda c: not c["shown"]):
        course = Course.objects.filter(crm_id=c["id"]).first()
        if not course:
            same = [
                x for x in Course.objects.all()
                if _key(x.name_uz or x.name) == _key(c["name"])
                and (x.crm_id is None or (c["shown"] and x.crm_id not in live))
            ]
            if len(same) > 1:
                logger.warning("Several site courses are named %r, none linked", c["name"])
                continue
            if same:
                course = same[0]
            elif c["shown"]:
                last = Course.objects.aggregate(n=Max("order"))["n"]
                course = Course(
                    slug=_free_slug(c["name"], c["id"]),
                    order=0 if last is None else last + 1,
                    **{f"price_note_{lang}": note for lang, note in PRICE_NOTE.items()},
                )
            else:
                continue
        changed |= _put(
            course, {"name": c["name"]},
            crm_id=c["id"], price=c["price"], is_active=c["shown"],
        )
    return changed


def _branches(rows):
    gone = Branch.objects.exclude(crm_id__in=[b["id"] for b in rows])
    changed = gone.exists()
    if changed:
        gone.delete()
    for b in rows:
        branch = Branch.objects.filter(crm_id=b["id"]).first() or Branch(crm_id=b["id"])
        changed |= _put(
            branch, {"name": b["name"], "address": b["address"]}, map_url=b["map_url"],
        )
    return changed


def _contacts(data):
    changed = False
    config = SiteConfig.objects.get_or_create(pk=SiteConfig.singleton_instance_id)[0]
    if data["phone"]:
        # The two numbers go together, so a second one can also be removed.
        changed |= _put(config, phone_primary=data["phone"], phone_secondary=data["phone2"])
    if data["hours"]:
        changed |= _put(config, {"working_hours": data["hours"]})
    for platform, url in (("telegram", data["channel"]), ("telegram_group", data["group"])):
        links = SocialLink.objects.filter(platform=platform, is_active=True)
        if url and not links.filter(url=url).exists():
            changed |= _put(links.first() or SocialLink(platform=platform), url=url)
    return changed


def pull_from_crm():
    """Returns True if the site changed. Raises if the CRM did not answer properly."""
    data = _fetch()
    changed = False
    try:
        changed |= _contacts(data)
        changed |= _branches(data["branches"])
        changed |= _courses(data["courses"])
    finally:
        # Also after a failure halfway: what was written must become visible.
        cache.delete_many(["ctx:social_links", "ctx:lead_courses", "ctx:branches"])
        if changed:
            caches["fragments"].delete_many([
                make_template_fragment_key("landing_courses", [code])
                for code, _name in settings.LANGUAGES
            ])
    return changed
