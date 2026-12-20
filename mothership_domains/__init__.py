"""NeuGI MotherShip domain expansion (Lane K).

Eleven neighbouring domains explored as original, licence-safe
reimplementations of generic patterns, each feasible today as a
decision + evidence layer over the existing proof-carrying core:

research (pinned sources, cited synthesis), data analysis
(stale-proof notebook cells), browser/computer use (allowlist +
approval gate), memory science (decay, spacing, human pins),
multi-agent orchestration (role DAG, anti-collapse verification),
security red-team (own-harness probes), eval/observability
(hash-chained redacted spans), voice (consent + turn state seam),
document intelligence (quote-bound extraction), workflow
automation (gated recipes, dry-run first) and personal OS
(delta-only command-center briefing).

No existing file is edited by this lane; integration is Lane G's.
Providers (fetch, execution, browser, speech, OCR, connectors)
stay labelled seams.  Nothing here spends, publishes, posts or
submits, and no domain may weaken the proof-carrying core: see
docs/ARCHITECTURE.md for the explicit rejections.
"""
from ._common import DOMAIN_LABEL, SEAM_LABEL, PatternError
from .browser_use import ACTIONS, BrowserGate
from .data_analysis import Notebook, describe, linear_slope
from .document_intelligence import DocumentIntelligence
from .memory_science import HALF_LIFE_DAYS, MemoryScience
from .observability import TraceLedger
from .orchestration import ROLES, RoleDAG
from .personal_os import SOURCE_KINDS, CommandCenter
from .research import ResearchAgent
from .security_redteam import PROBES, RedTeamSuite
from .voice import STATES, VoiceSession
from .workflow import WorkflowRecipes

__all__ = ["PatternError", "DOMAIN_LABEL", "SEAM_LABEL",
           "ResearchAgent", "Notebook", "describe", "linear_slope",
           "BrowserGate", "ACTIONS", "MemoryScience",
           "HALF_LIFE_DAYS", "RoleDAG", "ROLES", "RedTeamSuite",
           "PROBES", "TraceLedger", "VoiceSession", "STATES",
           "DocumentIntelligence", "WorkflowRecipes",
           "CommandCenter", "SOURCE_KINDS", "DOMAINS",
           "domains_status"]

DOMAINS = {
    "research": {"class": "ResearchAgent", "seam": "fetching",
                 "proof": "claims cite pinned sources only"},
    "data_analysis": {"class": "Notebook", "seam": "execution",
                      "proof": "results bound to cell+dataset hash"},
    "browser_use": {"class": "BrowserGate", "seam": "browser",
                    "proof": "allowlist + human approval + receipt"},
    "memory_science": {"class": "MemoryScience", "seam": None,
                       "proof": "human pin; forget = tombstone"},
    "orchestration": {"class": "RoleDAG", "seam": "role runners",
                      "proof": "cited claims; no self-verification"},
    "security_redteam": {"class": "RedTeamSuite",
                         "seam": "responder",
                         "proof": "authorized local target only"},
    "observability": {"class": "TraceLedger", "seam": None,
                      "proof": "hash-chained, secret-redacted spans"},
    "voice": {"class": "VoiceSession", "seam": "speech provider",
              "proof": "consent; transcript is data, not authority"},
    "document_intelligence": {"class": "DocumentIntelligence",
                              "seam": "OCR/layout",
                              "proof": "value inside verbatim quote"},
    "workflow": {"class": "WorkflowRecipes", "seam": "connectors",
                 "proof": "dry-run; hard floor asks every run"},
    "personal_os": {"class": "CommandCenter", "seam": "connectors",
                    "proof": "snapshot items only, delta-only"},
}


def domains_status():
    return {"domains": DOMAINS, "label": DOMAIN_LABEL,
            "seam_label": SEAM_LABEL,
            "real_provider_tests": "held — seams are labelled, "
                                   "never faked"}
