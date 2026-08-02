from enum import Enum


class EventType(str, Enum):
    CONVERSATION_STARTED = "conversation_started"
    TASK_CREATED = "task_created"
    PLAN_CREATED = "plan_created"
    TOOL_REQUESTED = "tool_requested"
    TOOL_COMPLETED = "tool_completed"
    PERMISSION_REQUESTED = "permission_requested"
    MEMORY_UPDATED = "memory_updated"
    TASK_COMPLETED = "task_completed"
    TASK_FAILED = "task_failed"
    ERROR_OCCURRED = "error_occurred"
