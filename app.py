"""Requirements, Sprints & Tests Tracker — CENG413 Group 34."""
from __future__ import annotations

import os
from typing import Optional

from flask import Flask, jsonify, render_template
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase


def get_database_url() -> str:
    """Return normalized PostgreSQL URL from DATABASE_URL, or local SQLite fallback."""
    raw = os.environ.get("DATABASE_URL", "").strip()
    if not raw:
        return "sqlite:///./app.db"
    if raw.startswith("postgres://"):
        return "postgresql+psycopg://" + raw[len("postgres://") :]
    if raw.startswith("postgresql://"):
        return "postgresql+psycopg://" + raw[len("postgresql://") :]
    return raw


class Base(DeclarativeBase):
    pass


def create_app(database_url: Optional[str] = None) -> Flask:
    flask_app = Flask(__name__)
    db_url = database_url or get_database_url()
    connect_args = {"check_same_thread": False} if db_url.startswith("sqlite") else {}
    engine = create_engine(db_url, pool_pre_ping=True, connect_args=connect_args)
    Base.metadata.create_all(engine)
    flask_app.extensions["engine"] = engine

    @flask_app.get("/healthz")
    def healthz():
        return jsonify(status="ok"), 200

    @flask_app.get("/readyz")
    def readyz():
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return jsonify(status="ready", database="ok"), 200
        except SQLAlchemyError:
            return jsonify(status="not_ready"), 503

    @flask_app.get("/")
    def home():
        return render_template("index.html")

    return flask_app


app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    app.run(host="127.0.0.1", port=port)
