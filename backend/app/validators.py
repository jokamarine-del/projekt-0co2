import io
import csv
from pathlib import Path
from fastapi import HTTPException
from .config import REQUIRED_COLUMNS_ENV, MAX_FILE_SIZE_MB, ALLOWED_MIME_TYPES_ENV

ALLOWED_EXTENSIONS = [".csv"]

def validate_extension(filename: str):
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Niedozwolone rozszerzenie pliku. Dozwolone: {', '.join(ALLOWED_EXTENSIONS)}"
        )

def get_required_columns():
    if REQUIRED_COLUMNS_ENV:
        return [c.strip() for c in REQUIRED_COLUMNS_ENV.split(",") if c.strip()]
    return ["col1", "col2"]

def get_allowed_mime_types():
    if ALLOWED_MIME_TYPES_ENV:
        return [m.strip().lower() for m in ALLOWED_MIME_TYPES_ENV.split(",") if m.strip()]
    return []

def validate_size(content: bytes):
    max_bytes = MAX_FILE_SIZE_MB * 1024 * 1024
    if len(content) > max_bytes:
        raise HTTPException(status_code=400, detail=f"Plik jest za duży (>{MAX_FILE_SIZE_MB} MB)")

def validate_mime(mime: str | None):
    allowed = get_allowed_mime_types()
    if not allowed:
        return
    if mime is None:
        return
    if mime.lower() in allowed:
        return
    if mime.lower() == "application/octet-stream":
        return
    raise HTTPException(
        status_code=400,
        detail=f"Niedozwolony typ MIME. Dozwolone: {', '.join(allowed)}"
    )

def normalize_headers(headers):
    out = []
    for h in headers:
        if h is None:
            continue
        h = h.replace("\ufeff", "").strip()
        out.append(h)
    return out

def validate_csv(content: bytes, mime: str | None):
    if not content:
        raise HTTPException(status_code=400, detail="Plik jest pusty")

    validate_size(content)
    validate_mime(mime)

    text = content.decode("utf-8-sig", errors="ignore")
    reader = csv.reader(io.StringIO(text))
    try:
        headers = next(reader)
    except StopIteration:
        raise HTTPException(status_code=400, detail="Brak danych w pliku")

    headers = normalize_headers(headers)
    required = get_required_columns()
    missing = [c for c in required if c not in headers]
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"Brak wymaganych kolumn: {', '.join(missing)}"
        )