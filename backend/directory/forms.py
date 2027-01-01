from django import forms

from .models import Area, Category, Provider
from .utils import has_hidden_phone, normalize_phone

MAX_AREAS = 5  # places served besides the base
WHOLE = "whole"  # sent instead of area ids when the provider covers the whole thana


class AddProviderForm(forms.Form):
    name = forms.CharField(max_length=100, error_messages={"required": "Enter the name."})
    phone = forms.CharField(max_length=30, error_messages={"required": "Enter the phone number."})
    categories = forms.ModelMultipleChoiceField(
        Category.objects.filter(is_active=True), error_messages={"required": "Choose at least one service."}
    )
    thana = forms.CharField(required=False)
    base_area = forms.ChoiceField(required=False)
    service_areas = forms.MultipleChoiceField(required=False)
    suggested_area = forms.CharField(max_length=50, required=False)
    shop_address = forms.CharField(max_length=200, required=False)
    relation = forms.ChoiceField(
        choices=Provider.Relation.choices, error_messages={"required": "Choose how you know them."}
    )

    def __init__(self, *args, thana=None, **kwargs):
        """thana is the Area chosen in the location boxes, or None."""
        super().__init__(*args, **kwargs)
        self.chosen_thana = thana
        self.area_options = list(Area.objects.filter(parent=thana, is_active=True)) if thana else []
        # The other thanas of the same district, for providers who travel further
        self.other_thanas = (
            list(Area.objects.filter(parent=thana.parent, is_active=True).exclude(pk=thana.pk)) if thana else []
        )
        inside = [(str(area.pk), area.name_en) for area in self.area_options]
        self.fields["base_area"].choices = inside
        self.fields["service_areas"].choices = (
            [(WHOLE, WHOLE)] + inside + [(str(area.pk), area.name_en) for area in self.other_thanas]
        )

    def no_phone(self, field):
        text = self.cleaned_data[field]
        if has_hidden_phone(text):
            raise forms.ValidationError("Do not write a phone number here.")
        return text

    def clean_name(self):
        return self.no_phone("name")

    def clean_shop_address(self):
        return self.no_phone("shop_address")

    def clean_suggested_area(self):
        return self.no_phone("suggested_area")

    def clean_phone(self):
        number = normalize_phone(self.cleaned_data["phone"])
        if not number:
            raise forms.ValidationError("Enter a mobile number like 01XXXXXXXXX.")
        return number

    def clean_thana(self):
        if not self.chosen_thana:
            raise forms.ValidationError("Choose a division, a district and a thana or upazila from the lists.")
        return self.chosen_thana

    def clean(self):
        """Works out data["base_area"] and data["areas"] (every place served, the base included)."""
        data = super().clean()
        if "thana" in self.errors:
            # The area questions are hidden until a thana is chosen, so do not complain about them
            self.errors.pop("base_area", None)
            self.errors.pop("service_areas", None)
        if not {"thana", "base_area", "service_areas"} <= data.keys():
            return data
        thana, picked = self.chosen_thana, data["service_areas"]

        base = next((area for area in self.area_options if str(area.pk) == data["base_area"]), None)
        typed = data.get("suggested_area") or "suggested_area" in self.errors
        if self.area_options and not base and not typed:
            self.add_error("base_area", "Choose where they are based, or type the area.")
            return data
        data["base_area"] = base or thana

        far = [area for area in self.other_thanas if str(area.pk) in picked]
        if WHOLE in picked or not self.area_options:
            near = [thana]
            extra = far + ([thana] if WHOLE in picked else [])
        else:
            near = [area for area in self.area_options if area == base or str(area.pk) in picked]
            extra = far + [area for area in near if area != base]
        if len(extra) > MAX_AREAS:
            self.add_error("service_areas", f"Choose up to {MAX_AREAS} places.")
        data["areas"] = near + far
        return data
