"""Stable high-priority-first scheduling for translation requests."""

from collections import deque
from typing import Any, AbstractSet


def pop_next_translation_request(
    request_queue: deque,
    high_priority_path_keys: AbstractSet[str],
) -> dict[str, Any] | None:
    """Pop the oldest high-priority request, otherwise the oldest queued request.

    The queue is mutated in place. FIFO order is preserved within both priority
    classes, and a currently running request is never pre-empted.
    """
    if not request_queue:
        return None

    high_priority_index = next(
        (
            index
            for index, request in enumerate(request_queue)
            if request.get("path_key") in high_priority_path_keys
        ),
        None,
    )
    if high_priority_index is None:
        return request_queue.popleft()

    request_queue.rotate(-high_priority_index)
    selected = request_queue.popleft()
    request_queue.rotate(high_priority_index)
    return selected
