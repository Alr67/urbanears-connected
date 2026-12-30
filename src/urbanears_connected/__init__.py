"""Control and diagnose Urbanears Baggen and Stammen "Connected" speakers."""

from .client import Speaker, SpeakerError
from .diagnostics import diagnose
from .discovery import FoundSpeaker, discover, find_speaker

__version__ = "0.1.0"
__all__ = ["FoundSpeaker", "Speaker", "SpeakerError", "diagnose", "discover", "find_speaker"]
