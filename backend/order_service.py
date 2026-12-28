"""Order pricing, stock reservation and status rules."""
from fastapi import HTTPException

from settings import utc_now

# Which status an order may move to next. COMPLETED and CANCELLED are final.
STATUS_TRANSITIONS = {
    "REQUESTED": {"PREPARING", "CANCELLED"},
    "PREPARING": {"READY", "CANCELLED"},
    "READY": {"COMPLETED", "CANCELLED"},
}


async def price_order(db, canteen_id: str, requested_items) -> list:
    """Build order lines from the menu. Names and prices never come from the client."""
    quantities = {}
    for item in requested_items:
        quantities[item.item_id] = quantities.get(item.item_id, 0) + item.quantity
    if not quantities:
        raise HTTPException(status_code=400, detail="Your cart is empty")

    menu = await db.menu_items.find(
        {"item_id": {"$in": list(quantities)}}, {"_id": 0}
    ).to_list(len(quantities))
    by_id = {m["item_id"]: m for m in menu}

    lines = []
    for item_id, quantity in quantities.items():
        item = by_id.get(item_id)
        if not item:
            raise HTTPException(status_code=409, detail="An item in your cart is no longer on the menu")
        if item["canteen_id"] != canteen_id:
            raise HTTPException(status_code=400, detail="All items in an order must be from the same canteen")
        if not item.get("available", True) or item.get("stock_qty", 0) < quantity:
            raise HTTPException(status_code=409, detail=f"{item['name']} is out of stock")
        lines.append({
            "item_id": item_id,
            "item_name": item["name"],
            "quantity": quantity,
            "price_at_order": item["price"],
            "category": item.get("category"),
            "nutrition": item.get("nutrition"),
        })
    return lines


async def _return_stock(db, lines) -> None:
    for line in lines:
        await db.menu_items.update_one(
            {"item_id": line["item_id"]}, {"$inc": {"stock_qty": line["quantity"]}}
        )


async def reserve_stock(db, lines) -> None:
    """Take stock for every line, or for none of them."""
    reserved = []
    for line in lines:
        result = await db.menu_items.update_one(
            {
                "item_id": line["item_id"],
                "available": {"$ne": False},
                "stock_qty": {"$gte": line["quantity"]},
            },
            {"$inc": {"stock_qty": -line["quantity"]}},
        )
        if result.modified_count == 0:
            await _return_stock(db, reserved)
            raise HTTPException(status_code=409, detail=f"{line['item_name']} is out of stock")
        reserved.append(line)


async def release_stock(db, order_id: str) -> None:
    """Return an order's stock. Orders that never reserved any are left alone."""
    order = await db.orders.find_one_and_update(
        {"order_id": order_id, "stock_reserved": True}, {"$set": {"stock_reserved": False}}
    )
    if order:
        await _return_stock(db, order["items"])


async def expire_unpaid_orders(db) -> list:
    """Cancel orders whose payment window has passed and free their stock."""
    now = utc_now().isoformat()
    expired = []
    query = {"status": "PENDING_PAYMENT", "expires_at": {"$lt": now}}
    for order in await db.orders.find(query, {"_id": 0}).to_list(500):
        result = await db.orders.update_one(
            {"order_id": order["order_id"], "status": "PENDING_PAYMENT"},
            {"$set": {"status": "CANCELLED", "cancel_reason": "payment_timeout", "updated_at": now}},
        )
        if result.modified_count:
            await release_stock(db, order["order_id"])
            expired.append(order)
    return expired


def with_item_details(order: dict) -> dict:
    """Older demo orders used other field names for items; fill in the current ones."""
    for item in order.get("items", []):
        item.setdefault("item_name", item.get("name", "Item"))
        item.setdefault("price_at_order", item.get("price", 0))
    return order
