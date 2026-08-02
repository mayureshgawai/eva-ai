from events.event_bus import EventBus
from events.event_types import EventType
from events.schemas import Event


async def test_subscriber_receives_only_matching_event_type() -> None:
    bus = EventBus()
    received: list[Event] = []

    async def handler(event: Event) -> None:
        received.append(event)

    bus.subscribe(EventType.TASK_CREATED, handler)
    await bus.publish(Event(event_type=EventType.TASK_CREATED, payload={"task_id": "1"}))
    await bus.publish(Event(event_type=EventType.TASK_COMPLETED, payload={"task_id": "1"}))

    assert len(received) == 1
    assert received[0].payload["task_id"] == "1"


async def test_global_subscriber_receives_every_event() -> None:
    bus = EventBus()
    received: list[Event] = []

    async def handler(event: Event) -> None:
        received.append(event)

    bus.subscribe_all(handler)
    await bus.publish(Event(event_type=EventType.TASK_CREATED))
    await bus.publish(Event(event_type=EventType.ERROR_OCCURRED))

    assert len(received) == 2


async def test_failing_handler_does_not_break_other_subscribers() -> None:
    bus = EventBus()
    received: list[Event] = []

    async def failing_handler(event: Event) -> None:
        raise RuntimeError("boom")

    async def ok_handler(event: Event) -> None:
        received.append(event)

    bus.subscribe(EventType.TASK_CREATED, failing_handler)
    bus.subscribe(EventType.TASK_CREATED, ok_handler)
    await bus.publish(Event(event_type=EventType.TASK_CREATED))

    assert len(received) == 1


async def test_unsubscribe_stops_delivery() -> None:
    bus = EventBus()
    received: list[Event] = []

    async def handler(event: Event) -> None:
        received.append(event)

    bus.subscribe(EventType.TASK_CREATED, handler)
    bus.unsubscribe(EventType.TASK_CREATED, handler)
    await bus.publish(Event(event_type=EventType.TASK_CREATED))

    assert received == []
