"""v0.5.7 personal-agent product patterns (Lane H).

Feed, ideas, living spaces, voice seam, paired devices, wallet
gate, option cards, reactions, side chats, background handoffs,
scheduled proactivity, avatar/persona, file library and memory
search with provenance. Patterns only, original implementations;
permission-first + proof-carrying gates unchanged; every seam
with no real provider is labelled, never faked.
"""
from ._common import DEMO_LABEL, PatternError
from .cards import OptionCards, ReactionStore
from .devices import DeviceRegistry
from .feed import FeedStore
from .ideas import IdeaStore
from .library import FileLibrary
from .memory_search import MemoryIndex
from .persona import PersonaStore
from .seams import (BackgroundQueue, Proactivity, SideChats,
                    pattern_status)
from .spaces import SpaceRegistry
from .voice import NoProvider, VoiceStore
from .wallet import WalletGate

__all__ = ["DEMO_LABEL", "PatternError", "FeedStore", "IdeaStore",
           "SpaceRegistry", "VoiceStore", "NoProvider",
           "DeviceRegistry", "WalletGate", "OptionCards",
           "ReactionStore", "SideChats", "BackgroundQueue",
           "Proactivity", "pattern_status", "PersonaStore",
           "FileLibrary", "MemoryIndex"]
