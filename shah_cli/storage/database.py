from datetime import datetime
from typing import Optional

from sqlmodel import Field, Session, SQLModel, create_engine, select

from shah_cli.config.settings import settings


# ---------------------------------------------------------------------------
# Table definitions
# ---------------------------------------------------------------------------
# SQLModel classes are both Pydantic models AND SQLAlchemy ORM tables.
# `table=True` is what tells SQLModel to create an actual DB table for this.
# Without it the class behaves like a plain Pydantic model.

class EmailRecord(SQLModel, table=True):
    """Stores raw emails exactly as fetched from Graph API."""
    __tablename__ = "emails"

    id: str = Field(primary_key=True)   # Graph API message ID — already unique
    sender: str
    subject: str
    body: str                           # raw HTML
    received_at: datetime
    is_read: bool = False
    conversation_id: str = ""
    synced_at: datetime = Field(default_factory=datetime.utcnow)


class EmbeddingRecord(SQLModel, table=True):
    """Stores the embedding vector for each email body.

    Kept separate from ClassificationRecord so embeddings can be generated
    independently (e.g. re-embedded with a different model later).
    """
    __tablename__ = "embeddings"

    email_id: str = Field(primary_key=True)
    # Vectors are stored as JSON arrays — SQLite has no native vector type.
    # A 768-dim nomic-embed-text vector serialised as JSON is ~6KB per email.
    vector: str                              # JSON-encoded list[float]
    model: str = ""                          # which model produced this vector
    created_at: datetime = Field(default_factory=datetime.utcnow)


class ClassificationRecord(SQLModel, table=True):
    """Stores the classifier output for each email."""
    __tablename__ = "classifications"

    # Auto-incrementing surrogate key — classifications don't have a natural ID
    id: Optional[int] = Field(default=None, primary_key=True)
    email_id: str = Field(index=True)   # index speeds up lookups by email_id
    category: str
    importance: int
    summary: str
    actions: str = ""                   # stored as newline-separated string
    urls: str = ""                      # stored as newline-separated string
    score: int = 0
    rank: str = "low"
    classified_at: datetime = Field(default_factory=datetime.utcnow)


# ---------------------------------------------------------------------------
# Engine — the single connection to the SQLite file
# ---------------------------------------------------------------------------
# `connect_args={"check_same_thread": False}` is required for SQLite when
# used with async code or multiple threads — it relaxes SQLite's default
# single-thread restriction.
engine = create_engine(
    f"sqlite:///{settings.database_url}",
    connect_args={"check_same_thread": False},
)


def init_db() -> None:
    """Create all tables if they don't exist yet.

    Safe to call on every startup — SQLModel only creates tables that are
    missing, it never drops or modifies existing ones.
    """
    SQLModel.metadata.create_all(engine)


# ---------------------------------------------------------------------------
# Email CRUD
# ---------------------------------------------------------------------------

def save_email(record: EmailRecord) -> bool:
    """Insert email if it doesn't exist. Returns True if saved, False if skipped."""
    with Session(engine) as session:
        if session.get(EmailRecord, record.id):
            return False
        session.add(record)
        session.commit()
        return True


def get_all_emails(limit: int = 100) -> list[EmailRecord]:
    """Return emails ordered newest-first."""
    with Session(engine) as session:
        statement = (
            select(EmailRecord)
            .order_by(EmailRecord.received_at.desc())
            .limit(limit)
        )
        return session.exec(statement).all()


def get_unclassified_emails() -> list[EmailRecord]:
    """Return emails that have no classification record yet."""
    with Session(engine) as session:
        classified_ids = session.exec(
            select(ClassificationRecord.email_id)
        ).all()
        statement = select(EmailRecord).where(
            EmailRecord.id.notin_(classified_ids)
        )
        return session.exec(statement).all()


# ---------------------------------------------------------------------------
# Classification CRUD
# ---------------------------------------------------------------------------

def save_classification(record: ClassificationRecord) -> None:
    """Insert a new classification. One per email."""
    with Session(engine) as session:
        session.add(record)
        session.commit()


def get_classifications_by_category(category: str) -> list[ClassificationRecord]:
    """Return all classifications matching a category, highest score first."""
    with Session(engine) as session:
        statement = (
            select(ClassificationRecord)
            .where(ClassificationRecord.category == category)
            .order_by(ClassificationRecord.score.desc())
        )
        return session.exec(statement).all()


def get_all_classifications(limit: int = 100) -> list[ClassificationRecord]:
    """Return all classifications, highest score first."""
    with Session(engine) as session:
        statement = (
            select(ClassificationRecord)
            .order_by(ClassificationRecord.score.desc())
            .limit(limit)
        )
        return session.exec(statement).all()


# ---------------------------------------------------------------------------
# Embedding CRUD
# ---------------------------------------------------------------------------

def save_embedding(record: EmbeddingRecord) -> None:
    """Insert or replace an embedding for an email."""
    with Session(engine) as session:
        existing = session.get(EmbeddingRecord, record.email_id)
        if existing:
            existing.vector = record.vector
            existing.model = record.model
            session.add(existing)
        else:
            session.add(record)
        session.commit()


def get_all_embeddings() -> list[EmbeddingRecord]:
    """Return all stored embeddings."""
    with Session(engine) as session:
        return session.exec(select(EmbeddingRecord)).all()


def get_emails_without_embeddings() -> list[EmailRecord]:
    """Return emails that have been classified but not yet embedded."""
    with Session(engine) as session:
        embedded_ids = session.exec(
            select(EmbeddingRecord.email_id)
        ).all()
        statement = select(EmailRecord).where(
            EmailRecord.id.notin_(embedded_ids)
        )
        return session.exec(statement).all()
