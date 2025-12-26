import uuid
import time
import logging
import hashlib
import os
import ipaddress
from datetime import datetime
from threading import Lock

from fastapi import (
    FastAPI,
    UploadFile,
    File,
    HTTPException,
    Query,
    Depends,
    Header,
    Form,
    Request,
    Response,
)
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import asc, desc, func
from sqlalchemy.orm import Session

from .config import (
    MINIO_BUCKET,
    API_TOKEN,
    PRESIGN_RATE_LIMIT,
    PRESIGN_RATE_WINDOW_SEC,
    PRESIGN_DEFAULT_EXPIRES,
    PRESIGN_MAX_EXPIRES,
    PRESIGN_IP_WHITELIST,
)
from .db import SessionLocal
from .init_db import init_db
from .models import Upload
from .storage import upload_bytes, download_bytes, delete_object, get_presigned_url
from .validators import validate_csv, validate_extension

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("audit")

app = FastAPI(title="ESG Backend", version="0.19.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup():
    init_db()


def verify_token(x_api_token: str = Header(None)):
    if not API_TOKEN:
        raise HTTPException(status_code=401, detail="Brak skonfigurowanego tokenu serwera (API_TOKEN)")
    if not x_api_token or x_api_token != API_TOKEN:
        raise HTTPException(status_code=401, detail="Nieprawidłowy token")
    return x_api_token


def parse_dt(value: str, field: str):
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Nieprawidłowa data w {field}, użyj ISO8601")


# prosta pamięciowa kontrola limitu presign per token
_presign_rl_lock = Lock()
_presign_rl_state: dict[str, list[float]] = {}


def check_presign_rate_limit(token: str):
    now = time.time()
    window_start = now - PRESIGN_RATE_WINDOW_SEC
    with _presign_rl_lock:
        timestamps = _presign_rl_state.get(token, [])
        timestamps = [t for t in timestamps if t >= window_start]
        if len(timestamps) >= PRESIGN_RATE_LIMIT:
            retry_after = max(1, int(timestamps[0] + PRESIGN_RATE_WINDOW_SEC - now))
            raise HTTPException(
                status_code=429,
                detail="Przekroczono limit presign dla tego tokenu",
                headers={"Retry-After": str(retry_after)},
            )
        timestamps.append(now)
        _presign_rl_state[token] = timestamps


def log_audit(action: str, filename: str | None, upload_id: int | None, token: str | None, request: Request):
    client_ip = request.client.host if request and request.client else "unknown"
    logger.info(
        "AUDIT action=%s filename=%s upload_id=%s token=%s ip=%s",
        action,
        filename,
        upload_id,
        token,
        client_ip,
    )


def make_etag(total: int, latest: datetime | None) -> str:
    raw = f"{total}-{latest.isoformat() if latest else 'none'}"
    digest = hashlib.md5(raw.encode()).hexdigest()
    return f'W/"{digest}"'


def ip_allowed(client_ip: str) -> bool:
    if not PRESIGN_IP_WHITELIST:
        return True
    nets = [ipaddress.ip_network(n.strip()) for n in PRESIGN_IP_WHITELIST.split(",") if n.strip()]
    ip = ipaddress.ip_address(client_ip)
    return any(ip in net for net in nets)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/upload")
async def upload_file(
    request: Request,
    file: UploadFile = File(...),
    overwrite: bool = Form(False),
    auto_rename: bool = Form(False),
    token: str = Depends(verify_token),
):
    validate_extension(file.filename)

    content = await file.read()
    validate_csv(content, file.content_type)

    db: Session = SessionLocal()
    try:
        original_name = file.filename
        candidate_name = original_name
        existing = db.query(Upload).filter(Upload.filename == candidate_name).first()

        if existing:
            if overwrite:
                prefix = f"s3://{MINIO_BUCKET}/"
                if not existing.stored_path.startswith(prefix):
                    raise HTTPException(status_code=500, detail="Niepoprawna ścieżka pliku")
                old_key = existing.stored_path[len(prefix) :]
                delete_object(old_key)
                db.delete(existing)
                db.commit()
            elif auto_rename:
                stem, ext = os.path.splitext(original_name)
                counter = 1
                while db.query(Upload.id).filter(Upload.filename == candidate_name).first():
                    candidate_name = f"{stem}-{counter}{ext}"
                    counter += 1
                    if counter > 1000:
                        raise HTTPException(status_code=500, detail="Nie udało się znaleźć unikalnej nazwy pliku")
            else:
                raise HTTPException(status_code=409, detail="Plik o tej nazwie już istnieje")

        key = f"{uuid.uuid4()}-{candidate_name}"
        upload_bytes(content, key=key, content_type=file.content_type)

        record = Upload(
            filename=candidate_name,
            stored_path=f"s3://{MINIO_BUCKET}/{key}",
            content_type=file.content_type,
            size_bytes=len(content),
        )
        db.add(record)
        db.commit()
        db.refresh(record)

        log_audit("upload", record.filename, record.id, token, request)
        return {"id": record.id, "filename": record.filename, "stored_path": record.stored_path}
    finally:
        db.close()


@app.get("/uploads")
def list_uploads(
    request: Request,
    response: Response,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    sort_by: str = Query("created_at", regex="^(filename|created_at|size_bytes)$"),
    order: str = Query("desc", regex="^(asc|desc)$"),
    q: str | None = Query(None, min_length=1),
    min_size: int | None = Query(None, ge=0),
    max_size: int | None = Query(None, ge=0),
    created_from: str | None = Query(None),
    created_to: str | None = Query(None),
):
    db: Session = SessionLocal()
    try:
        sort_column = {
            "filename": Upload.filename,
            "created_at": Upload.created_at,
            "size_bytes": Upload.size_bytes,
        }[sort_by]
        sort_expr = asc(sort_column) if order == "asc" else desc(sort_column)

        filters = []
        if q:
            filters.append(Upload.filename.ilike(f"%{q}%"))
        if min_size is not None:
            filters.append(Upload.size_bytes >= min_size)
        if max_size is not None:
            filters.append(Upload.size_bytes <= max_size)
        if created_from:
            filters.append(Upload.created_at >= parse_dt(created_from, "created_from"))
        if created_to:
            filters.append(Upload.created_at <= parse_dt(created_to, "created_to"))

        base_q = db.query(Upload).filter(*filters)
        total = base_q.count()
        latest_created = base_q.with_entities(func.max(Upload.created_at)).scalar()
        etag = make_etag(total, latest_created)

        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304)

        rows = (
            base_q.order_by(sort_expr)
            .offset((page - 1) * page_size)
            .limit(page_size)
            .all()
        )
        items = [
            {
                "id": r.id,
                "filename": r.filename,
                "stored_path": r.stored_path,
                "content_type": r.content_type,
                "size_bytes": r.size_bytes,
                "created_at": r.created_at,
            }
            for r in rows
        ]
        response.headers["ETag"] = etag
        return {"total": total, "page": page, "page_size": page_size, "items": items}
    finally:
        db.close()


