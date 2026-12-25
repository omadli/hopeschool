"""Tests for copying courses, prices, branches and contacts from the CRM."""
import copy
from unittest import mock

import requests
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.courses.models import Course
from apps.siteconfig.from_crm import pull_from_crm
from apps.siteconfig.models import Branch, SiteConfig, SocialLink

EMPTY = {"phone": "", "phone2": "", "hours": "", "channel": "", "group": "",
         "courses": [], "branches": []}


@override_settings(
    CRM_KEY="k" * 32, CRM_URL="https://crm.example",
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    },
)
class PullFromCrmTests(TestCase):
    def setUp(self):
        cache.clear()
        get = mock.patch("apps.siteconfig.from_crm.requests.get")
        self.get = get.start()
        self.addCleanup(get.stop)
        tr = mock.patch("apps.siteconfig.from_crm.translate_text",
                        side_effect=lambda text, lang: f"{lang}:{text}")
        self.translate = tr.start()
        self.addCleanup(tr.stop)
        self.data = copy.deepcopy(EMPTY)
        self.get.return_value.status_code = 200
        self.get.return_value.json.side_effect = lambda: self.data

        SocialLink.objects.all().delete()
        self.config = SiteConfig.get_solo()
        self.config.phone_primary = "+998901111111"
        self.config.phone_secondary = "+998902222222"
        self.config.working_hours_uz = "Dush–Yak, 09:00–20:00"
        self.config.working_hours_ru = "Пн–Вс"
        self.config.working_hours_en = "Mon–Sun"
        self.config.address_uz = "Eski manzil"
        self.config.telegram_bot_token = "sirli"
        self.config.save()
        SocialLink.objects.create(platform="telegram", url="https://t.me/eski")
        self.course = Course.objects.create(
            name_uz="Oʻzbek tili", name_ru="Узбекский", name_en="Uzbek", slug="ozbek-tili",
            short_description_uz="Tavsif", price=300000,
        )

    def snapshot(self):
        return [list(m.objects.order_by("pk").values())
                for m in (Course, SiteConfig, SocialLink, Branch)]

    def crm_course(self, **more):
        c = {"id": 7, "name": "O'zbek tili", "price": 320000, "shown": True, **more}
        self.data["courses"] = [c]

    def test_empty_crm_changes_nothing(self):
        before = self.snapshot()
        self.assertFalse(pull_from_crm())
        self.assertEqual(self.snapshot(), before)

    def test_bad_answers_change_nothing(self):
        before = self.snapshot()
        self.data = {**EMPTY, "phone": "+998903333333", "courses": [{"id": 1}]}
        with self.assertRaises(KeyError):
            pull_from_crm()
        self.get.return_value.status_code = 502
        with self.assertRaises(ValueError):
            pull_from_crm()
        self.get.side_effect = requests.ConnectionError
        with self.assertRaises(requests.ConnectionError):
            pull_from_crm()
        self.assertEqual(self.snapshot(), before)

    def test_contacts(self):
        self.data.update(phone="+998 90 333 33 33", hours="Dush–Shan, 08:00–19:00",
                         channel="https://t.me/yangi", group="javascript:alert(1)")
        self.assertTrue(pull_from_crm())
        c = SiteConfig.objects.get()
        self.assertEqual((c.phone_primary, c.phone_secondary), ("+998903333333", ""))
        self.assertEqual(c.working_hours_uz, "Dush–Shan, 08:00–19:00")
        self.assertEqual(c.working_hours_ru, "ru:Dush–Shan, 08:00–19:00")
        self.assertEqual((c.address_uz, c.telegram_bot_token), ("Eski manzil", "sirli"))
        self.assertEqual(SocialLink.objects.get().url, "https://t.me/yangi")
        before = self.snapshot()
        self.assertFalse(pull_from_crm(), "a second run writes nothing")
        self.assertEqual(self.snapshot(), before)

    def test_course_is_linked_by_name_and_then_followed(self):
        self.crm_course()
        self.assertTrue(pull_from_crm())
        self.course.refresh_from_db()
        self.assertEqual((self.course.crm_id, self.course.price), (7, 320000))
        self.assertEqual((self.course.name_uz, self.course.name_ru), ("Oʻzbek tili", "Узбекский"))
        self.assertFalse(pull_from_crm())
        # A new name keeps the page; its price can be taken away; hiding hides.
        self.crm_course(name="Ona tili", price=None)
        self.assertTrue(pull_from_crm())
        got = Course.objects.values("name", "name_uz", "name_ru", "price", "slug",
                                    "short_description_uz").get()
        self.assertEqual(got, {"name": "Ona tili", "name_uz": "Ona tili", "name_ru": "ru:Ona tili",
                               "price": None, "slug": "ozbek-tili", "short_description_uz": "Tavsif"})
        self.crm_course(name="Ona tili", shown=False)
        self.assertTrue(pull_from_crm())
        self.assertFalse(Course.objects.get().is_active)
        self.data["courses"] = []
        self.assertFalse(pull_from_crm(), "a course missing from the answer is left alone")

    def test_course_added_again_in_the_crm_keeps_its_page(self):
        self.crm_course()
        pull_from_crm()
        old = {"id": 7, "name": "O'zbek tili", "price": 1, "shown": False}
        new = {"id": 9, "name": "O'zbek tili", "price": 330000, "shown": True}
        self.data["courses"] = [old, new]
        self.assertTrue(pull_from_crm())
        course = Course.objects.get()
        self.assertEqual((course.pk, course.crm_id, course.is_active), (self.course.pk, 9, True))
        self.assertFalse(pull_from_crm())

    def test_new_course_appears_hidden_one_does_not(self):
        self.data["courses"] = [
            {"id": 1, "name": "Fizika", "price": 250000, "shown": True},
            {"id": 2, "name": "Ichki kurs", "price": 1, "shown": False},
        ]
        self.assertTrue(pull_from_crm())
        course = Course.objects.exclude(pk=self.course.pk).get()
        self.assertEqual((course.name_uz, course.slug, course.price), ("Fizika", "fizika", 250000))
        self.assertEqual((course.name_en, course.price_note_en), ("en:Fizika", "soum/month"))
        page = self.client.get("/uz/").content.decode()
        self.assertIn("Fizika", page)
        self.assertNotIn("Ichki kurs", page)
        self.assertEqual(self.client.get(course.get_absolute_url()).status_code, 200)

    def test_two_courses_with_one_name_are_not_guessed(self):
        Course.objects.create(name_uz="Oʻzbek tili", slug="ikkinchi")
        self.crm_course()
        before = self.snapshot()
        with self.assertLogs("apps.siteconfig.from_crm", "WARNING"):
            self.assertFalse(pull_from_crm())
        self.assertEqual(self.snapshot(), before)

    def test_translator_down_is_retried(self):
        self.translate.side_effect = lambda text, lang: ""
        self.crm_course(name="Fizika")
        pull_from_crm()
        pull_from_crm()
        self.assertEqual(self.translate.call_count, 1, "backs off after a failure")
        course = Course.objects.get(crm_id=7)
        self.assertFalse(course.name_ru)
        cache.delete("crm_translator_down")
        self.translate.side_effect = lambda text, lang: f"{lang}:{text}"
        self.assertTrue(pull_from_crm())
        course.refresh_from_db()
        self.assertEqual(course.name_ru, "ru:Fizika")

    def test_branches_replace_the_single_address(self):
        self.assertIn("Eski manzil", self.client.get("/uz/").content.decode())
        cache.clear()
        self.data["branches"] = [
            {"id": 1, "name": "Bog'iturkon", "address": "Kollej yonida", "map_url": "https://maps.example/1"},
            {"id": 2, "name": "Romitan <markaz>", "address": "", "map_url": "javascript:alert(1)"},
        ]
        self.assertTrue(pull_from_crm())
        self.assertFalse(pull_from_crm())
        page = self.client.get("/uz/").content.decode()
        for part in ("Bogʻiturkon", "Kollej yonida", "https://maps.example/1", "Romitan &lt;markaz&gt;"):
            self.assertIn(part, page)
        self.assertNotIn("javascript:alert", page)
        self.data["branches"].pop()
        self.assertTrue(pull_from_crm())
        self.assertEqual(Branch.objects.get().crm_id, 1)

    def test_admin_marks_linked_courses(self):
        self.client.force_login(get_user_model().objects.create_superuser("a", "a@b.uz", "p"))
        url = reverse("admin:courses_course_change", args=[self.course.pk])
        self.assertContains(self.client.get(url), 'name="price"')
        Course.objects.filter(pk=self.course.pk).update(crm_id=7)
        page = self.client.get(url)
        self.assertNotContains(page, 'name="price"')
        self.assertNotContains(page, 'name="is_active"')
        self.assertContains(self.client.get(reverse("admin:courses_course_changelist")), "CRM")
        delete = reverse("admin:courses_course_delete", args=[self.course.pk])
        self.assertEqual(self.client.get(delete).status_code, 403)
