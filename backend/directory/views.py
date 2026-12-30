from django.db.models import Q
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.utils.text import slugify

from .models import Area, Category, Provider

# Card colour and icon name, the words for "Where do you need ...?" and the results title
CARDS = {
    "plumber": ("plumber", "a plumber", "Plumbers"),
    "electrician": ("electrician", "an electrician", "Electricians"),
    "gas-cylinder": ("gas", "a gas cylinder", "Gas cylinder sellers"),
    "ac-fridge": ("ac", "AC or fridge repair", "AC and fridge repair"),
    "water-filter": ("water", "water filter service", "Water filter services"),
    "cleaner": ("cleaner", "a cleaner", "Cleaners"),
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
        style, phrase, plural = CARDS.get(slug, ("", "this service", category.name_en))
        cards.append({
            "pk": category.pk, "slug": slug, "name": category.name_en,
            "style": style, "phrase": phrase, "plural": plural,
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
