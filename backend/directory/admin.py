from django import forms
from django.contrib import admin, messages
from django.contrib.admin.widgets import FilteredSelectMultiple
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.utils import timezone

from . import services
from .models import Area, Category, EmergencyContact, Provider, ProviderPhone, User
from .utils import normalize_phone


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    """Django's user pages, changed for a user with an email or phone instead of a username."""
    ordering = ["-created_at"]
    list_display = ["__str__", "email", "phone", "is_staff", "is_active", "created_at"]
    list_filter = ["is_staff", "is_active"]
    search_fields = ["name", "email", "phone"]
    readonly_fields = ["last_login", "created_at"]
    fieldsets = [
        (None, {"fields": ["name", "email", "phone", "password"]}),
        ("Access", {"fields": ["is_active", "is_staff", "is_superuser", "groups", "user_permissions"]}),
        ("Dates", {"fields": ["last_login", "created_at"]}),
    ]
    add_fieldsets = [(None, {"fields": ["name", "email", "phone", "usable_password", "password1", "password2"]})]


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ["name_en", "name_bn", "is_active"]


@admin.register(Area)
class AreaAdmin(admin.ModelAdmin):
    list_display = ["name_en", "level", "parent", "is_active"]
    list_filter = ["level", "is_active"]
    list_select_related = ["parent"]
    search_fields = ["name_en", "name_bn"]
    autocomplete_fields = ["parent"]


@admin.register(EmergencyContact)
class EmergencyContactAdmin(admin.ModelAdmin):
    """Everyone sees these numbers without login, so only superusers may touch them."""
    list_display = ["name", "number", "details", "position", "is_active"]

    def only_superusers(self, request, obj=None):
        return request.user.is_active and request.user.is_superuser

    has_module_permission = has_view_permission = has_add_permission = only_superusers
    has_change_permission = has_delete_permission = only_superusers


# Providers

def area_path(area):
    """Dhaka City > Mirpur > Mirpur 1, because names like Mirpur exist twice."""
    names = [area.name_en]
    while area.parent and area.parent.level != Area.Level.DIVISION:
        area = area.parent
        names.insert(0, area.name_en)
    return " > ".join(names)


class AreaChoice(forms.ModelChoiceField):
    def label_from_instance(self, area):
        return area_path(area)


class AreasChoice(forms.ModelMultipleChoiceField):
    def label_from_instance(self, area):
        return area_path(area)


PLACES = Area.objects.exclude(level=Area.Level.DIVISION).select_related("parent__parent__parent")


class ProviderForm(forms.ModelForm):
    base_area = AreaChoice(PLACES, required=False, help_text="Where they are based.")
    areas = AreasChoice(
        PLACES, required=False, widget=FilteredSelectMultiple("service areas", is_stacked=False),
        label="Service areas", help_text="Every place they serve, the base included. Search uses this list.",
    )

    class Meta:
        model = Provider
        fields = ["status", "display_name", "categories", "base_area", "areas", "shop_address", "relation"]
        widgets = {"categories": forms.CheckboxSelectMultiple}
        help_texts = {"status": "Choose Published only after you called the number and they agreed to be listed."}

    def clean(self):
        data = super().clean()
        if data.get("status") == Provider.Status.PUBLISHED and "areas" in data and not data["areas"]:
            self.add_error("areas", "A published provider needs at least one service area.")
        return data


class PhoneForm(forms.ModelForm):
    number = forms.CharField(max_length=30)  # room for spaces and dashes

    def clean_number(self):
        number = normalize_phone(self.cleaned_data["number"])
        if not number:
            raise forms.ValidationError("Enter a mobile number like 01XXXXXXXXX.")
        return number


class PhoneInline(admin.TabularInline):
    model = ProviderPhone
    form = PhoneForm
    extra = 0
    min_num = 1

    def get_formset(self, request, obj=None, **kwargs):
        return super().get_formset(request, obj, validate_min=True, **kwargs)  # never without a number


@admin.register(Provider)
class ProviderAdmin(admin.ModelAdmin):
    form = ProviderForm
    inlines = [PhoneInline]
    list_display = ["display_name", "status", "base_area", "created_at", "verified_at"]
    list_filter = ["status", "categories"]
    list_select_related = ["base_area"]
    search_fields = ["display_name", "phones__number"]
    ordering = ["-created_at"]
    actions = ["suspend"]
    readonly_fields = [
        "suggested_area", "submitted_by", "verified_by", "verified_at", "consent_at", "created_at",
    ]
    fieldsets = [
        (None, {"fields": ["status"]}),
        ("Listing", {"fields": ["display_name", "categories", "base_area", "areas", "suggested_area", "shop_address"]}),
        ("History", {"fields": ["relation", "submitted_by", "created_at", "verified_by", "verified_at", "consent_at"]}),
    ]

    def save_model(self, request, provider, form, change):
        if not change:
            provider.submitted_by = request.user
        if "status" in form.changed_data:
            if provider.status == Provider.Status.PUBLISHED:
                services.mark_checked(provider, request.user)
            elif provider.status in (Provider.Status.REJECTED, Provider.Status.REMOVED):
                provider.consent_at = None
        super().save_model(request, provider, form, change)

    def save_related(self, request, form, formsets, change):
        numbers = ProviderPhone.objects.filter(provider=form.instance).order_by("pk").values_list("number", "is_primary")
        before = list(numbers.all())
        super().save_related(request, form, formsets, change)
        # Setting Published together with a correction is fine: the admin has just called them.
        was_published = form.initial.get("status") == Provider.Status.PUBLISHED
        if was_published and ("display_name" in form.changed_data or before != list(numbers.all())):
            if services.send_back_to_pending(form.instance):
                messages.warning(request, "The name or number changed, so this provider is pending. Call them, then publish again.")

    @admin.action(description="Suspend selected published providers", permissions=["change"])
    def suspend(self, request, queryset):
        count = queryset.filter(status=Provider.Status.PUBLISHED).update(
            status=Provider.Status.SUSPENDED, updated_at=timezone.now()
        )
        messages.success(request, f"Suspended: {count}. To show one again, set its status to Published.")
