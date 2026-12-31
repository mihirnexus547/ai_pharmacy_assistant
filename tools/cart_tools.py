from fastapi import HTTPException
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from pydantic import BaseModel, Field
from database.database import SessionLocal
from services.shopping import last_receipt, save_cart, snapshot


class Selection(BaseModel):
    medicine_id: int = Field(gt=0)
    quantity: int = Field(
        ge=0, le=9999, description="Desired total units. Zero removes the item."
    )


@tool
def view_cart(config: RunnableConfig) -> dict:
    """Read this profile's current basket and latest web reservation. No changes."""
    owner = config["configurable"]["thread_id"]
    with SessionLocal() as db:
        return {"cart": snapshot(db, owner), "receipt": last_receipt(db, owner)}


@tool
def shopping_cart(config: RunnableConfig, items: list[Selection]) -> dict:
    """Set exact cart totals. Supply items with medicine_id from search_medicine and quantity.
    Never submits an order. Use view_cart for status questions.
    """
    owner = config["configurable"]["thread_id"]
    if not owner.startswith(("web-", "call-")):
        return {"message": "Open the website's Cart to order multiple items together."}
    with SessionLocal() as db:
        try:
            if not items:
                return {"error": "No changes made. Supply a catalog ID and quantity."}
            return save_cart(
                db, owner, {item.medicine_id: item.quantity for item in items}
            )
        except HTTPException as exc:
            return {"error": exc.detail}
