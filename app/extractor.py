"""
extractor.py — Multi-strategy data extraction using Google Gemini API

Extraction priority:
  1. Excel attachment  → pandas
  2. Image attachment  → pytesseract OCR + Gemini parse
                         (fallback: Gemini Vision directly)
  3. Email body text   → Gemini structured prompt

Always returns a dict with keys: model, price, condition, location, contact
Missing values are returned as None.
"""
import base64
import json
import re
from pathlib import Path
from typing import Optional

from openai import OpenAI
import pandas as pd

from app.config import settings
from app.logger import get_logger

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Configure OpenAI client once at module load
# ---------------------------------------------------------------------------
client = OpenAI(api_key=settings.OPENAI_API_KEY)

# ---------------------------------------------------------------------------
# Rate-limit guard: if 429 hit, skip all Gemini calls for this cycle
# ---------------------------------------------------------------------------
_quota_exhausted: bool = False

def reset_quota_flag() -> None:
    """Call this at the start of each processing cycle to re-enable AI calls."""
    global _quota_exhausted
    _quota_exhausted = False

# ---------------------------------------------------------------------------
# Attribute keys we always want
# ---------------------------------------------------------------------------
REQUIRED_KEYS = ["model", "price", "condition", "location", "contact"]
_EMPTY_RESULT = {k: None for k in REQUIRED_KEYS}

# ---------------------------------------------------------------------------
# Column name aliases for Excel extraction
# ---------------------------------------------------------------------------
_COLUMN_ALIASES = {
    "model":     ["model", "make", "device", "product", "item"],
    "price":     ["price", "cost", "amount", "rate", "value"],
    "condition": ["condition", "state", "grade", "quality"],
    "location":  ["location", "city", "area", "address", "region", "place"],
    "contact":   ["contact", "phone", "mobile", "email", "number", "tel"],
}


def _normalise_keys(raw: dict) -> dict:
    """Ensure result always has exactly the 5 required keys."""
    result = {}
    for key in REQUIRED_KEYS:
        val = raw.get(key)
        result[key] = str(val).strip() if val not in (None, "", "null", "None") else None
    return result


def _parse_json_response(raw: str) -> Optional[dict]:
    """Extract and parse JSON from AI response (handles markdown code blocks)."""
    raw = re.sub(r"```(?:json)?", "", raw).strip().rstrip("`").strip()
    try:
        data = json.loads(raw)
        return _normalise_keys(data)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if match:
            try:
                data = json.loads(match.group())
                return _normalise_keys(data)
            except json.JSONDecodeError:
                pass
    logger.warning(f"Could not parse JSON from response: {raw[:200]}")
    return None


# ---------------------------------------------------------------------------
# Strategy 0: Forwarded .eml files (highest priority)
# ---------------------------------------------------------------------------
def _read_eml_text(eml_path: str) -> str:
    """Read a .eml file and return its plain text body content."""
    import email as email_lib
    try:
        with open(eml_path, "rb") as f:
            msg = email_lib.message_from_bytes(f.read())

        text_parts = []
        if msg.is_multipart():
            for part in msg.walk():
                if part.get_content_type() == "text/plain":
                    charset = part.get_content_charset() or "utf-8"
                    try:
                        text_parts.append(part.get_payload(decode=True).decode(charset, errors="replace"))
                    except Exception:
                        pass
        else:
            if msg.get_content_type() == "text/plain":
                charset = msg.get_content_charset() or "utf-8"
                text_parts.append(msg.get_payload(decode=True).decode(charset, errors="replace"))

        # Also grab subject from forwarded email as extra context
        fwd_subject = msg.get("Subject", "")
        combined = f"Subject: {fwd_subject}\n\n" + "\n".join(text_parts)
        return combined.strip()
    except Exception as e:
        logger.warning(f"Failed to read .eml file {eml_path}: {e}")
        return ""


