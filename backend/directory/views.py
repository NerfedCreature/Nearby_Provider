from urllib.parse import urlencode

from django.db.models import Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.text import slugify
from django.views.decorators.cache import never_cache

from . import services
from .forms import AddProviderForm
from .models import Area, Category, EmergencyContact, Provider
from .utils import client_ip, show_phone

# Card colour and icon name, the words for "Where do you need ...?", the results title
# and the words for one provider
CARDS = {
    "plumber": ("plumber", "a plumber", "Plumbers", "Plumber"),
    "electrician": ("electrician", "an electrician", "Electricians", "Electrician"),
    "gas-cylinder": ("gas", "a gas cylinder", "Gas cylinder sellers", "Gas cylinder seller"),
    "ac-fridge": ("ac", "AC or fridge repair", "AC and fridge repair", "AC and fridge repair"),
    "water-filter": ("water", "water filter service", "Water filter services", "Water filter service"),
    "cleaner": ("cleaner", "a cleaner", "Cleaners", "Cleaner"),
}


def children(parent_id):
    """Active areas directly under one area. A missing or wrong id gives nothing."""
    if not (parent_id and parent_id.isascii() and parent_id.isdigit() and len(parent_id) < 10):
        return Area.objects.none()
    return Area.objects.filter(parent_id=parent_id, parent__is_active=True, is_active=True)


# Request name, label, placeholder and list heading (%s is the choice in the box before)
LEVELS = [
    ("division", "Division", "Type or choose a division", "Divisions"),
    ("district", "District", "Type or choose a district", "%s division"),
    ("thana", "Thana or upazila", "Type or choose a thana or upazila", "%s"),
]


def location_levels(chosen):
    """The three location boxes, each filled from the choice in the one before it."""
    options = Area.objects.filter(level=Area.Level.DIVISION, is_active=True)
    levels = []
    selected = None
    for name, label, placeholder, pattern in LEVELS:
        heading = pattern.replace("%s", selected.name_en) if selected else ""
        if not levels:
            heading = pattern
        options = list(options)
        selected = next((area for area in options if str(area.pk) == chosen.get(name)), None)
        levels.append({
            "name": name, "label": label, "placeholder": placeholder, "pattern": pattern,
            "heading": heading, "options": options, "selected": selected,
        })
        options = children(str(selected.pk)) if selected else []
    return levels


def areas(request):
    """JSON for the dropdowns."""
    found = children(request.GET.get("parent"))
    return JsonResponse({"areas": [{"id": area.pk, "name": area.name_en} for area in found]})


def service_cards():
    cards = []
    # pk order keeps the cards in the order of the design.
    for category in Category.objects.filter(is_active=True).order_by("pk"):
        slug = slugify(category.name_en)
        style, phrase, plural, single = CARDS.get(slug, ("", "this service", category.name_en, category.name_en))
        cards.append({
            "pk": category.pk, "slug": slug, "name": category.name_en,
            "style": style, "phrase": phrase, "plural": plural, "single": single,
        })
    return cards


def find_card(cards, service):
    card = next((c for c in cards if c["slug"] == service), None)
    if not card:
        raise Http404("No such service.")
    return card


def search(request, service=None):
    cards = service_cards()
    return render(request, "search.html", {
        "page": "search",
        "cards": cards,
        "chosen": find_card(cards, service) if service else None,
        "levels": location_levels(request.GET),
    })


def emergency(request):
    """Official numbers, open to everyone. They have their own table, apart from the providers' numbers."""
    contacts = EmergencyContact.objects.filter(is_active=True)
    return render(request, "emergency.html", {"page": "search", "contacts": contacts})


def results(request, service):
    """Names only. This page must never load phone numbers."""
    card = find_card(service_cards(), service)
    chosen = [level["selected"] for level in location_levels(request.GET) if level["selected"]]
    if not chosen:
        return redirect("service", service)
    area = chosen[-1]  # the smallest place the visitor picked

    # Providers serving this place or anything inside it
    inside = Q(areas=area) | Q(areas__parent=area) | Q(areas__parent__parent=area) | Q(areas__parent__parent__parent=area)
    providers = Provider.objects.published().filter(inside, categories=card["pk"]).distinct()

    return render(request, "results.html", {
        "page": "search",
        "chosen": card,
        "area": area,
        "providers": providers,
        "query": request.GET.urlencode(),
    })


def provider_details(request, provider):
    """Everything on the provider page except the number."""
    categories = list(provider.categories.filter(is_active=True).order_by("pk"))
    cards = [card for card in service_cards() if card["pk"] in [c.pk for c in categories]]
    # The service the visitor searched for, or else the first one
    card = next((c for c in cards if c["slug"] == request.GET.get("service")), cards[0] if cards else None)

    served = list(provider.areas.select_related("parent"))
    place = provider.base_area or (served[0] if served else None)
    if place and place.level == Area.Level.AREA:
        place = place.parent  # "Mirpur" reads better than "Mirpur 11"

    # Link back to the list the visitor came from
    chosen = [level for level in location_levels(request.GET) if level["selected"]]
    back_url, back_text = reverse("search"), "All services"
    if card:
        plural = card["plural"]
        if plural[1:2].islower():  # keep the capitals in "AC"
            plural = plural[0].lower() + plural[1:]
        back_url, back_text = reverse("service", args=[card["slug"]]), f"All {plural}"
        if chosen:
            query = urlencode({level["name"]: level["selected"].pk for level in chosen})
            back_url = reverse("results", args=[card["slug"]]) + "?" + query
            back_text += f" in {chosen[-1]['selected'].name_en}"

    return {
        "page": "search",
        "provider": provider,
        "categories": categories,
        "card": card,
        "place": place,
        "served": served,
        "back_url": back_url,
        "back_text": back_text,
        "query": request.GET.urlencode(),
    }


def provider_page(request, public_id):
    """Public. This page must never load phone numbers."""
    provider = get_object_or_404(Provider.objects.published(), public_id=public_id)
    return render(request, "provider.html", provider_details(request, provider))


@never_cache
def reveal(request, public_id):
    """The provider page with the number, for logged-in users who pressed "Show number"."""
    provider = get_object_or_404(Provider.objects.published(), public_id=public_id)
    page_url = reverse("provider", args=[public_id])
    if request.GET:
        page_url += "?" + request.GET.urlencode()
    if not request.user.is_authenticated:
        return redirect(reverse("login") + "?" + urlencode({"next": page_url}))
    if request.method != "POST":
        return redirect(page_url)

    details = provider_details(request, provider)
    try:
        number = services.reveal_number(request.user, provider, client_ip(request))
    except services.RevealError as error:
        return render(request, "provider.html", {**details, "error": str(error)}, status=429)
    return render(request, "provider.html", {**details, "number": number, "number_text": show_phone(number)})


def add_provider(request):
    if not request.user.is_authenticated:
        return redirect(reverse("login") + "?" + urlencode({"next": reverse("add")}))

    levels = location_levels(request.POST)
    form = AddProviderForm(request.POST or None, thana=levels[-1]["selected"])
    status = 200
    if form.is_valid():
        try:
            services.submit_provider(request.user, form.cleaned_data)
            return redirect("add_thanks")
        except services.SubmitError as error:
            form.add_error(None, str(error))
            status = 429
    return render(request, "add.html", {
        "page": "add",
        "form": form,
        "levels": levels,
        "cards": service_cards(),
        "relations": Provider.Relation.choices,
    }, status=status)


def add_thanks(request):
    """The same page for a new provider and for one we already had."""
    return render(request, "add_thanks.html", {"page": "add"})
