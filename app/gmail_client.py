"""
gmail_client.py — Gmail API OAuth2 authentication and email fetching utilities
"""
import base64
import os
import json
from email import message_from_bytes
from email.header import decode_header
from typing import Optional
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from app.config import settings
from app.logger import get_logger

logger = get_logger(__name__)


def get_service():
    """
    Authenticate with Gmail API using OAuth2.
    On first run, opens a browser for user consent and saves the token.
    Subsequent runs use the saved token (auto-refreshed if expired).
    """
    creds: Optional[Credentials] = None
    token_path = settings.GMAIL_TOKEN_PATH
    credentials_path = settings.GMAIL_CREDENTIALS_PATH

    if os.path.exists(token_path):
        creds = Credentials.from_authorized_user_file(token_path, settings.GMAIL_SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            logger.info("Refreshing expired Gmail OAuth token...")
            creds.refresh(Request())
        else:
            if not os.path.exists(credentials_path):
                raise FileNotFoundError(
                    f"Gmail credentials not found at: {credentials_path}\n"
                    "Download credentials.json from Google Cloud Console and place it there."
                )
            flow = InstalledAppFlow.from_client_secrets_file(
                credentials_path, settings.GMAIL_SCOPES
            )
            creds = flow.run_local_server(port=0)

        # Save the token for future runs
        os.makedirs(os.path.dirname(token_path), exist_ok=True)
        with open(token_path, "w") as token_file:
            token_file.write(creds.to_json())
        logger.info(f"Gmail OAuth token saved to {token_path}")

    service = build("gmail", "v1", credentials=creds)
    logger.info("Gmail API service initialized successfully.")
    return service


def _decode_header_value(value: str) -> str:
    """Decode encoded email header values."""
    parts = decode_header(value)
    decoded = []
    for part, encoding in parts:
        if isinstance(part, bytes):
            decoded.append(part.decode(encoding or "utf-8", errors="replace"))
        else:
            decoded.append(part)
    return " ".join(decoded)


def _get_body_text(payload: dict) -> str:
    """Recursively extract plain text body from email payload."""
    body_text = ""
    mime_type = payload.get("mimeType", "")

    if mime_type == "text/plain":
        data = payload.get("body", {}).get("data", "")
        if data:
            body_text = base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")
    elif mime_type in ("multipart/mixed", "multipart/alternative", "multipart/related"):
        for part in payload.get("parts", []):
            body_text += _get_body_text(part)

    return body_text


def _save_attachment(service, user_id: str, msg_id: str, part: dict) -> Optional[str]:
    """Download and save an attachment. Returns the local file path."""
    filename = part.get("filename", "")
    if not filename:
        return None

    attachment_id = part.get("body", {}).get("attachmentId")
    if not attachment_id:
        # Inline data
        data = part.get("body", {}).get("data", "")
        if not data:
            return None
        file_data = base64.urlsafe_b64decode(data)
    else:
        try:
            attachment = (
                service.users()
                .messages()
                .attachments()
                .get(userId=user_id, messageId=msg_id, id=attachment_id)
                .execute(num_retries=1)
            )
            file_data = base64.urlsafe_b64decode(attachment["data"])
        except TimeoutError:
            logger.warning(f"Timeout downloading attachment '{filename}' for msg {msg_id} — skipping.")
            return None
        except Exception as e:
            logger.warning(f"Failed to download attachment '{filename}' for msg {msg_id}: {e} — skipping.")
            return None

    save_dir = Path(settings.ATTACHMENT_SAVE_DIR) / msg_id
    save_dir.mkdir(parents=True, exist_ok=True)
    file_path = save_dir / filename

    with open(file_path, "wb") as f:
        f.write(file_data)

    logger.info(f"Saved attachment: {file_path}")
    return str(file_path)


def _extract_attachments(service, user_id: str, msg_id: str, payload: dict) -> dict:
    """
    Walk the email payload and collect:
      - excel_paths: list of .xlsx/.xls file paths
      - image_paths: list of image file paths
      - eml_paths:   list of .eml (forwarded email) file paths
    """
    excel_paths = []
    image_paths = []
    eml_paths   = []

    def _walk(part):
        mime = part.get("mimeType", "")
        filename = part.get("filename", "")

        if filename:
            ext = Path(filename).suffix.lower()
            saved_path = _save_attachment(service, user_id, msg_id, part)
            if saved_path:
                if ext in (".xlsx", ".xls", ".csv"):
                    excel_paths.append(saved_path)
                elif mime.startswith("image/") or ext in (".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".gif"):
                    image_paths.append(saved_path)
                elif ext == ".eml" or mime in ("message/rfc822", "application/octet-stream"):
                    if ext == ".eml" or filename.lower().endswith(".eml"):
                        eml_paths.append(saved_path)

        for sub_part in part.get("parts", []):
            _walk(sub_part)

    _walk(payload)
    return {"excel_paths": excel_paths, "image_paths": image_paths, "eml_paths": eml_paths}


def fetch_unread_emails(service) -> list[dict]:
    """
    Fetch all unread emails from Gmail inbox.
    Returns a list of structured email dicts.
    """
    try:
        # Fetch unread emails: those with attachments (forwarded car .eml files)
        # OR those containing car-related keywords in subject/body
        CAR_QUERY = (
            "is:unread in:inbox ("
            "has:attachment OR "
            "car OR vehicle OR گاڑی OR "
            "honda OR toyota OR suzuki OR kia OR hyundai OR daihatsu OR nissan OR "
            "mehran OR cultus OR alto OR city OR civic OR corolla OR "
            "fortuner OR prado OR hilux OR vitz OR wagon OR "
            "\"for sale\" OR \"برائے فروخت\" OR "
            "sedan OR hatchback OR SUV OR "
            "mileage OR registration OR قیمت"
            ")"
        )
        results = (
            service.users()
            .messages()
            .list(userId="me", q=CAR_QUERY, maxResults=50)
            .execute()
        )
        messages = results.get("messages", [])
        logger.info(f"Found {len(messages)} unread email(s).")
    except HttpError as e:
        logger.error(f"Failed to list messages: {e}")
        return []

    emails = []
    for msg_ref in messages:
        msg_id = msg_ref["id"]
        try:
            msg = (
                service.users()
                .messages()
                .get(userId="me", id=msg_id, format="full")
                .execute()
            )

            headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
            subject = _decode_header_value(headers.get("Subject", "(No Subject)"))
            sender = _decode_header_value(headers.get("From", ""))
            message_id_header = headers.get("Message-ID", msg_id)

            # Handle forwarded emails — prefer original sender
            original_sender = headers.get("X-Forwarded-From") or headers.get("X-Original-From") or sender

            body_text = _get_body_text(msg.get("payload", {}))
            attachments = _extract_attachments(service, "me", msg_id, msg.get("payload", {}))

            emails.append(
                {
                    "gmail_id": msg_id,
                    "message_id": message_id_header.strip("<>"),
                    "subject": subject,
                    "sender": original_sender,
                    "body": body_text.strip(),
                    "excel_paths": attachments["excel_paths"],
                    "image_paths": attachments["image_paths"],
                    "eml_paths":   attachments["eml_paths"],
                }
            )
        except TimeoutError:
            logger.warning(f"Timeout fetching message {msg_id} — skipping.")
        except HttpError as e:
            logger.error(f"Failed to fetch message {msg_id}: {e}")
        except Exception as e:
            logger.warning(f"Unexpected error fetching message {msg_id}: {e} — skipping.")

    return emails


def mark_as_read(service, gmail_id: str) -> None:
    """Remove the UNREAD label from a message."""
    try:
        service.users().messages().modify(
            userId="me",
            id=gmail_id,
            body={"removeLabelIds": ["UNREAD"]},
        ).execute()
        logger.debug(f"Marked message {gmail_id} as read.")
    except HttpError as e:
        logger.warning(f"Could not mark message {gmail_id} as read: {e}")
