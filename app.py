"""Requirements, Sprints & Tests Tracker — CENG413 Group 34."""
from __future__ import annotations

import os
from typing import Optional

from flask import Flask, jsonify, redirect, render_template, request, url_for
from sqlalchemy import Boolean, Integer, String, Text, create_engine, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column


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


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    archived: Mapped[bool] = mapped_column(Boolean, default=False)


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
        show_archived = request.args.get("show_archived", "0") == "1"
        with Session(engine) as db:
            stmt = select(Project).order_by(Project.archived, Project.id)
            if not show_archived:
                stmt = stmt.where(Project.archived.is_(False))
            projects = list(db.scalars(stmt).all())
            return render_template("index.html", projects=projects, show_archived=show_archived)

    # FR-01: Create Project
    @flask_app.post("/projects")
    def create_project():
        name = (request.form.get("name") or "").strip()
        description = (request.form.get("description") or "").strip()
        if name:
            with Session(engine) as db:
                db.add(Project(name=name, description=description))
                db.commit()
        return redirect(url_for("home"))

    # FR-02: Edit Project
    @flask_app.post("/projects/<int:project_id>/edit")
    def edit_project(project_id: int):
        name = (request.form.get("name") or "").strip()
        description = (request.form.get("description") or "").strip()
        if name:
            with Session(engine) as db:
                project = db.get(Project, project_id)
                if project is not None:
                    project.name = name
                    project.description = description
                    db.commit()
        return redirect(url_for("home"))

    # FR-03: Archive / Restore Project
    @flask_app.post("/projects/<int:project_id>/archive")
    def archive_project(project_id: int):
        with Session(engine) as db:
            project = db.get(Project, project_id)
            if project is not None:
                project.archived = not project.archived
                db.commit()
        show_archived = request.form.get("show_archived", "0")
        return redirect(url_for("home", show_archived=show_archived))

    return flask_app


app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    app.run(host="127.0.0.1", port=port)
