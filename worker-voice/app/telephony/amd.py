from __future__ import annotations

import re
import structlog
from typing import Any

logger = structlog.get_logger(__name__)

# Typical phrases emitted by IVRs and voicemail greetings
VOICEMAIL_INDICATOR_PATTERNS = [
    r"leave (a|your) message",
    r"after the (tone|beep)",
    r"at the (tone|beep)",
    r"not available (to take|right now)",
    r"please record your message",
    r"cannot take your call",
    r"voice\s?mail",
    r"answering machine",
    r"mailbox is full",
    r"forwarded to an automated voice",
    r"press \d to",
]

COMPILED_VM_PATTERNS = [re.compile(p, re.IGNORECASE) for p in VOICEMAIL_INDICATOR_PATTERNS]


class AnsweringMachineDetector:
    """Classifies live human greeting vs automated voicemail system during call setup."""

    def __init__(
        self,
        *,
        enabled: bool = True,
        max_evaluation_seconds: float = 3.5,
        voicemail_message: str | None = None,
    ) -> None:
        self.enabled = enabled
        self.max_evaluation_seconds = max_evaluation_seconds
        self.voicemail_message = voicemail_message
        self._evaluated = False
        self._is_machine = False
        self._accumulated_transcript = ""

    @property
    def is_evaluated(self) -> bool:
        return self._evaluated

    @property
    def is_machine(self) -> bool:
        return self._is_machine

    def evaluate_transcript(self, text: str, duration_sec: float = 0.0) -> bool:
        """Evaluate an initial customer utterance.
        
        Returns True if a definitive determination (machine or human) has been reached.
        """
        if not self.enabled or self._evaluated:
            return True

        self._accumulated_transcript += " " + text.strip().lower()
        full_text = self._accumulated_transcript.strip()

        # Check keyword patterns
        for pattern in COMPILED_VM_PATTERNS:
            if pattern.search(full_text):
                logger.info("amd.classified_machine", reason="keyword_match", match=pattern.pattern)
                self._is_machine = True
                self._evaluated = True
                return True

        # Unusually long continuous preamble without pause (> 25 words or > 3.5s)
        word_count = len(full_text.split())
        if word_count > 25 or duration_sec > 3.5:
            logger.info("amd.classified_machine", reason="long_continuous_preamble", words=word_count)
            self._is_machine = True
            self._evaluated = True
            return True

        return False

    def mark_human(self) -> None:
        """Mark as human when a brief greeting is followed by expected silence."""
        if not self._evaluated:
            self._is_machine = False
            self._evaluated = True
            logger.info("amd.classified_human", transcript=self._accumulated_transcript.strip())
