"""App-wide helpers over mounted file browsers: population, framing, pausing searches and refreshes."""

import asyncio

import toga

from .file_browser import FileBrowser


def sync_browser_population(app, body=None):
    """Run previews and retained search only for the visible browser routes."""
    privacy = getattr(app, 'screen_privacy', None)
    body = body if body is not None else getattr(app, 'body', None)
    ready = (body is not None and privacy is not None and not privacy.disposed
             and not getattr(privacy, '_folder_work_paused', False)
             and getattr(app, 'scene_active', True) is not False and app.active_host)
    from ...app.routes import contains
    visible = set()
    if ready:
        # The native split controller can publish its outer layout as app.body.
        # The top destination route still owns the visible library viewport.
        routes = getattr(app, 'routes', None)
        route = routes.body() if routes is not None else body
        for root in (body, route):
            visible.update(browser for browser in mounted_file_browsers(root)
                           if not browser.closed and hasattr(browser, 'set_previews_visible'))
    for browser in visible.union(getattr(app, '_preview_file_browsers', ())):
        browser.set_previews_visible(browser in visible)
    app._preview_file_browsers = visible
    hub = getattr(app, '_hub_controller', None)
    if hub is not None:
        hub.search.sync_visibility((body, route) if ready else ())
    if not ready:
        return
    paused = getattr(privacy, '_paused_file_browsers', ())
    for browser in tuple(paused):
        if browser.closed or contains(body, browser.widget):
            paused.discard(browser)
            browser.resume_search_work()
    notes = getattr(app, 'notes_library_browser', None)
    if notes is not None and notes._index_work_suspended and contains(body, notes.view):
        notes.resume_index_work()


def mounted_file_browsers(widget):
    browser = getattr(widget, '_file_browser_owner', None)
    if browser is not None:
        yield browser
        return
    if isinstance(widget, toga.ScrollContainer) and widget.content is not None:
        yield from mounted_file_browsers(widget.content)
    else:
        for child in widget.children:
            yield from mounted_file_browsers(child)


def frame_returned_files(app, destination):
    """Frame the file each revealed browser opened, after its reader closed."""
    routes = getattr(app, 'routes', None)
    if routes is None:
        return
    for browser in mounted_file_browsers(routes.body(destination)):
        if not browser.closed and hasattr(browser, 'frame_return'):
            browser.frame_return()


def pause_file_browser_searches(app):
    """Fence workers of mounted browsers and retained source/picker views."""
    body = getattr(app, 'body', None)
    browsers = set(mounted_file_browsers(body)) if body is not None else set()
    browsers.update(getattr(app, name, None) for name in ('file_browser', 'remote_browser'))
    browsers.update(getattr(app, '_preview_file_browsers', ()))
    picker = getattr(app, '_editor_picker', None)
    browsers.add(getattr(picker, 'editor_browser', None))
    adaptive = getattr(app, 'adaptive', None)
    browsers.update(drawer.browser for drawer in getattr(adaptive, 'browsers', {}).values())
    paused = {browser for browser in browsers if isinstance(browser, FileBrowser) and not browser.closed}
    for browser in paused:
        browser.pause_search_work()
    return paused


def schedule_visible_file_browser_refresh(app):
    """Refresh the mounted browser through its existing listing workflow."""
    def refresh_action(widget):
        action = getattr(widget, '_refresh_file_listing', None)
        if action is not None:
            return action
        if isinstance(widget, toga.ScrollContainer) and widget.content is not None:
            return refresh_action(widget.content)
        for child in widget.children:
            if (action := refresh_action(child)) is not None:
                return action
        return None

    body = getattr(app, 'body', None)
    action = refresh_action(body) if body is not None else None
    if action is not None:
        generation = app.navigation_generation
        async def refresh():
            privacy = app.screen_privacy
            if (app.active_host and app.body is body and not privacy.disposed
                    and app.navigation_generation == generation
                    and not privacy.inactive and not privacy.interrupted and not privacy.resume_locked
                    and getattr(app, 'scene_active', True) is not False
                    and not getattr(app, '_storage_changing', False)
                    and refresh_action(body) == action):
                await action()

        app.loop.create_task(refresh())


async def refresh_download_directory(app, destination, target):
    """Refresh retained listings of the published parent, including storage aliases."""
    from ...documents.mutations import path_relative_to_mutation

    parent = target.rpartition('/')[0]
    drawers = tuple(getattr(app.adaptive, 'browsers', {}).values())
    listings = (getattr(app, '_folder_listing', None), *(drawer.listing for drawer in drawers))

    def matches(provider, folder):
        try:
            return path_relative_to_mutation(provider, folder, destination, parent) == ''
        except (OSError, ValueError):
            return False

    await asyncio.gather(*(listing.settle_matching_read(matches) for listing in listings if listing is not None))
    files = getattr(app, 'file_browser', None)

    async def refresh(browser, provider, folder, current, publish):
        if browser is None or browser.closed or browser.folder_tree is None or not matches(provider, folder):
            return
        tree, location = browser.folder_tree, browser.location
        try:
            rows = await asyncio.to_thread(browser.search_provider.list, folder)
        except (OSError, ValueError):
            # A concurrent lock or storage change owns any error presentation.
            return
        if (app.active_host and current() and not browser.closed
                and browser.folder_tree is tree and browser.location == location):
            publish(rows)

    tasks = []
    provider = getattr(app, 'file_provider', None)
    if files is not None and provider is not None:
        file_location = app.file_storage.value, app.file_location.value
        if file_location == getattr(app, 'file_loaded_location', None):
            def current():
                return (app.file_browser is files and app.file_provider is provider
                        and (app.file_storage.value, app.file_location.value) == file_location)

            def publish(rows):
                from ..manager.files_ui import FilesUI
                app.file_rows = FilesUI.file_browser_rows(rows, provider)
                app.set_file_items(list(app.file_rows))
                files.refresh_entries(rows)

            tasks.append(refresh(files, provider, file_location[1], current, publish))
    for drawer in drawers:
        location = drawer.storage.value, drawer.folder
        if drawer.browser.location != location:
            continue
        def current_drawer(drawer=drawer, location=location, generation=drawer.generation):
            return (drawer.generation == generation and (drawer.storage.value, drawer.folder) == location)
        tasks.append(refresh(drawer.browser, drawer.provider, drawer.folder,
                             current_drawer, drawer.browser.refresh_entries))
    await asyncio.gather(*tasks)
