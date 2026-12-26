"""Whose ear joe hears a recording's notes by: its own, or Basic Pitch's.

`JOE_EAR` names the one it listens by when it is not said, joe's unless set.
"""

import os

JOE, BASIC_PITCH = "joe", "basic-pitch"
EARS = (JOE, BASIC_PITCH)


def usual() -> str:
    """The ear joe listens by when it is not said: its own, too, for a
    setting that names none, which `problems` says."""
    named = os.environ.get("JOE_EAR") or JOE
    return named if named in EARS else JOE


def problems() -> list[str]:
    """What is wrong with the setting, in a sentence, if anything is."""
    named = os.environ.get("JOE_EAR") or JOE
    return [] if named in EARS else [f"JOE_EAR={named!r} is not one of {', '.join(EARS)}"]
