from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field


class Category(str, Enum):
    """The four categories an email can be classified into."""
    ACTIONABLE = "actionable"
    IMPORTANT = "important"
    INVITATION = "invitation"
    INFO_ONLY = "info_only"


class Importance(int, Enum):
    """Numeric importance levels — used for sorting and display."""
    LOW = 1
    MEDIUM = 2
    HIGH = 3
    URGENT = 4


class Email(BaseModel):
    """Raw email as fetched from the Graph API.

    This is the input side of the pipeline — data comes in this shape
    from the connector and gets written to SQLite as-is.
    """
    id: str
    sender: str
    subject: str
    body: str                        # raw HTML from Graph API
    received_at: datetime
    is_read: bool = False
    conversation_id: str = ""        # Graph API thread grouping key


class EmailClassification(BaseModel):
    """Classification result produced by the classifier pipeline.

    One of these is created per Email after the classify workflow runs.
    Stored alongside the email in SQLite.
    """
    email_id: str                    # foreign key — links back to Email.id
    category: Category
    importance: Importance
    summary: str                     # 1-2 sentence AI-generated summary
    actions: list[str] = Field(default_factory=list)   # e.g. ["Review PR #42"]
    urls: list[str] = Field(default_factory=list)      # extracted links
    score: int = 0                   # ranking engine output (0–100+)
    rank: str = "low"                # "urgent" | "high" | "medium" | "low"
    classified_at: datetime = Field(default_factory=datetime.utcnow)
