"""Standing orders from words (2026-11-22; core/orderwords.py, memory/orders.py, core/orders.py).

``orders.propose`` keeps an order *pending*: nothing runs until the owner approves it at a
terminal (``vesper orders approve N``), where a dry run shows the one tool its words reach and
that it only reads. ``orders.list`` lists them; ``orders.stop`` stops one (starting one again is
typed, like approving). None of them runs an order.
"""

from typing import Any

from vesper.capabilities.errors import CapabilityError, PreconditionError

EXAMPLE = '"every weekday at 8am, is CI passing on eswaroy/vesper"'


def propose(asked: str = "") -> dict[str, Any]:
    from vesper.core import orderwords
    from vesper.memory import orders

    found = orderwords.propose_asked(asked)
    if found is None:
        raise PreconditionError(f"say when and what to ask, as you would ask me now: {EXAMPLE}")
    if "question" in found:
        raise PreconditionError(f"when, exactly? {found['question']}")
    try:
        with orders.OrderStore(key=orders.store_key()) as store:
            kept = store.add(found["request"], found["schedule"])
    except ValueError as error:
        raise CapabilityError(str(error)) from None
    command = f"vesper orders approve {kept.id}"
    said = (f'Standing order {kept.id} kept, not running yet: {kept.said}, "{kept.request}". '
            f"It runs only after you approve it at a terminal ({command}: I check then that it "
            "only reads), and only while vesper core runs.")  # fmt: skip
    return {"order_id": kept.id, "request": kept.request, "when": kept.said,
            "state": kept.state, "approve": command, "said": said}  # fmt: skip


def listed(asked: str = "") -> dict[str, Any]:
    from vesper.memory import orders

    store = orders.open_if_any(key=orders.store_key())
    found = []
    if store is not None:
        with store:
            found = store.listed()
    items = [f'{o.id}. {o.said}: "{o.request}" ({_state(o)})' for o in found]
    said = (f"{len(found)} standing order{'s' if len(found) != 1 else ''}." if found
            else f"No standing orders. Say one like {EXAMPLE}.")  # fmt: skip
    return {"orders": items, "count": len(found), "said": said}


def _state(order: Any) -> str:
    if order.state == "pending":
        return f"waiting for vesper orders approve {order.id}"
    if order.state == "paused":
        return f"paused: {order.why}" if order.why else "paused"
    return order.state


def stop(asked: str = "") -> dict[str, Any]:
    from vesper.core import orderwords
    from vesper.memory import orders

    number = orderwords.stop_asked(asked)
    if number is None:
        raise PreconditionError('say which: "stop standing order 2"')
    store = orders.open_if_any(key=orders.store_key())
    if store is None:
        raise PreconditionError("there are no standing orders")
    with store:
        order = store.get(number)
        if order is None or order.state == "stopped":
            raise PreconditionError(f"there is no running standing order {number}")
        store.set_state(number, "stopped", "stopped by you")
    return {"stopped": number,
            "said": f"Standing order {number} stopped. vesper orders resume {number} starts it "
                    "again (typed at a terminal)."}  # fmt: skip
