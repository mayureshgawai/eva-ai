from enum import Enum


class PermissionLevel(str, Enum):
    """Granularity of trust the assistant is allowed to operate under.

    Enforcement (the actual gate that reads this) lands with the
    Permissions module in a later phase; Phase 1 only needs the vocabulary
    so config and the database schema can reference it.
    """

    READ_ONLY = "read_only"
    ASK_BEFORE_WRITE = "ask_before_write"
    TRUSTED_AUTOMATION = "trusted_automation"
