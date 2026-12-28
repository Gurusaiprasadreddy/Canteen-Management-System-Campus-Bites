"""Finds the photo of a dish in static/food_images from the dish name.

Run `python food_images.py` to preview fixing the photos stored in the database,
and `python food_images.py --apply` to save them (a backup file is written first).
"""
import re
from pathlib import Path
from typing import Optional
from urllib.parse import quote_plus

ROOT_DIR = Path(__file__).parent
IMAGE_DIR = ROOT_DIR / "static" / "food_images"
IMAGE_URL = "/static/food_images/"

# Portion and style words: "Family Beef Fry" looks like "Beef Fry"
MODIFIERS = {"special", "mini", "family", "spicy", "roasted", "butter", "ghee", "masala"}

# Dish name -> photo with a different spelling or name
ALIASES = {
    "idli": "idly",
    "samosa": "aloo samosa",
    "chicken roll": "chicken role",
    "tapioca & fish curry": "tapoica fish curry",
    "ghee roast dosa": "ghee roast",
    "ghee dosa": "ghee roast",
    "ghee rice": "ghee fried rice",
    "full meals": "veg meals",
    "gobi paratha": "gobhi paratha",
    "bread omelette": "bread omlette",
    "double omelette": "double omlette",
}


def _key(name: str) -> str:
    """Ignore case, spaces, punctuation and plurals: "Pancakes" matches "pan cake"."""
    return "".join(word.rstrip("s") for word in re.findall(r"[a-z0-9]+", name.lower()))


def find_food_image(name: str) -> Optional[str]:
    """Photo path for a dish, or None. Never guesses from a partly matching name."""
    photos = {_key(p.stem): p.name for p in IMAGE_DIR.glob("*") if p.suffix.lower() in (".jpg", ".jpeg", ".png")}
    aliases = {_key(dish): _key(photo) for dish, photo in ALIASES.items()}
    words = name.split()
    while words:
        key = _key(" ".join(words))
        photo = photos.get(key) or photos.get(aliases.get(key))
        if photo:
            return IMAGE_URL + photo
        if words[0].lower() not in MODIFIERS:
            return None
        words = words[1:]
    return None


def placeholder_image(name: str) -> str:
    return f"https://ui-avatars.com/api/?name={quote_plus(name)}&background=FF5733&color=fff&size=500"


def is_automatic(url: Optional[str]) -> bool:
    """True for photos the app chose itself. Photos set by a manager are left alone."""
    return not url or "ui-avatars.com" in url or IMAGE_URL in url


def main():
    import json
    import os
    import sys
    from datetime import datetime

    import pymongo
    from dotenv import load_dotenv

    load_dotenv(ROOT_DIR / ".env")
    menu = pymongo.MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]].menu_items
    items = list(menu.find({}, {"_id": 0, "item_id": 1, "name": 1, "image_url": 1}))
    changes = []
    for item in items:
        if not is_automatic(item.get("image_url")):
            continue
        photo = find_food_image(item["name"])
        if not photo:
            print(f"NO PHOTO: {item['name']}")
        elif photo != item.get("image_url"):
            changes.append((item, photo))
            print(f"{item['name']}: {photo.removeprefix(IMAGE_URL)}")
    print(f"{len(changes)} of {len(items)} dishes to update")

    if "--apply" in sys.argv and changes:
        backup = ROOT_DIR / f"menu_images_backup_{datetime.now():%Y%m%d_%H%M%S}.json"
        backup.write_text(json.dumps([item for item, _ in changes], indent=1), encoding="utf-8")
        result = menu.bulk_write([
            pymongo.UpdateOne({"item_id": item["item_id"]}, {"$set": {"image_url": photo}}) for item, photo in changes
        ])
        print(f"Updated {result.modified_count}. Old values saved in {backup.name}")


if __name__ == "__main__":
    main()