def _extract_from_eml(eml_paths: list[str]) -> Optional[dict]:
    """Parse forwarded .eml attachments and extract car data via OpenAI."""
    for path in eml_paths:
        logger.info(f"Reading forwarded .eml: {path}")
        text = _read_eml_text(path)
        if text.strip():
            result = _parse_text_with_openai(text, source_hint="forwarded car listing email")
            if result and any(v for v in result.values()):
                logger.info(f"Extracted car data from .eml: {path}")
                return result
        else:
            logger.warning(f"No text content found in .eml: {path}")
    return None


# ---------------------------------------------------------------------------
# Strategy 1: Excel / CSV
# ---------------------------------------------------------------------------
def _extract_from_excel(excel_paths: list[str]) -> Optional[dict]:
    for path in excel_paths:
        try:
            ext = Path(path).suffix.lower()
            df = pd.read_csv(path) if ext == ".csv" else pd.read_excel(path)
            df.columns = [str(c).strip().lower() for c in df.columns]

            row_data = {}
            for attr, aliases in _COLUMN_ALIASES.items():
                for alias in aliases:
                    if alias in df.columns:
                        vals = df[alias].dropna()
                        if not vals.empty:
                            row_data[attr] = str(vals.iloc[0])
                        break

            if row_data:
                logger.info(f"Extracted data from Excel: {path}")
                return _normalise_keys(row_data)
        except Exception as e:
            logger.warning(f"Excel extraction failed for {path}: {e}")
    return None


# ---------------------------------------------------------------------------
# Strategy 2: Image — OCR then Gemini parse, or Gemini Vision directly
# ---------------------------------------------------------------------------
def _ocr_image(image_path: str) -> str:
    """Run Tesseract OCR on an image and return extracted text."""
    try:
        import pytesseract
        from PIL import Image

        img = Image.open(image_path)
        text = pytesseract.image_to_string(img)
        logger.info(f"OCR completed for {image_path} ({len(text)} chars)")
        return text
    except ImportError:
        logger.warning("pytesseract/Pillow not installed; skipping OCR.")
        return ""
    except Exception as e:
        logger.warning(f"OCR failed for {image_path}: {e}")
        return ""


def _extract_from_image_vision(image_path: str) -> Optional[dict]:
    """Use OpenAI Vision to extract attributes directly from an image."""
    global _quota_exhausted
    if _quota_exhausted:
        logger.debug("OpenAI quota exhausted this cycle — skipping vision.")
        return None
    try:
        from PIL import Image as PILImage

        # Convert image to base64 for OpenAI
        with open(image_path, "rb") as image_file:
            base64_image = base64.b64encode(image_file.read()).decode('utf-8')

        prompt = (
            "Extract the following 5 attributes from this car listing image and return ONLY valid JSON:\n"
            '{"model": "...", "price": "...", "condition": "...", "location": "...", "contact": "..."}\n'
            "Use null for any attribute not found. Return ONLY the JSON object, no other text."
        )

        response = client.chat.completions.create(
            model=settings.OPENAI_MODEL,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/jpeg;base64,{base64_image}"
                            }
                        },
                    ],
                }
            ],
            max_tokens=300,
            response_format={"type": "json_object"}
        )
        raw = response.choices[0].message.content.strip()
        logger.info(f"OpenAI Vision response for {image_path}: {raw[:100]}")
        return _parse_json_response(raw)
    except Exception as e:
        err_str = str(e).lower()
        if "429" in err_str or "quota" in err_str or "rate_limit" in err_str:
            _quota_exhausted = True
            logger.warning("OpenAI rate limit exceeded (429) — skipping all remaining calls this cycle.")
        else:
            logger.warning(f"OpenAI Vision extraction failed for {image_path}: {e}")
        return None


def _extract_from_images(image_paths: list[str]) -> Optional[dict]:
    for path in image_paths:
        # Try OCR first (cheaper)
        ocr_text = _ocr_image(path)
        if ocr_text.strip():
            result = _parse_text_with_openai(ocr_text, source_hint="OCR image text")
            if result:
                logger.info(f"Extracted data from image via OCR+OpenAI: {path}")
                return result

        # Fallback: OpenAI Vision
        result = _extract_from_image_vision(path)
        if result:
            logger.info(f"Extracted data from image via OpenAI Vision: {path}")
            return result

    return None


