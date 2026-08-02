"""Conversation Manager: single entry point for every request, regardless of interface (CLI today; voice/desktop/web/mobile later)."""

from conversation.manager import ConversationManager, conversation_manager

__all__ = ["ConversationManager", "conversation_manager"]
