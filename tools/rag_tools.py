"""
RAG tools for querying medicine knowledge base.
"""

import os
import re
from services.knowledge import by_name, ranked
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from database.database import SessionLocal
from database.models import Medicine
from utils.latency import measure_latency

# Absolute path to knowledge base directory
KB_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "knowledge_base"
)


def get_first_few_sentences(text: str, n: int = 2) -> str:
    """Helper to extract the first few sentences of a text block."""
    if not text:
        return ""
    # Split by period followed by whitespace
    sentences = re.split(r"\.\s+", text.strip())
    snippet = ". ".join(sentences[:n])
    if len(sentences) > n and not snippet.endswith("."):
        snippet += "."
    return snippet


class GetDrugKnowledgeInput(BaseModel):
    medicine_name: str = Field(
        description="The name of the medicine (brand name or generic name, e.g. Paracetamol, Dolo 650, Ibuprofen)."
    )


class SearchDrugByIndicationInput(BaseModel):
    symptom_or_use: str = Field(
        description="The symptom, medical condition, or indication to search for (e.g. fever, headache, high blood pressure, allergy)."
    )


@tool(args_schema=GetDrugKnowledgeInput)
def get_drug_knowledge(medicine_name: str) -> str:
    """
    Retrieve detailed medical knowledge (uses, dosage, side effects, precautions) for a specific drug name or generic name.
    """
    with measure_latency("RAG Retrieval (get_drug_knowledge)"):
        custom = by_name(medicine_name)
        if custom:
            return custom
        return _lookup_drug_knowledge(medicine_name)


def _lookup_drug_knowledge(medicine_name: str) -> str:
    if not os.path.exists(KB_DIR):
        return "Knowledge base directory not found."

    # Step 1: Normalize input name
    norm_input = re.sub(r"[^a-zA-Z0-9_]", "", medicine_name.lower().replace(" ", "_"))

    # Step 2: Try direct file match
    direct_file = os.path.join(KB_DIR, f"{norm_input}.txt")
    if os.path.exists(direct_file):
        try:
            with open(direct_file, "r", encoding="utf-8") as f:
                content = f.read().strip()
                return (
                    f"[Source: {os.path.basename(f.name)} | Bundled factsheet]\n{content}"
                    if content
                    else f"I found the factsheet for {medicine_name}, but it is currently empty."
                )
        except Exception as e:
            return f"Error reading factsheet: {e}"

    # Step 3: Try to match substrings in existing factsheet filenames
    try:
        files = os.listdir(KB_DIR)
    except Exception as e:
        return f"Error reading knowledge base directory: {e}"

    # Find files where norm_input is in the filename, or vice versa
    matches = []
    for f in files:
        if f.endswith(".txt") and f != "embeddings_cache.json":
            base = f[:-4]
            if norm_input in base or base in norm_input:
                matches.append(f)

    if len(matches) == 1:
        match_path = os.path.join(KB_DIR, matches[0])
        try:
            with open(match_path, "r", encoding="utf-8") as f:
                content = f.read().strip()
                return (
                    f"[Source: {os.path.basename(f.name)} | Bundled factsheet]\n{content}"
                    if content
                    else f"I found the factsheet for {medicine_name}, but it is currently empty."
                )
        except Exception as e:
            return f"Error reading matched factsheet: {e}"

    # Step 4: Lookup in Database to map to generic name
    db = SessionLocal()
    try:
        med = (
            db.query(Medicine).filter(Medicine.name.ilike(f"%{medicine_name}%")).first()
        )
        if not med:
            med = (
                db.query(Medicine)
                .filter(Medicine.generic_name.ilike(f"%{medicine_name}%"))
                .first()
            )

        if med:
            db_name_norm = re.sub(
                r"[^a-zA-Z0-9_]", "", med.name.lower().replace(" ", "_")
            )
            db_file = os.path.join(KB_DIR, f"{db_name_norm}.txt")
            if os.path.exists(db_file):
                with open(db_file, "r", encoding="utf-8") as f:
                    content = f.read().strip()
                    return (
                        f"[Source: {os.path.basename(f.name)} | Bundled factsheet]\n{content}"
                        if content
                        else f"I found the factsheet for {med.name}, but it is currently empty."
                    )

            db_generic_norm = re.sub(
                r"[^a-zA-Z0-9_]", "", med.generic_name.lower().replace(" ", "_")
            )
            db_gen_file = os.path.join(KB_DIR, f"{db_generic_norm}.txt")
            if os.path.exists(db_gen_file):
                with open(db_gen_file, "r", encoding="utf-8") as f:
                    content = f.read().strip()
                    return (
                        f"[Source: {os.path.basename(f.name)} | Bundled factsheet]\n{content}"
                        if content
                        else f"I found the factsheet for {med.generic_name}, but it is currently empty."
                    )
    except Exception as e:
        pass
    finally:
        db.close()

    if len(matches) > 1:
        suggestion_list = ", ".join([f[:-4].replace("_", " ").title() for f in matches])
        return f"Did you mean one of these: {suggestion_list}?"

    return f"Medicine factsheet for {medicine_name} not found in the knowledge base."


@tool(args_schema=SearchDrugByIndicationInput)
def search_drug_by_indication(symptom_or_use: str) -> str:
    """
    Search for medicines in the knowledge base that treat a specific symptom, condition, or indication.
    """
    with measure_latency("RAG indication search"):
        matches = ranked(symptom_or_use)
        if not matches:
            return "No matching indication found. Consult a pharmacist."
        return "\n".join(
            f"[Source: {c['medicine']} | {c['source']} | Indications] {c['content'][:800]}"
            for c in matches
        )


RAG_TOOLS = [get_drug_knowledge, search_drug_by_indication]
