import pytest

from food_images import find_food_image, is_automatic


@pytest.mark.parametrize("dish,photo", [
    ("Masala Dosa", "masala dosa.jpg"),
    ("Ghee Masala Dosa", "masala dosa.jpg"),
    ("Family Beef Fry", "beef fry.jpg"),
    ("Tapioca & Fish Curry", "tapoica fish curry.jpg"),
    ("Special Fish Curry Meals", "fish curry meals.jpg"),
    ("Butter Pancakes", "pan cake.jpg"),
    ("Mini Egg Puffs", "egg puff.jpg"),
    ("Ghee Ghee Rice", "ghee fried rice.jpg"),
    ("Spicy Veg Cutlet", "spicy veg cutlet.jpg"),
])
def test_dish_gets_its_own_photo(dish, photo):
    assert find_food_image(dish) == f"/static/food_images/{photo}"


@pytest.mark.parametrize("dish", ["Butter Chicken", "Rice", "Coke Float", "Masala", ""])
def test_unknown_dish_gets_no_wrong_photo(dish):
    assert find_food_image(dish) is None


def test_photos_set_by_a_manager_are_kept():
    assert is_automatic("https://ui-avatars.com/api/?name=X") and is_automatic("")
    assert not is_automatic("https://example.com/my-dish.jpg")
