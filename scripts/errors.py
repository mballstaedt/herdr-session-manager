"""Exceptions shared by the engine and its Herdr clients (one class each, whichever module raises)."""
from __future__ import annotations

from typing import Any


class HerdrError(RuntimeError):
    def __init__(self, msg: str, payload: Any = None):
        super().__init__(msg)
        self.payload = payload


class NoContext(RuntimeError):
    pass