# ---------------------------------------------------------------------------
# Strategy 3: Email body via Gemini
# ---------------------------------------------------------------------------
_EXTRACTION_PROMPT = (
    "You are a car/vehicle listing data extraction assistant for Pakistan's used car market.\n"
    "Extract exactly these 5 attributes from the email text below:\n\n"
    "  - model      : Car make + model + year (e.g. 'Toyota Corolla 2020', 'Honda Civic 2019', 'Suzuki Alto 2022')\n"
    "  - price      : Asking price in PKR or USD (e.g. 'Rs. 35 Lac', '2,500,000 PKR', '$8000')\n"
    "  - condition  : Car condition (e.g. 'Used', 'New', 'First Owner', '2nd hand', 'Excellent', 'Good', mileage info)\n"
    "  - location   : City or area in Pakistan (e.g. 'Lahore', 'Karachi', 'Islamabad', 'DHA Phase 5')\n"
    "  - contact    : Seller phone number or email (e.g. '03001234567', '+92-300-1234567')\n\n"
    "Rules:\n"
    "  - Use null for any field not found in the text.\n"
    "  - If this email is NOT about a car/vehicle for sale, return all fields as null.\n"
    "  - Do NOT guess or invent data. Only extract what is explicitly written.\n\n"
    "Return ONLY a valid JSON object. No explanation, no markdown, no extra text.\n"
    'Example: {"model": "Toyota Corolla GLi 2019", "price": "Rs. 42 Lac", "condition": "Used - 85,000 km", "location": "Lahore", "contact": "03211234567"}\n'
)


def _parse_text_with_openai(text: str, source_hint: str = "text") -> Optional[dict]:
    """Send text to OpenAI and parse the 5 attributes from the response."""
    global _quota_exhausted
    if _quota_exhausted:
        logger.debug("OpenAI quota exhausted this cycle — skipping.")
        return None
    if not text.strip():
        return None
    try:
        full_prompt = f"{_EXTRACTION_PROMPT}\n\nExtract attributes from this {source_hint}:\n\n{text[:6000]}"
        
        response = client.chat.completions.create(
            model=settings.OPENAI_MODEL,
            messages=[
                {"role": "system", "content": "You are a professional car data extraction assistant."},
                {"role": "user", "content": full_prompt}
            ],
            response_format={"type": "json_object"}
        )
        raw = response.choices[0].message.content.strip()
        logger.debug(f"OpenAI response: {raw[:200]}")
        return _parse_json_response(raw)
    except Exception as e:
        err_str = str(e).lower()
        if "429" in err_str or "quota" in err_str or "rate_limit" in err_str:
            _quota_exhausted = True
            logger.warning("OpenAI rate limit exceeded (429) — skipping all remaining calls this cycle.")
        else:
            logger.error(f"OpenAI extraction failed: {e}")
        return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def extract(email_data: dict) -> tuple[dict, str]:
    """
    Main extraction entry point.

    Returns:
        (attributes_dict, source) where source is 'eml' | 'excel' | 'image' | 'body' | 'none'
        attributes_dict always has all 5 keys (None if not found)
    """
    # 0. Try forwarded .eml attachments first (user's car listings come as .eml files)
    if email_data.get("eml_paths"):
        result = _extract_from_eml(email_data["eml_paths"])
        if result:
            return result, "eml"

    # 1. Try Excel
    if email_data.get("excel_paths"):
        result = _extract_from_excel(email_data["excel_paths"])
        if result:
            return result, "excel"

    # 2. Try Image
    if email_data.get("image_paths"):
        result = _extract_from_images(email_data["image_paths"])
        if result:
            return result, "image"

    # 3. Try body text
    body = email_data.get("body", "")
    if body:
        result = _parse_text_with_openai(body, source_hint="email body")
        if result:
            return result, "body"

    logger.warning(f"No data could be extracted from email: {email_data.get('message_id')}")
    return _EMPTY_RESULT.copy(), "none"
