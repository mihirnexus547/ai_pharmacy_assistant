"""Section-aware medicine retrieval, with a database overlay on the bundled index."""

import json
import math
import re
import time
from collections import Counter
from functools import lru_cache
from pathlib import Path

import numpy as np
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from google import genai
from sqlalchemy.exc import IntegrityError

from app.access import require_admin
from app.config import settings
from database.database import SessionLocal
from database.models import FactSheet

KB = Path(__file__).resolve().parents[1] / "knowledge_base"
router = APIRouter(prefix="/api/admin/knowledge", dependencies=[Depends(require_admin)])
HEADINGS = {
    "overview": "OVERVIEW",
    "indications": "INDICATIONS & USES",
    "uses": "INDICATIONS & USES",
    "indications uses": "INDICATIONS & USES",
    "indications and uses": "INDICATIONS & USES",
    "side effects": "SIDE EFFECTS",
    "dosage": "DOSAGE & ADMINISTRATION",
    "dosage administration": "DOSAGE & ADMINISTRATION",
    "dosage and administration": "DOSAGE & ADMINISTRATION",
    "warnings": "WARNINGS & PRECAUTIONS",
    "precautions": "WARNINGS & PRECAUTIONS",
    "warnings precautions": "WARNINGS & PRECAUTIONS",
    "warnings and precautions": "WARNINGS & PRECAUTIONS",
}


def norm(value):
    return " ".join(re.findall(r"[^\W_]+", value.casefold()))


def parse(text):
    current = "OVERVIEW"
    groups = {}
    for line in text.splitlines():
        line = line.strip().strip("#* ").strip()
        if not line:
            continue
        heading, colon, body = line.partition(":")
        label = norm(re.sub(r"^\d+[.)]\s*", "", heading))
        if label in HEADINGS:
            current = HEADINGS[label]
            line = body.strip()
        if line:
            groups.setdefault(current, []).append(line)
    return [
        {"section": section, "content": "\n".join(lines)}
        for section, lines in groups.items()
    ]


@lru_cache(maxsize=1)
def builtins():
    try:
        chunks = json.loads((KB / "embeddings_cache.json").read_text(encoding="utf8"))
    except (OSError, ValueError):
        chunks = [
            dict(c, medicine=f.stem.replace("_", " ").title())
            for f in KB.glob("*.txt")
            for c in parse(f.read_text(encoding="utf8"))
        ]
    return [dict(c, source="Bundled factsheet") for c in chunks]


def embed(texts):
    if not settings.GEMINI_API_KEY:
        return []
    try:
        with genai.Client(
            api_key=settings.GEMINI_API_KEY, http_options={"timeout": 8000}
        ) as client:
            result = client.models.embed_content(
                model="gemini-embedding-2", contents=texts
            )
            vectors = [e.values for e in result.embeddings]
            if len(vectors) == len(texts) and all(
                len(v) == 3072 and np.isfinite(v).all() for v in vectors
            ):
                return vectors
    except Exception:
        pass
    return []


def documents():
    with SessionLocal() as db:
        custom = {doc.key: doc for doc in db.query(FactSheet)}
        return [c for c in builtins() if norm(c["medicine"]) not in custom] + [
            dict(c, medicine=doc.name, source=doc.source)
            for doc in custom.values()
            for c in doc.sections
        ]


def by_name(name):
    key = norm(name)
    if not key:
        return None
    with SessionLocal() as db:
        doc = db.get(FactSheet, key)
        if not doc:
            matches = [
                d for d in db.query(FactSheet) if " " + d.key + " " in " " + key + " "
            ]
            if len(matches) == 1 and key not in {
                norm(c["medicine"]) for c in builtins()
            }:
                doc = matches[0]
        if doc:
            return f"[Source: {doc.name} | {doc.source}]\n" + "\n".join(
                c["section"] + "\n" + c["content"] for c in doc.sections
            )


