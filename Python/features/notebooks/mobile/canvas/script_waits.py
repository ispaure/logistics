"""Bounded waits on native WebView JavaScript completions and their boolean results."""

import asyncio


class NotebookResponseTimeout(TimeoutError):
    """Only a response-only JavaScript wait exceeded its deadline."""


def input_true(value):
    # Pinned Rubicon maps NSNumber BOOL encoded as char to Python int0/int1.
    return value is True or type(value) is int and value == 1


def _consume_input_result(future):
    try:
        future.result()
    except BaseException:
        pass


async def bounded_input_result(awaitable, timeout):
    # Never cancel Toga's native JavaScript future: a late UIKit completion may
    # still arrive. Retain only its exception consumer after our bounded wait.
    query = asyncio.ensure_future(awaitable)
    try:
        done, _ = await asyncio.wait((query,), timeout=max(0, timeout))
        if not done:
            raise TimeoutError('Finishing pen input. Try again after the current stroke is saved.')
        return query.result()
    finally:
        if not query.done():
            query.add_done_callback(_consume_input_result)
