"""
Import MediaPipe without its audio stack.

`import mediapipe` also imports MediaPipe's audio tasks, which import
`sounddevice` and initialise PortAudio. GazeGuard never uses audio, and on
systems without a reachable audio server PortAudio fails to initialise and the
whole import crashes. A stub `sounddevice` module avoids touching the audio
system at all (lighter, and nothing audio-related is ever opened).

Usage:  from core.mp_compat import mp, mp_python, vision
"""

import sys
import types

if "sounddevice" not in sys.modules:
    sys.modules["sounddevice"] = types.ModuleType("sounddevice")  # audio is never used

import mediapipe as mp  # noqa: E402
from mediapipe.tasks import python as mp_python  # noqa: E402
from mediapipe.tasks.python import vision  # noqa: E402

__all__ = ["mp", "mp_python", "vision"]
