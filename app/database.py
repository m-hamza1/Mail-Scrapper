"""
database.py — SQLAlchemy models, engine, session factory, and DB initialization
"""
from datetime import datetime
from sqlalchemy import (
    Column,
    Integer,
    String,
    Text,
    DateTime,
    UniqueConstraint,
    create_engine,
)
from sqlalchemy.orm import declarative_base, sessionmaker
from app.config import settings
from app.logger import get_logger

logger = get_logger(__name__)

Base = declarative_base()

class EmailImage(Base):
    """Stores all images for each email as blobs."""
    __tablename__ = "email_images"

    id = Column(Integer, primary_key=True, autoincrement=True)
    email_record_id = Column(Integer, nullable=False)
    image_data = Column(String(length=4294967295), nullable=False)  # LONGBLOB
    filename = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "email_record_id": self.email_record_id,
            "filename": self.filename,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
"""
database.py — SQLAlchemy models, engine, session factory, and DB initialization
"""
from datetime import datetime
from sqlalchemy import (
    Column,
    Integer,
    String,
    Text,
    DateTime,
    UniqueConstraint,
    create_engine,
)
from sqlalchemy.orm import declarative_base, sessionmaker
from app.config import settings
from app.logger import get_logger

logger = get_logger(__name__)

Base = declarative_base()

engine = create_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,       # Detect stale connections
    pool_size=5,
    max_overflow=10,
    echo=False,
)

SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)


class EmailRecord(Base):
    """Stores extracted data from each processed email."""

    __tablename__ = "email_records"

    id = Column(Integer, primary_key=True, autoincrement=True)
    message_id = Column(String(255), nullable=False, unique=True, index=True)
    model = Column(Text, nullable=True)
    price = Column(Text, nullable=True)
    condition = Column(Text, nullable=True)
    location = Column(Text, nullable=True)
    contact = Column(Text, nullable=True)
    image_path = Column(Text, nullable=True)
    source = Column(String(50), nullable=True)   # 'body' | 'excel' | 'image'
    status = Column(String(50), default="processed")  # 'processed' | 'failed'
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint("message_id", name="uq_email_records_message_id"),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "message_id": self.message_id,
            "model": self.model,
            "price": self.price,
            "condition": self.condition,
            "location": self.location,
            "contact": self.contact,
            "image_path": self.image_path,
            "source": self.source,
            "status": self.status,
            "error_message": self.error_message,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


def init_db() -> None:
    """Create all tables if they don't exist."""
    logger.info("Initializing database tables...")
    Base.metadata.create_all(bind=engine)
    logger.info("Database tables ready.")


def get_db():
    """FastAPI dependency: yields a DB session and closes it after use."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
