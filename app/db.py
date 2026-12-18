import os
from datetime import datetime, timezone
from sqlalchemy import create_engine, ForeignKey, String, Integer, Float, Boolean, DateTime, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

# SQLite by default; set DATABASE_URL=postgresql://user:pass@host/db for PostgreSQL
URL = os.getenv("DATABASE_URL", "sqlite:///shelfsense.db")
engine = create_engine(URL, connect_args={"check_same_thread": False} if URL.startswith("sqlite") else {})
SessionLocal = sessionmaker(engine, expire_on_commit=False)

def now():  # naive UTC
    return datetime.now(timezone.utc).replace(tzinfo=None)

class Base(DeclarativeBase): pass

class Shelf(Base):
    __tablename__ = "shelves"
    id: Mapped[int] = mapped_column(primary_key=True)
    aisle: Mapped[int] = mapped_column(Integer)
    category: Mapped[str] = mapped_column(String(50))
    code: Mapped[str] = mapped_column(String(10))
    product: Mapped[str] = mapped_column(String(100))
    total_facings: Mapped[int] = mapped_column(Integer, default=12)   # Stock check: facings per row
    rows: Mapped[int] = mapped_column(Integer, default=1)              # shelf boards (top to bottom)
    sections: Mapped[int] = mapped_column(Integer, default=1)          # planogram slots per row (left to right)
    planogram: Mapped[str] = mapped_column(Text, default="[]")         # JSON rows x sections of item keys ("" = any item)
    facings_per_slot: Mapped[int] = mapped_column(Integer, default=0)  # 0 = estimate from item width

class Scan(Base):
    __tablename__ = "scans"
    id: Mapped[int] = mapped_column(primary_key=True)
    shelf_id: Mapped[int] = mapped_column(ForeignKey("shelves.id"), index=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)
    occupied: Mapped[int] = mapped_column(Integer)
    total: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10))      # in_stock | low | empty
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    image_path: Mapped[str | None] = mapped_column(String(300), nullable=True)
    zones: Mapped[str] = mapped_column(Text, default="[]")  # JSON per-facing results

class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[int] = mapped_column(primary_key=True)
    shelf_id: Mapped[int] = mapped_column(ForeignKey("shelves.id"), index=True)
    scan_id: Mapped[int | None] = mapped_column(ForeignKey("scans.id"), nullable=True)
    kind: Mapped[str] = mapped_column(String(10))        # empty | low | misplaced
    severity: Mapped[str] = mapped_column(String(10))    # critical | high | medium
    message: Mapped[str] = mapped_column(String(200))
    ts: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)
    resolved: Mapped[bool] = mapped_column(Boolean, default=False)

class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[str] = mapped_column(Text)

NEW_SHELF_COLUMNS = {"rows": "INTEGER DEFAULT 1", "sections": "INTEGER DEFAULT 1",
                     "planogram": "TEXT DEFAULT '[]'", "facings_per_slot": "INTEGER DEFAULT 0"}

def migrate():
    """Add columns that older databases don't have (create_all only creates missing tables)."""
    from sqlalchemy import inspect, text
    Base.metadata.create_all(engine)
    have = {c["name"] for c in inspect(engine).get_columns("shelves")}
    with engine.begin() as con:
        for col, ddl in NEW_SHELF_COLUMNS.items():
            if col not in have:
                con.execute(text(f"ALTER TABLE shelves ADD COLUMN {col} {ddl}"))
