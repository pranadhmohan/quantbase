"""SQLite database through SQLAlchemy."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from sqlalchemy import JSON, ForeignKey, UniqueConstraint, create_engine
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

DB_PATH = Path("data/quantbase.db")


class Base(DeclarativeBase):
    pass


class Company(Base):
    __tablename__ = "companies"
    ticker: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    sector: Mapped[str]


class Event(Base):
    """One earnings report and what the stock did next. Missing stays NULL."""

    __tablename__ = "events"
    __table_args__ = (UniqueConstraint("ticker", "report_date"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    ticker: Mapped[str] = mapped_column(ForeignKey("companies.ticker"), index=True)
    report_date: Mapped[str]
    reported_at: Mapped[datetime]  # New York time
    timing: Mapped[str]
    eps_estimate: Mapped[float]
    eps_actual: Mapped[float]
    surprise_pct: Mapped[float | None]
    result: Mapped[str]  # beat / miss / met
    sec_gap_days: Mapped[int | None]  # SEC filing date minus report date
    gap: Mapped[float | None]
    raw_1: Mapped[float | None]
    raw_3: Mapped[float | None]
    raw_7: Mapped[float | None]
    raw_30: Mapped[float | None]
    mkt_1: Mapped[float | None]  # mkt_* = compared with SPY
    mkt_3: Mapped[float | None]
    mkt_7: Mapped[float | None]
    mkt_30: Mapped[float | None]
    volume_peak_on_day1: Mapped[bool | None]
    path: Mapped[list] = mapped_column(JSON)


class RevenueGrowth(Base):
    """Revenue for the quarter each report covered, from SEC filings. Actuals, not estimates."""

    __tablename__ = "revenue_growth"
    __table_args__ = (UniqueConstraint("ticker", "report_date"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    ticker: Mapped[str] = mapped_column(index=True)
    report_date: Mapped[str]
    quarter_end: Mapped[str]
    tag: Mapped[str]  # the SEC label used for both figures
    how: Mapped[str]  # "reported", or "Q4 from annual"
    revenue: Mapped[float]
    revenue_prior: Mapped[float]  # same quarter a year earlier, from the same filing
    growth: Mapped[float]
    growth_prev: Mapped[float | None]  # previous quarter's growth, same tag


def open_db(path: Path | str = DB_PATH):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    return engine


def upsert(engine, model, rows: list[dict], keys: list[str]) -> None:
    """Insert or update, so running the build twice never makes duplicates."""
    with Session(engine) as s:
        for k in range(0, len(rows), 500):
            stmt = insert(model).values(rows[k : k + 500])
            changes = {c: stmt.excluded[c] for c in rows[0] if c not in keys}
            s.execute(stmt.on_conflict_do_update(index_elements=keys, set_=changes))
        s.commit()
