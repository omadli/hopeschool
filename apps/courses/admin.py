from django.contrib import admin
from modeltranslation.admin import TabbedTranslationAdmin
from unfold.admin import ModelAdmin, TabularInline

from apps.common.admin import AutoTranslateAdminMixin

from .models import Course, CourseCategory, CourseImage


class CourseImageInline(TabularInline):
    model = CourseImage
    extra = 1
    fields = ("image", "caption", "order", "is_active")
    ordering = ("order",)


@admin.register(CourseCategory)
class CourseCategoryAdmin(AutoTranslateAdminMixin, ModelAdmin, TabbedTranslationAdmin):
    list_display = ("name", "is_active", "order")
    list_editable = ("is_active", "order")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(Course)
class CourseAdmin(AutoTranslateAdminMixin, ModelAdmin, TabbedTranslationAdmin):
    list_display = ("name", "category", "price", "is_featured", "is_active", "in_crm", "order")
    # is_active is not editable here: for a course linked to the CRM the next
    # sync would silently undo it. The form handles both cases.
    list_editable = ("is_featured", "order")
    list_filter = ("category", "is_featured", "is_active")
    search_fields = ("name", "short_description")
    prepopulated_fields = {"slug": ("name",)}
    inlines = [CourseImageInline]
    fieldsets = (
        (None, {"fields": ("category", "name", "slug", "short_description", "description")}),
        ("Tafsilotlar", {"fields": ("duration_text", "group_size", "icon", "image", "is_featured")}),
        ("Video", {"fields": ("video_url", "video_file")}),
        ("Narx", {"fields": ("price", "price_note", "is_price_visible"),
                  "description": "CRM bilan ulangan kursning nomi, narxi va saytda ko'rinishi "
                                 "crm.hopeschool.uz'da o'zgartiriladi: Sozlamalar, Kurslar."}),
        ("Holat", {"fields": ("is_active", "order")}),
        ("SEO", {"fields": ("meta_title", "meta_description", "og_image"), "classes": ("collapse",)}),
    )

    @admin.display(description="CRM", boolean=True)
    def in_crm(self, obj):
        return obj.crm_id is not None

    def get_readonly_fields(self, request, obj=None):
        return ("price", "is_active") if obj and obj.crm_id else ()

    def has_delete_permission(self, request, obj=None):
        # It would come back empty with the next sync: hide it in the CRM instead.
        return not (obj and obj.crm_id) and super().has_delete_permission(request, obj)