def ranked(query):
    # Keep adverse effects and warnings out of indication search, even during fallback.
    rows = [c for c in documents() if c["section"] == "INDICATIONS & USES"]
    if not rows:
        return []
    words = set(norm(query).split()) - set(
        "a for and or of in the is what which are can be use used medicine medicines treating".split()
    )
    if not words:
        return []
    counts = [Counter(norm(c["content"]).split()) for c in rows]
    avg = sum(map(lambda c: sum(c.values()), counts)) / len(rows) or 1
    lexical = Counter()
    for term in words:
        df = sum(term in c for c in counts)
        idf = math.log(1 + (len(rows) - df + 0.5) / (df + 0.5))
        for i, c in enumerate(counts):
            if c[term]:
                lexical[i] += (
                    idf
                    * c[term]
                    * 2.2
                    / (c[term] + 1.2 * (0.25 + 0.75 * sum(c.values()) / avg))
                )
    semantic = Counter()
    vectors = embed([query])
    if vectors:
        q = np.asarray(vectors[0])
        for i, c in enumerate(rows):
            v = np.asarray(c.get("embedding", []))
            if v.shape == q.shape:
                sim = float(
                    np.dot(q, v) / max(1e-10, np.linalg.norm(q) * np.linalg.norm(v))
                )
                if sim >= 0.35:
                    semantic[i] = sim
    fused = Counter()
    for scores in (lexical, semantic):
        for rank, (i, _) in enumerate(scores.most_common(), 1):
            fused[i] += 1 / (60 + rank)
    # Reward full query coverage when re-ranking fused candidates.
    for i in fused:
        fused[i] += 0.012 * len(words.intersection(counts[i])) / len(words)
    return [rows[i] for i, _ in fused.most_common(5)]


def metadata(doc):
    return dict(
        name=doc.name,
        key=doc.key,
        source=doc.source,
        updated=doc.updated,
        sections=[s["section"] for s in doc.sections],
        semantic=all("embedding" in s for s in doc.sections),
    )


@router.get("")
def list_documents():
    with SessionLocal() as db:
        return [
            metadata(d) for d in db.query(FactSheet).order_by(FactSheet.updated.desc())
        ]


@router.post("")
def publish(
    name: str = Form(min_length=1, max_length=120),
    source: str = Form(min_length=1, max_length=180),
    reviewed: bool = Form(),
    document: UploadFile = File(),
    replace: bool = Form(False),
):
    key = norm(name)
    if (
        not reviewed
        or not key
        or not source.strip()
        or any(c in name + source for c in "\n\r[]<>|")
    ):
        raise HTTPException(
            422, "Provide a medicine name, source and review confirmation."
        )
    if Path(document.filename or "").suffix.lower() not in {".txt", ".md"}:
        raise HTTPException(415, "Upload a UTF-8 .txt or .md factsheet.")
    raw = document.file.read(32769)
    if len(raw) > 32768:
        raise HTTPException(413, "Maximum factsheet size is 32 KiB.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeError:
        raise HTTPException(422, "Upload plain UTF-8 text.") from None
    sections = parse(text)
    if (
        not sections
        or any(ord(c) < 32 and c not in "\t\n\r" for c in text)
        or len(text) > 12000
        or any(len(c["content"]) > 4000 for c in sections)
    ):
        raise HTTPException(
            422, "Use plain text with up to 12,000 characters and 4,000 per section."
        )
    if not replace and any(norm(c["medicine"]) == key for c in builtins()):
        raise HTTPException(
            409, "A bundled factsheet already exists. Select replace to override it."
        )
    vectors = embed([c["content"] for c in sections])
    for chunk, vector in zip(sections, vectors):
        chunk["embedding"] = vector
    with SessionLocal() as db:
        previous = db.get(FactSheet, key)
        if previous and not replace:
            raise HTTPException(
                409, "A factsheet already exists. Select replace to update."
            )
        doc = previous or FactSheet(key=key)
        doc.name, doc.source, doc.updated, doc.sections = (
            name.strip(),
            source.strip(),
            int(time.time()),
            sections,
        )
        db.add(doc)
        try:
            db.commit()
        except IntegrityError:
            raise HTTPException(
                409, "A concurrent update occurred. Refresh the library."
            ) from None
        return metadata(doc)


@router.delete("/{key}")
def remove(key: str):
    with SessionLocal() as db:
        db.query(FactSheet).filter_by(key=key).delete()
        db.commit()
        return {"ok": True}
