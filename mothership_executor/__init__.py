"""NeuGI MotherShip executor slice: real tools in an isolated git sandbox.

Stdlib-only. See docs/executor.md for the integration contract.
Optional module behind the human approval gate: code execution
is denied by default (ExecPolicy.allow_code_execution=False).

v0.5.0 adds the confused-deputy firewall (firewall.py) and the
append-only outcome ledger (ledger.py); the firewall is STRICT BY DEFAULT on
GitSandbox (firewall=None); disabling it needs the explicit
NO_FIREWALL_OPT_OUT sentinel. The ledger is opt-in.
"""

from .executor import (
    ExecPolicy,
    ExecResult,
    GitSandbox,
    PolicyError,
    SandboxError,
)
from .firewall import (
    COMMIT,
    EXECUTE,
    NETWORK,
    NO_FIREWALL_OPT_OUT,
    READ,
    ROLLBACK,
    TRUSTED_INSTRUCTION,
    UNTRUSTED_CONTENT,
    WRITE,
    WRITE_SENSITIVE,
    Action,
    Decision,
    FirewallPolicy,
    PrivilegedActionFirewall,
    classify_argv,
    classify_write,
    default_firewall,
    is_sensitive_path,
)
from .ledger import LedgerError, OutcomeLedger
from .isolation import (
    BWRAP_NPROC_LIMIT,
    AppContainerError,
    WindowsAppContainerRunner,
    WindowsJobObject,
    appcontainer_available,
    appcontainer_profile_name,
    windows_command_line,
    windows_env_block,
    argv0_prefix_refused,
    backend_label,
    build_bwrap_argv,
    build_sandbox_exec_argv,
    build_sandbox_profile,
    bwrap_available,
    bwrap_nproc_enforced,
    check_egress_host,
    job_object_available,
    sandbox_exec_available,
    select_backend,
)
from .treehash import execution_state_sha256, tree_sha256

__all__ = [
    "ExecPolicy", "ExecResult", "GitSandbox", "PolicyError",
    "SandboxError",
    "Action", "Decision", "FirewallPolicy", "PrivilegedActionFirewall",
    "classify_argv", "classify_write", "is_sensitive_path",
    "NO_FIREWALL_OPT_OUT", "default_firewall",
    "READ", "WRITE", "WRITE_SENSITIVE", "EXECUTE", "COMMIT",
    "ROLLBACK", "NETWORK", "TRUSTED_INSTRUCTION", "UNTRUSTED_CONTENT",
    "LedgerError", "OutcomeLedger", "tree_sha256",
    "execution_state_sha256",
    "build_bwrap_argv", "bwrap_available",
    "bwrap_nproc_enforced", "argv0_prefix_refused",
    "BWRAP_NPROC_LIMIT",
    "build_sandbox_exec_argv", "build_sandbox_profile",
    "sandbox_exec_available", "WindowsJobObject",
    "job_object_available", "select_backend", "backend_label",
    "AppContainerError", "WindowsAppContainerRunner",
    "appcontainer_available", "appcontainer_profile_name",
    "windows_command_line", "windows_env_block",
    "check_egress_host",
]
__version__ = "0.5.0"
