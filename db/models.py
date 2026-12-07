"""SQLAlchemy 2.0 ORM models (portable across SQLite locally and PostgreSQL in the cloud)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Holding(Base):
    __tablename__ = "holdings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16), unique=True, index=True, nullable=False)
    shares: Mapped[float] = mapped_column(Float, nullable=False)
    avg_cost: Mapped[float] = mapped_column(Float, nullable=False)
    sector: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    option_type: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    strike: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    expiry: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    contracts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class CashAccount(Base):
    __tablename__ = "cash_accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    label: Mapped[str] = mapped_column(String(80), unique=True, index=True, nullable=False)
    amount: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class WatchlistItem(Base):
    __tablename__ = "watchlist_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16), unique=True, index=True, nullable=False)
    reason: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class OptionsWatchlistItem(Base):
    __tablename__ = "options_watchlist"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16), unique=True, index=True, nullable=False)
    bias: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    max_risk: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    target_dte: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    notes: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value_json: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    mode: Mapped[str] = mapped_column(String(32), default="full_crew", nullable=False)
    provider: Mapped[str] = mapped_column(String(32), default="gemini", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="queued", index=True, nullable=False)
    current_step: Mapped[str] = mapped_column(String(120), default="Queued", nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_sec: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    est_cost_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    degraded_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    data_issues_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error: Mapped[str] = mapped_column(Text, default="", nullable=False)
    summary_md: Mapped[str] = mapped_column(Text, default="", nullable=False)
    tasks_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)

    reports: Mapped[list["RunReport"]] = relationship(back_populates="run", cascade="all, delete-orphan")
    checklist: Mapped[list["ChecklistItem"]] = relationship(back_populates="run", cascade="all, delete-orphan")


class RunReport(Base):
    __tablename__ = "run_reports"
    __table_args__ = (UniqueConstraint("run_id", "report_key", name="uq_run_report_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(64), ForeignKey("runs.id", ondelete="CASCADE"), index=True, nullable=False)
    report_key: Mapped[str] = mapped_column(String(40), nullable=False)
    markdown: Mapped[str] = mapped_column(Text, nullable=False)
    parsed_json: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_degraded: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    run: Mapped["Run"] = relationship(back_populates="reports")


class ChecklistItem(Base):
    __tablename__ = "checklist_items"
    __table_args__ = (UniqueConstraint("run_id", "item_index", name="uq_run_checklist_idx"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(64), ForeignKey("runs.id", ondelete="CASCADE"), index=True, nullable=False)
    item_index: Mapped[int] = mapped_column(Integer, nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    checked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    run: Mapped["Run"] = relationship(back_populates="checklist")


class TrackRecordRec(Base):
    __tablename__ = "track_record_recs"
    __table_args__ = (UniqueConstraint("date", "symbol", name="uq_tr_rec_date_sym"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    date: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    symbol: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    action: Mapped[str] = mapped_column(String(24), default="", nullable=False)
    action_text: Mapped[str] = mapped_column(String(100), default="", nullable=False)
    level_low: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    level_high: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    stop: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    conviction: Mapped[str] = mapped_column(String(8), default="", nullable=False)
    degraded: Mapped[str] = mapped_column(String(8), default="", nullable=False)


class TrackRecordScore(Base):
    __tablename__ = "track_record_scores"
    __table_args__ = (UniqueConstraint("date", "symbol", name="uq_tr_score_date_sym"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    date: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    symbol: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    quality: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    valuation: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    value_read: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    catalyst: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    diversification: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    total: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    verdict: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    degraded: Mapped[str] = mapped_column(String(8), default="", nullable=False)
