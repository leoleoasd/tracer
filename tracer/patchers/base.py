"""Base class shared by every HTTP-library patcher.

Each patcher targets one library family. ``available()`` checks whether the
library is *installed* without importing it (so we never drag in heavy deps the
app does not use); ``patch()`` imports and monkeypatches it, recording originals
so ``unpatch()`` can cleanly restore them.
"""

from __future__ import annotations

import importlib
import importlib.util
from types import ModuleType

__all__ = ["BasePatcher"]


class BasePatcher:
    #: Human-readable name, also used to select patchers in ``install(modules=...)``.
    name: str = ""
    #: Candidate top-level module names this patcher targets.
    modules: tuple[str, ...] = ()

    def available(self) -> bool:
        """True if at least one target module is installed (no import)."""
        for mod in self.modules:
            try:
                if importlib.util.find_spec(mod) is not None:
                    return True
            except (ImportError, ValueError):
                continue
        return False

    def patch(self) -> list[str]:
        """Apply monkeypatches; return labels describing what was patched."""
        raise NotImplementedError

    def unpatch(self) -> None:
        """Restore the original functions."""
        raise NotImplementedError

    @staticmethod
    def _import(name: str) -> ModuleType | None:
        try:
            return importlib.import_module(name)
        except ImportError:
            return None
