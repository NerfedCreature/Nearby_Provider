"""Rebuild areas.csv from bd-locations.json. Run: python backend/data/convert_areas.py

bd-locations.json is the English file of the npm package bangladesh-location-data 1.0.6.
It is not an official list: check an area before relying on it.
"""
import csv
import json
from pathlib import Path

FOLDER = Path(__file__).parent

# Wrong, cut off or misspelled names in the source
FIXES = {
    "Chattagram": "Chattogram",
    "Borhan Sddin": "Borhanuddin",
    "Mymansing city corporation": "Mymensingh City Corporation",
    "Rungpur City Corporation": "Rangpur City Corporation",
    "Sylet City Corporation": "Sylhet City Corporation",
    "bimanbondor": "Airport",
    "dakkhinkhan": "Dakshinkhan",
    "hatirjhil": "Hatirjheel",
    "khilgao": "Khilgaon",
    "kotoyali": "Kotwali",
    "lalbag": "Lalbagh",
    "mohammudpur": "Mohammadpur",
    "mothijhil": "Motijheel",
    "poltan": "Paltan",
    "sabujbag": "Sabujbagh",
    "shahali": "Shah Ali",
    "shampur": "Shyampur",
    "tejgao ca": "Tejgaon Industrial Area",
}

# In the design but not in the source
EXTRA_CITY_AREAS = ["Bashundhara", "Farmgate", "Old Dhaka"]

# Smaller areas inside a Dhaka city thana
NEIGHBOURHOODS = {
    "Mirpur": ["Mirpur 1", "Mirpur 2", "Mirpur 10", "Mirpur 11", "Kazipara", "Shewrapara"],
    "Pallabi": ["Mirpur 12"],
}


def clean(name):
    name = name.strip()
    name = FIXES.get(name, name)
    return " ".join(word[:1].upper() + word[1:] for word in name.split())


def rows():
    data = json.loads((FOLDER / "bd-locations.json").read_text(encoding="utf-8"))
    city = set(EXTRA_CITY_AREAS)

    for division in data["divisions_en"]:
        division_name = clean(division["title"])
        for district in data["districts_en"][str(division["value"])]:
            district_name = clean(district["title"])
            for upazila in data["upazilas_en"][str(district["value"])]:
                # The two Dhaka city corporations list the city's thanas one level down.
                if upazila["title"].startswith(("Dhaka South City", "Dhaka North City")):
                    city.update(clean(u["title"]) for u in data["unions_en"][str(upazila["value"])])
                else:
                    yield [division_name, district_name, clean(upazila["title"]), ""]

    city.discard("Keraniganj")  # an upazila of Dhaka district, not a city thana
    for thana in sorted(city):
        for area in ["", *NEIGHBOURHOODS.get(thana, [])]:
            yield ["Dhaka", "Dhaka City", thana, area]


with open(FOLDER / "areas.csv", "w", newline="", encoding="utf-8") as f:
    writer = csv.writer(f, lineterminator="\n")
    writer.writerow(["division", "district", "thana", "area"])
    writer.writerows(rows())
