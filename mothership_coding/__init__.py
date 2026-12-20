"""NeuGI MotherShip coding harness lane (Lane I).

License-safe pattern absorption from Claude Code, Codex, Gemini
CLI, Cursor, Aider, OpenHands, SWE-agent, Cline, Continue,
smolagents, Hermes and FREEHAND — ideas reimplemented in original
stdlib Python, no copied code. See docs/ARCHITECTURE.md for the
per-harness map, what was taken, what was deliberately rejected,
and the honest gaps. Approval/proof gates and fail-closed posture
are inherited, never weakened: hash-bound human approvals,
command labels instead of shell, seams that admit unavailability.
"""
from ._common import CodingError
from .patch import PatchSet, create_file, delete_file, replace_exact
from .diagnostics import (DiagnosticsGate, NullProvider, SyntaxProvider,
                          introduced_diagnostics,
                          normalize_lsp_diagnostics)
from .loop import CommandTable, TestLintLoop
from .repomap import build_repo_map
from .checkpoint import ShadowCheckpoints
from .agents import Specialist, SpecialistRegistry
from .review import review_diff
from .terminal import TerminalSession, classify_argv
from .browser_seam import DevToolsSeam, validate_snapshot
from .debug import DebugSession
from .refactor import plan_rename
from .benchmark import BenchTask, run_head_to_head

__all__ = [
    "CodingError", "PatchSet", "replace_exact", "create_file",
    "delete_file", "DiagnosticsGate", "NullProvider", "SyntaxProvider",
    "introduced_diagnostics", "normalize_lsp_diagnostics",
    "CommandTable", "TestLintLoop", "build_repo_map",
    "ShadowCheckpoints", "Specialist", "SpecialistRegistry",
    "review_diff", "TerminalSession", "classify_argv", "DevToolsSeam",
    "validate_snapshot", "DebugSession", "plan_rename", "BenchTask",
    "run_head_to_head",
]
