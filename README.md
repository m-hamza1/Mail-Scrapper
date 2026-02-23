# Email Automation & Data Extraction System

A **production-ready Python system** that automatically reads Gmail, extracts structured data (Model, Price, Condition, Location, Contact) from email bodies, Excel attachments, and images, and stores everything in MySQL.

---

## Architecture

```
Gmail API → Fetch Unread Emails
    ↓
Duplicate Check (message_id in DB)
    ↓
Extraction Strategy (Excel → Image OCR/Vision → Body AI)
    ↓
MySQL Storage
    ↓
Mark Email as Read
    ↓
FastAPI Admin API (view records)
```

---

## Prerequisites

| Tool                 | Version | Notes                     |
| -------------------- | ------- | ------------------------- |
| Python               | 3.10+   |                           |
| MySQL                | 8+      | Running locally or remote |
| Tesseract OCR        | 5.x     | For image text extraction |
| Google Cloud Project | —       | For Gmail API credentials |

### Install Tesseract OCR (Windows)

Download from: https://github.com/UB-Mannheim/tesseract/wiki  
Add to PATH: `C:\Program Files\Tesseract-OCR`

---

## Step-by-Step Setup

### 1. Clone / Copy the Project

```powershell
cd C:\Users\pc\Desktop\email
```

### 2. Create Virtual Environment

```powershell
python -m venv venv
venv\Scripts\activate
```

### 3. Install Dependencies

```powershell
pip install -r requirements.txt
```

### 4. Configure Environment Variables

```powershell
copy .env.example .env
```

Edit `.env` and fill in:

- `OPENAI_API_KEY` — from https://platform.openai.com/api-keys
- `DATABASE_URL` — your MySQL connection string
- `GMAIL_CREDENTIALS_PATH` — path to your `credentials.json`

### 5. Set Up Gmail API Credentials

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a new project (or select existing)
3. Enable **Gmail API**: APIs & Services → Library → Gmail API → Enable
4. Create OAuth 2.0 credentials:
   - APIs & Services → Credentials → Create Credentials → OAuth client ID
   - Application type: **Desktop app**
   - Download the JSON file
5. Rename it to `credentials.json` and place it in the `credentials/` folder
6. Add your Gmail address as a **Test User** under OAuth consent screen

### 6. Create MySQL Database

```sql
CREATE DATABASE email_automation;
```

### 7. Initialize Database Tables

```powershell
python -c "from app.database import init_db; init_db()"
```

Or run the raw SQL:

```powershell
mysql -u root -p email_automation < schema.sql
```

### 8. Run the System

```powershell
python main.py
```

On **first run**, a browser window will open for Gmail OAuth consent. After approving, the token is saved to `credentials/token.json` for future runs.

The system will:

- Process all current unread emails immediately
- Check for new emails every 5 minutes
- Serve the admin API at http://localhost:8000

---

## Admin API Endpoints

| Method | Endpoint                                 | Description                  |
| ------ | ---------------------------------------- | ---------------------------- |
| GET    | `/health`                                | Health check                 |
| GET    | `/stats`                                 | Processing statistics        |
| GET    | `/records`                               | List all records (paginated) |
| GET    | `/records/{id}`                          | Get record by ID             |
| GET    | `/records/search/message?message_id=...` | Find by Message-ID           |

**Interactive docs:** http://localhost:8000/docs

### Query Parameters for `/records`

| Param       | Default | Description                                 |
| ----------- | ------- | ------------------------------------------- |
| `page`      | 1       | Page number                                 |
| `page_size` | 20      | Records per page (max 100)                  |
| `status`    | —       | Filter: `processed` or `failed`             |
| `source`    | —       | Filter: `body`, `excel`, `image`, or `none` |

---

## Extraction Logic

```
Email received
    ├── Has Excel/CSV attachment?  → pandas column mapping
    ├── Has image attachment?      → Tesseract OCR → OpenAI parse
    │                                (fallback: GPT-4 Vision)
    └── Has body text?             → OpenAI gpt-4o-mini structured prompt
```

All strategies return: `{model, price, condition, location, contact}` — `null` if not found.

---

## Project Structure

```
email/
├── app/
│   ├── __init__.py
│   ├── config.py          # Settings from .env
│   ├── logger.py          # Rotating file + console logging
│   ├── database.py        # SQLAlchemy models & DB init
│   ├── gmail_client.py    # Gmail OAuth2 + email fetching
│   ├── extractor.py       # Multi-strategy data extraction
│   ├── processor.py       # Email processing pipeline
│   ├── scheduler.py       # APScheduler (every 5 min)
│   └── api.py             # FastAPI admin endpoints
├── credentials/           # Place credentials.json here
├── attachments/           # Auto-created; stores email attachments
├── logs/                  # Auto-created; rotating log files
├── .env.example           # Environment variable template
├── .env                   # Your actual config (never commit!)
├── requirements.txt
├── schema.sql             # Raw SQL schema (alternative to auto-create)
├── main.py                # Entry point
└── README.md
```

---

## Environment Variables Reference

| Variable                 | Required | Default                        | Description                         |
| ------------------------ | -------- | ------------------------------ | ----------------------------------- |
| `OPENAI_API_KEY`         | ✅       | —                              | OpenAI API key                      |
| `OPENAI_MODEL`           |          | `gpt-4o-mini`                  | Model for text extraction           |
| `DATABASE_URL`           | ✅       | —                              | MySQL connection string             |
| `GMAIL_CREDENTIALS_PATH` | ✅       | `credentials/credentials.json` | OAuth credentials file              |
| `GMAIL_TOKEN_PATH`       |          | `credentials/token.json`       | Saved OAuth token                   |
| `ATTACHMENT_SAVE_DIR`    |          | `attachments`                  | Where to save attachments           |
| `LOG_LEVEL`              |          | `INFO`                         | `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| `POLL_INTERVAL_MINUTES`  |          | `5`                            | How often to check Gmail            |
| `API_HOST`               |          | `0.0.0.0`                      | FastAPI bind host                   |
| `API_PORT`               |          | `8000`                         | FastAPI port                        |

---

## Duplicate Prevention

- `message_id` has a `UNIQUE` constraint in MySQL
- Before inserting, the processor checks if `message_id` already exists
- Race conditions handled via `IntegrityError` catch + rollback
- Failed emails are saved with `status=failed` to prevent infinite retries

---

## Logs

Logs are written to `logs/email_automation.log` (rotating, max 10 MB × 5 files) and also printed to the console.

```
2026-02-18 13:00:00 | INFO     | app.processor | Starting email processing cycle...
2026-02-18 13:00:01 | INFO     | app.processor | Processing: [abc123] Subject: iPhone for sale
2026-02-18 13:00:02 | INFO     | app.extractor | Extracted data from Excel: attachments/abc123/inventory.xlsx
2026-02-18 13:00:02 | INFO     | app.processor | Saved record id=42
```
