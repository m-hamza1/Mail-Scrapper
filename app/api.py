"""
api.py — FastAPI admin API for viewing stored email records
"""
from typing import Optional
from datetime import datetime

from fastapi import FastAPI, Depends, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.orm import Session
from sqlalchemy import func
import os
from pathlib import Path

from app.database import EmailRecord, get_db, init_db
from app.logger import get_logger
from app.processor import export_to_csv

logger = get_logger(__name__)

app = FastAPI(
    title="Email Automation Admin API",
    description="Admin interface for the Email Automation & Data Extraction System",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

# Allow all origins in development (restrict in production)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup():
    init_db()
    logger.info("FastAPI application started.")

# Root route to serve the dashboard
@app.get("/")
async def read_index():
    index_file = Path("static/index.html")
    if not index_file.exists():
        return JSONResponse(
            status_code=404, 
            content={"message": "Frontend not found. Please create static/index.html"}
        )
    return FileResponse(index_file)

# Mount static files (optional, for CSS/JS files if needed later)
static_path = Path("static")
if not static_path.exists():
    static_path.mkdir(exist_ok=True)
app.mount("/static", StaticFiles(directory="static"), name="static")


from fastapi.security.api_key import APIKeyHeader
from starlette.status import HTTP_403_FORBIDDEN

API_KEY = os.getenv("APP_API_KEY", "your-super-secret-api-key-here")
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)

async def get_api_key(api_key_header: str = Depends(api_key_header)):
    if api_key_header == API_KEY:
        return api_key_header
    else:
        raise HTTPException(
            status_code=HTTP_403_FORBIDDEN, detail="Could not validate API KEY"
        )



# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------
@app.get("/health", tags=["System"])
def health_check():
    """Returns service health status."""
    return {"status": "ok", "timestamp": datetime.utcnow().isoformat()}


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------
@app.get("/stats", tags=["System"])
def get_stats(db: Session = Depends(get_db), api_key: str = Depends(get_api_key)):
    """Returns aggregate statistics about processed emails."""
    total = db.query(func.count(EmailRecord.id)).scalar()
    processed = db.query(func.count(EmailRecord.id)).filter(EmailRecord.status == "processed").scalar()
    failed = db.query(func.count(EmailRecord.id)).filter(EmailRecord.status == "failed").scalar()
    latest = db.query(func.max(EmailRecord.created_at)).scalar()

    source_counts = (
        db.query(EmailRecord.source, func.count(EmailRecord.id))
        .group_by(EmailRecord.source)
        .all()
    )

    return {
        "total_records": total,
        "processed": processed,
        "failed": failed,
        "latest_processed_at": latest.isoformat() if latest else None,
        "by_source": {src: cnt for src, cnt in source_counts},
    }


# ---------------------------------------------------------------------------
# Records — list (paginated)
# ---------------------------------------------------------------------------
@app.get("/records", tags=["Records"])
def list_records(
    page: int = Query(1, ge=1, description="Page number (1-indexed)"),
    page_size: int = Query(20, ge=1, le=100, description="Records per page"),
    status: Optional[str] = Query(None, description="Filter by status: processed | failed"),
    source: Optional[str] = Query(None, description="Filter by source: body | excel | image | none"),
    db: Session = Depends(get_db),
    api_key: str = Depends(get_api_key)
):
    """
    List all email records with optional filtering and pagination.
    """
    query = db.query(EmailRecord)

    if status:
        query = query.filter(EmailRecord.status == status)
    if source:
        query = query.filter(EmailRecord.source == source)

    total = query.count()
    records = (
        query.order_by(EmailRecord.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": (total + page_size - 1) // page_size,
        "records": [r.to_dict() for r in records],
    }


# ---------------------------------------------------------------------------
# Records — export
# ---------------------------------------------------------------------------
@app.get("/records/export/csv", tags=["Records"])
def export_records_csv():
    """Trigger CSV export and return the file."""
    try:
        from app.processor import export_to_csv
        export_to_csv()
        csv_path = Path("extracted_car_listings.csv")
        if not csv_path.exists():
            raise HTTPException(status_code=404, detail="CSV file not found.")
        return FileResponse(
            path=csv_path, 
            filename="extracted_car_listings.csv",
            media_type="text/csv"
        )
    except Exception as e:
        logger.error(f"API CSV export failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ---------------------------------------------------------------------------
# Records — single
# ---------------------------------------------------------------------------
@app.get("/records/{record_id}", tags=["Records"])
def get_record(record_id: int, db: Session = Depends(get_db), api_key: str = Depends(get_api_key)):
    """Retrieve a single email record by its database ID."""
    record = db.query(EmailRecord).filter(EmailRecord.id == record_id).first()
    if not record:
        raise HTTPException(status_code=404, detail=f"Record {record_id} not found.")
    return record.to_dict()


# ---------------------------------------------------------------------------
# Records — search by message_id
# ---------------------------------------------------------------------------
@app.get("/records/search/message", tags=["Records"])
def search_by_message_id(
    message_id: str = Query(..., description="Gmail Message-ID to look up"),
    db: Session = Depends(get_db),
    api_key: str = Depends(get_api_key)
):
    """Check if a specific email (by Message-ID) has been processed."""
    record = db.query(EmailRecord).filter(EmailRecord.message_id == message_id).first()
    if not record:
        raise HTTPException(status_code=404, detail="Message not found in database.")
    return record.to_dict()
