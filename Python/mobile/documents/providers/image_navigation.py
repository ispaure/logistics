"""Image file navigation through the existing mobile document-session manager."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
from services.documents.raster.document import image_position


def _position(provider, key, direction=0):
    rows = provider.list(key.rpartition('/')[0])
    return image_position(rows, key, direction)


def install(owner, view, *, icon_button, capture_replacement_slide, finish_replacement_slide):
    store = view._crypt_reader_store
    provider = getattr(store, 'provider', None) or getattr(store, 'resource', None)
    reader = view.crypt_reader
    buttons = []

    busy = False

    async def move(direction):
        nonlocal busy
        if busy:
            return
        busy = True
        enabled = [button.enabled for button in buttons]
        for button in buttons:
            button.enabled = False
        try:
            await switch(direction)
        finally:
            busy = False
            for button, available in zip(buttons, enabled):
                button.enabled = available

    async def switch(direction):
        if owner.cloud_busy or owner.crypt_reader is not reader or provider is None:
            return
        token = owner.workspace.token(owner.session.id)
        navigation = owner.app.navigation_generation
        try:
            target, _ = await asyncio.to_thread(_position, provider, reader.key, direction)
            if (not owner.active_host or owner.crypt_reader is not reader
                    or owner.app.navigation_generation != navigation
                    or not owner.workspace.accepts(token) or owner.manager.active is not owner):
                return
            if target is None:
                return
            preferences = owner.preferences.values
            slide = capture_replacement_slide(owner.crypt_content, direction, preferences)
            if await owner.manager.open(store, target, destination=owner.presentation_destination,
                                        image_immersive=owner.crypt_immersive):
                active = owner.manager.active
                if (active is not None and active is not owner and active.crypt_reader is not None
                        and active.session.resource == owner.manager.identity(store, target)):
                    finish_replacement_slide(active.crypt_content, slide, direction, preferences)
                    owner.manager.close(owner.session.id)
        except Exception as error:
            if owner.crypt_reader is reader:
                owner.crypt_title.text = 'Cannot open neighboring image: ' + str(error)[:200]

    async def previous(widget=None, **kwargs):
        await move(-1)

    async def following(widget=None, **kwargs):
        await move(1)

    def swipe(direction):
        if not busy and owner.crypt_reader is reader:
            owner.loop.create_task(move(direction))

    view.crypt_image.on_page = swipe
    buttons.extend([icon_button('back', 'Previous image', on_press=previous),
                    icon_button('forward', 'Next image', on_press=following)])
    for button in buttons:
        button.enabled = False
    return buttons


async def refresh(owner):
    reader = owner.crypt_reader
    store = owner._crypt_reader_store
    provider = getattr(store, 'provider', None) or getattr(store, 'resource', None)
    if provider is None:
        return
    token = owner.workspace.token(owner.session.id)
    try:
        _, neighbors = await asyncio.to_thread(_position, provider, reader.key)
    except Exception:
        return
    if owner.active_host and owner.crypt_reader is reader and owner.workspace.accepts(token):
        for button, neighbor in zip(owner.image_file_buttons, neighbors):
            button.enabled = neighbor is not None
