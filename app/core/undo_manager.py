"""Snapshot-based Undo/Redo stack for editable project and pipeline settings."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any, Callable, List, Optional


@dataclass
class UndoEntry:
    label: str
    state: Any


class UndoManager:
    """Tracks immutable snapshots of project pipeline settings for Undo/Redo."""

    def __init__(self, max_depth: int = 50) -> None:
        self._max_depth = max_depth
        self._undo_stack: List[UndoEntry] = []
        self._redo_stack: List[UndoEntry] = []
        self._current: Optional[UndoEntry] = None
        self._listeners: List[Callable[[], None]] = []

    def add_listener(self, cb: Callable[[], None]) -> None:
        if cb not in self._listeners:
            self._listeners.append(cb)

    def _notify(self) -> None:
        for cb in self._listeners:
            try:
                cb()
            except Exception:
                pass

    def reset(self, initial_state: Any, label: str = "Initial State") -> None:
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._current = UndoEntry(label=label, state=copy.deepcopy(initial_state))
        self._notify()

    def push(self, new_state: Any, label: str = "Edit Setting") -> None:
        snapshot = copy.deepcopy(new_state)
        if self._current is not None:
            if self._current.state == snapshot:
                return
            self._undo_stack.append(self._current)
            if len(self._undo_stack) > self._max_depth:
                self._undo_stack.pop(0)
        self._current = UndoEntry(label=label, state=snapshot)
        self._redo_stack.clear()
        self._notify()

    @property
    def can_undo(self) -> bool:
        return len(self._undo_stack) > 0

    @property
    def can_redo(self) -> bool:
        return len(self._redo_stack) > 0

    @property
    def undo_label(self) -> str:
        return self._current.label if self.can_undo and self._current else ""

    @property
    def redo_label(self) -> str:
        return self._redo_stack[-1].label if self.can_redo else ""

    def undo(self) -> Optional[Any]:
        if not self.can_undo:
            return None
        if self._current is not None:
            self._redo_stack.append(self._current)
        self._current = self._undo_stack.pop()
        self._notify()
        return copy.deepcopy(self._current.state)

    def redo(self) -> Optional[Any]:
        if not self.can_redo:
            return None
        if self._current is not None:
            self._undo_stack.append(self._current)
        self._current = self._redo_stack.pop()
        self._notify()
        return copy.deepcopy(self._current.state)