@app.get("/download/{upload_id}")
def download(upload_id: int):
    db: Session = SessionLocal()
    try:
        record = db.query(Upload).filter(Upload.id == upload_id).first()
        if not record:
            raise HTTPException(status_code=404, detail="Nie znaleziono pliku")
    finally:
        db.close()

    prefix = f"s3://{MINIO_BUCKET}/"
    if not record.stored_path.startswith(prefix):
        raise HTTPException(status_code=500, detail="Niepoprawna ścieżka pliku")

    key = record.stored_path[len(prefix) :]
    content, content_type = download_bytes(key)
    return Response(
        content=content,
        media_type=content_type or "application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{record.filename}"'},
    )


@app.get("/presign/{upload_id}")
def presign(
    request: Request,
    upload_id: int,
    expires_in: int = Query(None),
    token: str = Depends(verify_token),
):
    client_ip = request.client.host if request and request.client else "unknown"
    if not ip_allowed(client_ip):
        raise HTTPException(status_code=403, detail="IP niedozwolone dla presign")

    if expires_in is None:
        expires_in = PRESIGN_DEFAULT_EXPIRES
    expires_in = max(60, min(expires_in, PRESIGN_MAX_EXPIRES))

    check_presign_rate_limit(token)
    db: Session = SessionLocal()
    try:
        record = db.query(Upload).filter(Upload.id == upload_id).first()
        if not record:
            raise HTTPException(status_code=404, detail="Nie znaleziono pliku")
    finally:
        db.close()

    prefix = f"s3://{MINIO_BUCKET}/"
    if not record.stored_path.startswith(prefix):
        raise HTTPException(status_code=500, detail="Niepoprawna ścieżka pliku")

    key = record.stored_path[len(prefix) :]
    url = get_presigned_url(key, expires_in=expires_in)
    log_audit("presign", record.filename, record.id, token, request)
    return {"id": record.id, "filename": record.filename, "url": url, "expires_in": expires_in}


@app.delete("/uploads/{upload_id}", status_code=204)
def delete_upload(upload_id: int, request: Request, token: str = Depends(verify_token)):
    db: Session = SessionLocal()
    try:
        record = db.query(Upload).filter(Upload.id == upload_id).first()
        if not record:
            raise HTTPException(status_code=404, detail="Nie znaleziono pliku")
        prefix = f"s3://{MINIO_BUCKET}/"
        if not record.stored_path.startswith(prefix):
            raise HTTPException(status_code=500, detail="Niepoprawna ścieżka pliku")
        key = record.stored_path[len(prefix) :]

        delete_object(key)
        db.delete(record)
        db.commit()
        log_audit("delete", record.filename, record.id, token, request)
    finally:
        db.close()
    return Response(status_code=204)