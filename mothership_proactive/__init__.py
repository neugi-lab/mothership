"""NeuGI MotherShip proactive engine (Lane J).

The machinery under the surfaces: heartbeat delta-only, cron +
hook registries, follow-through that prepares checked options
before asking, tap decisions, background handoff queue + status,
goals/tracking scan, anti-spam notifications, scheduled gated
self-evolution, budgeted curiosity, file/board change watches and
delta-only periodic digests.

Composes the existing proof-carrying v0.5.0 stores and the
organism evolution gate seam; edits none of them. Scoped
always-approve with the hard floor intact: spending, public and
irreversible actions always ask. This package itself has no
network and no spending/publish/post/submit: the app server
runs the daemon timer (born OFF, opt-in ``proactive_daemon``
setting, stopped by the organism kill switch) and library
hosts may call ``tick()`` on their own clock.
"""
from ._common import ENGINE_LABEL, SEAM_LABEL, PatternError
from .curiosity_queue import CuriosityQueue
from .digest import DigestBuilder
from .engine import ProactiveEngine, proactive_status
from .evolution_sched import EvolutionScheduler
from .followthrough import ANTICIPATION_RULES, FollowThrough
from .goals_tracking import GoalsEngine
from .handoff_engine import HandoffEngine
from .hooks import EVENT_KINDS, BoardWatch, FileWatch, HookRegistry
from .notifications import NotificationGate
from .permissions import PermissionGate

__all__ = ["ProactiveEngine", "proactive_status", "PatternError",
           "ENGINE_LABEL", "SEAM_LABEL", "PermissionGate",
           "NotificationGate", "HookRegistry", "FileWatch",
           "BoardWatch", "EVENT_KINDS", "FollowThrough",
           "ANTICIPATION_RULES", "GoalsEngine", "HandoffEngine",
           "EvolutionScheduler", "CuriosityQueue", "DigestBuilder"]
