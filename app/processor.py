"""
processor.py — Main email processing pipeline orchestrator
"""
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.database import EmailRecord, EmailImage, SessionLocal
from app.extractor import extract, reset_quota_flag
from app.gmail_client import fetch_unread_emails, get_service, mark_as_read
from app.logger import get_logger
import pandas as pd

logger = get_logger(__name__)


def _is_duplicate(db, message_id: str) -> bool:
    """Check if a message_id already exists in the database."""
    return db.query(EmailRecord).filter(EmailRecord.message_id == message_id).first() is not None


def process_emails() -> None:
    """
    Main pipeline:
      1. Authenticate with Gmail
      2. Fetch unread emails
      3. For each email:
         a. Skip if already processed (duplicate check)
         b. Extract 5 attributes
         c. Save to DB
         d. Mark email as read
      4. Log summary
    """
    logger.info("=" * 60)
    logger.info("Starting email processing cycle...")

    # Reset Gemini quota flag so this cycle gets a fresh attempt
    reset_quota_flag()

    try:
        service = get_service()
    except Exception as e:
        logger.error(f"Failed to authenticate with Gmail: {e}")
        return

    emails = fetch_unread_emails(service)
    if not emails:
        logger.info("No unread emails to process.")
        return

    processed = 0
    skipped = 0
    failed = 0

    db = SessionLocal()
    try:
        for email_data in emails:
            message_id = email_data["message_id"]
            gmail_id = email_data["gmail_id"]
            subject = email_data.get("subject", "")

            logger.info(f"Processing: [{message_id}] Subject: {subject}")

            # --- Duplicate check ---
            if _is_duplicate(db, message_id):
                logger.info(f"  → Skipping duplicate: {message_id}")
                skipped += 1
                # Still mark as read so it doesn't keep appearing
                mark_as_read(service, gmail_id)
                continue

            # --- Extract attributes ---
            try:
                attributes, source = extract(email_data)
                logger.info(f"  → Extracted via [{source}]: {attributes}")
            except Exception as e:
                logger.error(f"  → Extraction error for {message_id}: {e}", exc_info=True)
                # Save a failed record so we don't retry indefinitely
                _save_failed_record(db, message_id, str(e))
                mark_as_read(service, gmail_id)
                failed += 1
                continue


            # --- Save to DB ---
            record = EmailRecord(
                message_id=message_id,
                model=attributes.get("model"),
                price=attributes.get("price"),
                condition=attributes.get("condition"),
                location=attributes.get("location"),
                contact=attributes.get("contact"),
                image_path=None,  # Deprecated, now using separate table
                source=source,
                status="processed",
            )
            try:
                db.add(record)
                db.commit()
                logger.info(f"  → Saved record id={record.id}")

                # --- Save all images as blobs in email_images table ---
                if email_data.get("image_paths"):
                    for img_path in email_data["image_paths"]:
                        try:
                            with open(img_path, "rb") as img_file:
                                img_blob = img_file.read()
                            img_row = EmailImage(
                                email_record_id=record.id,
                                image_data=img_blob,
                                filename=img_path.split("/")[-1] if "/" in img_path else img_path.split("\\")[-1]
                            )
                            db.add(img_row)
                        except Exception as e:
                            logger.error(f"  → Failed to save image {img_path} for record {record.id}: {e}")
                    db.commit()
            except IntegrityError:
                db.rollback()
                logger.warning(f"  → Duplicate insert race condition for {message_id}, skipping.")
                skipped += 1
                mark_as_read(service, gmail_id)
                continue
            except Exception as e:
                db.rollback()
                logger.error(f"  → DB save failed for {message_id}: {e}", exc_info=True)
                failed += 1
                continue

            # --- Mark as read ---
            mark_as_read(service, gmail_id)
            processed += 1

    finally:
        db.close()

    logger.info(
        f"Cycle complete — Processed: {processed}, Skipped (duplicates): {skipped}, Failed: {failed}"
    )
    
    # Export all records to CSV for easy viewing in Excel
    export_to_csv()
    
    logger.info("=" * 60)


def export_to_csv() -> None:
    """Fetch all records from DB and save to extracted_car_listings.csv."""
    db = SessionLocal()
    try:
        records = db.query(EmailRecord).order_by(EmailRecord.created_at.desc()).all()
        if not records:
            return

        data = [r.to_dict() for r in records]
        df = pd.DataFrame(data)

        # Reorder/Select key columns for the user
        columns = ["model", "price", "condition", "location", "contact", "source", "status", "created_at"]
        df = df[columns]

        csv_path = "extracted_car_listings.csv"
        df.to_csv(csv_path, index=False, encoding="utf-8-sig") # utf-8-sig for Excel compatibility
        logger.info(f"✅ Data exported to CSV: {csv_path}")
    except Exception as e:
        logger.error(f"Failed to export CSV: {e}")
    finally:
        db.close()


def _save_failed_record(db, message_id: str, error_message: str) -> None:
    """Persist a failed-status record so the email isn't retried on next cycle."""
    try:
        record = EmailRecord(
            message_id=message_id,
            status="failed",
            error_message=error_message[:1000],
        )
        db.add(record)
        db.commit()
    except IntegrityError:
        db.rollback()
    except Exception as e:
        db.rollback()
        logger.error(f"Could not save failed record for {message_id}: {e}")
