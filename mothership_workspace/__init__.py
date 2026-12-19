"""MotherShip workspace editor stage (loopback, confined).

Editor file access, allowlisted terminal, Python LSP with
cross-file definition/references/diagnostics inside the
confined root, a minimal approval-gated DAP debugger, and
breakpoint snapshots. This is a local web workspace, not a
native IDE: no desktop shell, no general editor engine.

Exports are lazy (PEP 562) so ``python3 -m
mothership_workspace.lsp`` / ``.dap`` do not trip runpy's
"found in sys.modules" RuntimeWarning from an eager package
import of the very submodule being executed.
"""
import importlib

_EXPORTS = {
    "ConfinedWorkspace": ".confined_fs",
    "WorkspaceError": ".confined_fs",
    "DebugAdapter": ".dap",
    "BreakpointSnapshot": ".debugger",
    "debugger_status": ".debugger",
    "PythonLanguageServer": ".lsp",
    "WorkspaceTerminal": ".terminal",
}
# debugger_status is ``status`` in its module.
_ALIASES = {"debugger_status": "status"}

__all__ = sorted(_EXPORTS)


def __getattr__(name):
    module_name = _EXPORTS.get(name)
    if module_name is None:
        raise AttributeError(
            f"module {__name__!r} has no attribute {name!r}")
    module = importlib.import_module(module_name, __name__)
    return getattr(module, _ALIASES.get(name, name))


def __dir__():
    return sorted(list(globals()) + list(_EXPORTS))
