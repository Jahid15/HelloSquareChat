"""Knowledge-base tables: policy sections, products (with variants) and uploaded media."""
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from ..models import now


class KbSection(Base):
    __tablename__ = "kb_sections"
    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    review: Mapped[dict] = mapped_column(JSON, default=dict)      # last AI advisor review
    answers: Mapped[list] = mapped_column(JSON, default=list)     # owner's answers to advisor / question-bank questions
    dismissed: Mapped[list] = mapped_column(JSON, default=list)   # finding titles the owner dismissed
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class KbProduct(Base):
    __tablename__ = "kb_products"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, index=True)  # e.g. HS-FN04; variant SKUs start with it
    data: Mapped[dict] = mapped_column(JSON, default=dict)  # fields + options + variants (see schema.PRODUCT_FIELDS)
    review: Mapped[dict] = mapped_column(JSON, default=dict)
    answers: Mapped[list] = mapped_column(JSON, default=list)
    dismissed: Mapped[list] = mapped_column(JSON, default=list)
    sort: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class KbMedia(Base):
    __tablename__ = "kb_media"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("kb_products.id"), index=True)
    variant_id: Mapped[str | None] = mapped_column(String(40))   # None = applies to every variant
    section_key: Mapped[str | None] = mapped_column(String(40))  # documents attached to a policy section
    kind: Mapped[str] = mapped_column(String(10))               # image | video | audio | document
    original_name: Mapped[str] = mapped_column(String(255))
    path: Mapped[str] = mapped_column(String(400))              # relative to DATA_DIR
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    size: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued|processing|ready|needs_attention|error
    stage: Mapped[str | None] = mapped_column(String(60))       # current processing step, for the UI
    label: Mapped[str | None] = mapped_column(String(60))       # front, back, in-hand, packaging, demo...
    caption: Mapped[str | None] = mapped_column(Text)
    checks: Mapped[dict] = mapped_column(JSON, default=dict)    # quality, AI check, warnings
    transcript: Mapped[str | None] = mapped_column(Text)        # raw speech-to-text / extracted document text
    transcript_clean: Mapped[str | None] = mapped_column(Text)  # cleaned text used for embedding
    frames: Mapped[list] = mapped_column(JSON, default=list)    # extracted video frames (relative paths)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class KbMeta(Base):
    """Small key-value store: catalog version (bumped on every edit), last index build status."""
    __tablename__ = "kb_meta"
    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, default=dict)
