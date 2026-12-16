"""Grok Build viewer identity verification for hosted HTTP interfaces."""

from community_scout.auth.cursor_identity import Identity, get_identity, require_identity

__all__ = ["Identity", "get_identity", "require_identity"]
