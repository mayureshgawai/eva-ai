from enum import Enum


class EventType(str, Enum):
    TASK_CREATED = "task_created"
    TOOL_REQUESTED = "tool_requested"
    TOOL_COMPLETED = "tool_completed"
    MEMORY_UPDATED = "memory_updated"
    PERMISSION_REQUESTED = "permission_requested"
    TASK_FINISHED = "task_finished"
    ERROR_OCCURRED = "error_occurred"
