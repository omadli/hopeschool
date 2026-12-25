from modeltranslation.translator import TranslationOptions, register

from .models import Branch, SiteConfig


@register(SiteConfig)
class SiteConfigTR(TranslationOptions):
    fields = ("site_name", "tagline", "address", "working_hours",
              "seo_title", "seo_description")


@register(Branch)
class BranchTR(TranslationOptions):
    fields = ("name", "address")
