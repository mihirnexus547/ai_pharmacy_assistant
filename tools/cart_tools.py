from fastapi import HTTPException
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from pydantic import BaseModel, Field
from database.database import SessionLocal
from services.shopping import save_cart, snapshot


class Selection(BaseModel):
    medicine_id: int = Field(gt=0)
    quantity: int = Field(
        ge=0, le=9999, description="Desired total units. Zero removes the item."
    )


@tool
def shopping_cart(config: RunnableConfig, items: list[Selection] | None = None) -> dict:
    """Read the cart or set exact quantities for selected catalog IDs. Never submits an order."""
    owner = config["configurable"]["thread_id"]
    if not owner.startswith(("web-", "call-")):
        return {"message": "Open the website's Cart to order multiple items together."}
    with SessionLocal() as db:
        try:
            if items:
                return save_cart(
                    db, owner, {item.medicine_id: item.quantity for item in items}
                )
            return snapshot(db, owner)
        except HTTPException as exc:
            return {"error": exc.detail}
