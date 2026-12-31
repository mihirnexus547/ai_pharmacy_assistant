"""
Medicine related LangChain tools.
"""

# pyrefly: ignore [missing-import]
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from database.database import SessionLocal
from database import crud


# ----------------------------
# Input Schemas
# ----------------------------

class SearchMedicineInput(BaseModel):
    medicine_name: str = Field(
        description="Name of the medicine."
    )


class CheckStockInput(BaseModel):
    medicine_name: str = Field(
        description="Name of the medicine."
    )


# ----------------------------
# Search Medicine
# ----------------------------

@tool(args_schema=SearchMedicineInput)
def search_medicine(medicine_name: str) -> str:
    """
    Search for a medicine in the database. Returns all matching entries including manufacturer, strength, price, and stock.
    """

    db = SessionLocal()
    import time
    from services.logger import logger
    sql_start = time.perf_counter()

    try:
        from sqlalchemy import func
        from database.models import Medicine

        # Prefer an exact product name over other brands with the same generic.
        # A spoken query often includes strength or manufacturer as well.
        import re
        term = " ".join(medicine_name.split()).casefold()
        if not term:
            return "Medicine not found."
        medicines = db.query(Medicine).filter(func.lower(Medicine.name) == term).all()
        if not medicines:
            compact = re.sub(r"(?<=\d)\s+(?=(?:mcg|mg|ml|g)\b)", "", term)
            strength = func.replace(func.lower(Medicine.strength), " ", "")
            query = db.query(Medicine)
            for word in compact.split()[:12]:
                query = query.filter(
                    Medicine.name.icontains(word, autoescape=True)
                    | Medicine.generic_name.icontains(word, autoescape=True)
                    | Medicine.manufacturer.icontains(word, autoescape=True)
                    | (strength == word)
                )
            medicines = query.all()
            name_matches = [m for m in medicines if m.name.casefold() in term]
            if name_matches:
                medicines = name_matches

        if not medicines:
            return "Medicine not found."

        result = []
        for m in medicines:
            result.append(
                f"Catalog ID: {m.id}, Brand Name: {m.name}, Generic Name: {m.generic_name}, Strength: {m.strength}, Manufacturer: {m.manufacturer}, Price: ₹{m.price}, Stock: {m.stock}"
            )
        
        return "\n".join(result)

    finally:
        db.close()
        logger.info(f"[Latency] SQL Execution (search_medicine) took: {(time.perf_counter() - sql_start) * 1000:.2f} ms")


# ----------------------------
# Check Stock
# ----------------------------

@tool(args_schema=CheckStockInput)
def check_stock(medicine_name: str) -> str:
    """
    Check medicine stock.
    """

    db = SessionLocal()
    import time
    from services.logger import logger
    sql_start = time.perf_counter()

    try:
        repo = crud.MedicineRepository(db)

        medicine = repo.get_by_name(medicine_name)

        if not medicine:
            return "Medicine not found."

        return (
            f"{medicine.name} has "
            f"{medicine.stock} units available."
        )

    finally:
        db.close()
        logger.info(f"[Latency] SQL Execution (check_stock) took: {(time.perf_counter() - sql_start) * 1000:.2f} ms")


# ----------------------------
# List Medicines
# ----------------------------

@tool
def list_available_medicines() -> dict:
    """
    List all medicines currently in stock.
    """
    
    db = SessionLocal()
    import time
    from services.logger import logger
    sql_start = time.perf_counter()

    try:
        repo = crud.MedicineRepository(db)

        medicines = [
            medicine.name
            for medicine in repo.get_all()
            if medicine.stock > 0
        ]

        return {
            "available_medicines": medicines
        }

    finally:
        db.close()
        logger.info(f"[Latency] SQL Execution (list_available_medicines) took: {(time.perf_counter() - sql_start) * 1000:.2f} ms")

MEDICINE_TOOLS = [
    search_medicine,
    check_stock,
    list_available_medicines,
]