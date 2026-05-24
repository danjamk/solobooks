"""DB engine + session helpers."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlmodel import Session, create_engine

from .config import settings

_engine = create_engine(
    f"sqlite:///{settings.db_path}",
    echo=False,
    connect_args={"check_same_thread": False},
)


def engine():
    return _engine


@contextmanager
def session() -> Iterator[Session]:
    with Session(_engine) as s:
        yield s
