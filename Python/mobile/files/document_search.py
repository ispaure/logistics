"""Per-window lifecycle for filename-only search of on-device providers.

Encrypted names and references exist only in this owner and its live widgets.
Ordinary device names can use the persistent filename cache. Search reads no
file contents and excludes remote-storage providers.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
from contextlib import ExitStack
from functools import cached_property
from pathlib import Path, PurePosixPath
from time import monotonic
from commonUtils.runtime.operations import OperationCancelled, check_cancelled
from commonUtils.search.policy import SEARCH_DEBOUNCE_SECONDS
from commonUtils.search.providers import search_resources
from .folder_listing import FolderListing
from .manager.read_availability import local_read_available
from .local_search import search_location_label
from .local_sources import PhoneFiles, device_files_label


def scan_local_documents(app, query, *, cancelled=lambda: False, progress=None, scope=None):
    with ExitStack() as cleanup:
        roots = {label: provider for label, provider in app.ordinary_file_roots(include_collections=False).items()
                 if not getattr(provider, 'external_storage', False)}
        if scope == 'device':
            roots.pop('Local files', None)
        elif scope == 'copies':
            roots = {'Local files': roots.get('Local files')}
        if scope != 'device' and local_read_available(app) and app.feature_enabled('rclone'):
            roots.update(app.visible_locations(app.existing_crypt_locations()))
            linked = app.linked_crypt_locations()
            # Discovery opens these providers before traversal starts. Retire
            # even the unvisited providers when a query is cancelled early.
            for provider in linked.values():
                if hasattr(provider, 'close'):
                    cleanup.callback(provider.close)
            roots.update(app.visible_locations(linked))  # Hidden ones are still closed above.
        return _scan_locations(app, roots, query, cancelled=cancelled, progress=progress, include_saved=scope is None)


def _scan_locations(app, roots, query, *, cancelled, progress, include_saved=True):
    failures, hits, seen = [], [], set()

    def run(location, phase, *, cache_pass=False):
        label, provider = location.label, location.provider
        consumed = 0
        cache_current = cache_pass
        expected_directory = None

        def report_cache(value):
            nonlocal phase
            phase = value

        def confirm_current():
            nonlocal cache_current
            cache_current = True

        def validate_cached(path):
            nonlocal cache_current
            try:
                row = location.validate(path)
            except FileNotFoundError:
                cache_current = False
                raise
            cache_current = cache_current and row['directory'] == expected_directory
            return row

        def track_type(rows):
            nonlocal expected_directory
            for row in rows:
                expected_directory = row['directory']
                yield row

        def report(result):
            nonlocal consumed
            for row in result.rows[consumed:]:
                check_cancelled(cancelled)
                key = provider.relative(row['path'])
                private = bool(provider.private)
                if private:
                    source = dict(type='crypt', remote=provider.remote, identity=provider.identity,
                                  namespace=provider.storage_namespace, key=key)
                    identity = ('crypt', source['identity'], source['namespace'], key)
                else:
                    path = str(Path(provider.root) / key)
                    source, identity = dict(type='local', path=path), ('local', path)
                if identity not in seen:
                    seen.add(identity)
                    hits.append(dict(name=PurePosixPath(key).name, path=key, location=label,
                                     source=source, private=private, directory=row['directory']))
            consumed = len(result.rows)
            if progress is not None:
                progress(result.scanned, phase, tuple(hits[:50]), location.name)

        def children(folder, *, cancelled):
            nonlocal cache_current
            if cache_pass:
                # After any gap, keep reading hints and let the storage pass
                # check the visible tree from the root.
                on_current = confirm_current if cache_current else None
                cache_current = False
                rows = location.cached(folder, cancelled=cancelled, on_current=on_current)
            else:
                rows = location.live(folder, cancelled=cancelled, status=report_cache)
            visible = (row for row in rows if app.folder_path_visible(row['path'], directory=row['directory']))
            return track_type(visible) if cache_current else visible

        try:
            check_cancelled(cancelled)
            if progress is not None:
                progress(0, phase, tuple(hits[:50]), location.name)
            result = search_resources(provider, '', query, cancelled=cancelled,
                                      list_children=children, load_match=validate_cached if cache_pass else location.reuse,
                                      progress=report if progress is not None else None)
            report(result)
            if not cache_pass:
                failures.extend(result.errors)
            return cache_current and result.complete
        except (OSError, ValueError):
            if not cache_pass:
                failures.append((label, 'Location could not be searched.'))
            return False
    # Local and Received are enumerated separately from legacy Shared to avoid aliases.
    with ExitStack() as cleanup:
        locations = []
        for label in roots:
            check_cancelled(cancelled)
            try:
                provider = app.storage_provider(label, roots)
            except (OSError, ValueError):
                failures.append((label, 'Location could not be searched.'))
                continue
            if hasattr(provider, 'close'):
                cleanup.callback(provider.close)
            if not getattr(provider, 'remote_storage', False):
                locations.append(_search_location(app, label, provider, cleanup))
        pending = []
        for location in locations:
            phase = 'crypt_cached_hints' if location.provider.private else 'cached_hints'
            if location.cached is None or not run(location, phase, cache_pass=True):
                pending.append(location)
        for location in pending:
            run(location, 'checking_storage')
    check_cancelled(cancelled)
    if not include_saved:
        return hits, failures
    # Legacy saved drafts have no public collection path, but are local files.
    from commonUtils.search.names import matches_name, search_terms
    terms = search_terms(query)
    if app.feature_enabled('text_editor'):
        for record in app.store.cached_summaries():
            if matches_name(record.name, terms):
                hits.append(dict(name=record.name, path=record.name, location='Saved documents',
                                 source=dict(type='managed', resource=record.id), private=False))
    if app.feature_enabled('notebooks'):
        from features.notebooks.documents.mobile.workspace import repository
        for key, name in repository(app).list():
            check_cancelled(cancelled)
            if matches_name(name, terms):
                hits.append(dict(name=name, path=name, location='Saved documents',
                                 source=dict(type='notebook', resource=key), private=False))
    return hits, failures


def _search_location(app, label, provider, cleanup):
    from types import SimpleNamespace
    from .device_name_cache import device_name_listing, supports_device_name_cache

    name = device_files_label(app) if type(provider) is PhoneFiles else search_location_label(label, provider)
    search_listing = getattr(provider, 'search_listing', None)
    cached_listing = getattr(provider, 'cached_search_listing', None)
    verified = {}

    def validate(path):
        try:
            row = provider.entry(path)
        except (OSError, ValueError) as error:
            # Stale cache hints are disposable. The storage pass owns errors.
            raise FileNotFoundError(path) from error
        verified[path] = row
        return row

    def reuse(path):
        return verified[path] if path in verified else validate(path)

    if supports_device_name_cache(provider):
        listing = cleanup.enter_context(device_name_listing(provider, app.private_root / 'Cache'))
        def live(folder, *, cancelled, status):
            return listing(folder, cancelled=cancelled, cache_status=status)

        def cached(folder, *, cancelled, on_current):
            return listing(folder, cancelled=cancelled, cached_only=True, on_current=on_current)

        return SimpleNamespace(label=label, name=name, provider=provider, live=live,
                               cached=cached, validate=validate, reuse=reuse)

    # SharedFiles excludes managed roots. Preserve its guarded listing rather
    # than falling back to an unrestricted physical traversal.
    listing = (getattr(provider, 'indexed_list', None)
               or getattr(provider, 'list_names', provider.list))

    def live(folder, *, cancelled, status):
        if search_listing is not None:
            return search_listing(folder, cancelled=cancelled, cache_status=status, names_only=True)
        return listing(folder, cancelled=cancelled)

    return SimpleNamespace(label=label, name=name, provider=provider, live=live,
                           cached=cached_listing,
                           validate=validate, reuse=reuse if search_listing is not None else None)


async def reveal_search_hit(app, hit):
    """Reveal a search result using the owning browser and its file actions."""
    from ..documents.sources import show_folder_location
    source = hit['source']
    if source['type'] == 'local':
        return await show_folder_location(app, dict(path=Path(source['path'])))
    if source['type'] != 'crypt':
        return False
    roots = dict(app.existing_crypt_locations())
    roots.update(app.linked_crypt_locations())
    provider = app.storage_provider(hit['location'], roots)
    if (provider.identity != source['identity'] or provider.storage_namespace != source['namespace']
            or provider.remote != source['remote']):
        raise ValueError('The encrypted file connection changed.')
    return await show_folder_location(app, dict(provider=provider, key=source['key']))


async def open_search_file(app, hit):
    from ..documents.sources import local_document_path, reopen_file
    from features.notes_library.mobile.sessions import open_search_note
    source = hit['source']

    async def regular():
        return await reopen_file(app, source)

    if PurePosixPath(hit['name']).suffix.lower() not in {'.md', '.markdown'} or source['type'] not in {'local', 'crypt'}:
        return await regular()
    if source['type'] == 'local':
        from commonUtils.runtime.resources.local import LocalFiles
        physical = local_document_path(app, source['path'])
        count = len(PurePosixPath(hit['path']).parts)
        if not count or count > len(physical.parents):
            return await regular()
        provider, path, release = LocalFiles(physical.parents[count - 1]), hit['path'], lambda: None
    else:
        from .item_commands import _resolve_reference
        item, release = await asyncio.to_thread(_resolve_reference, app, source)
        provider, path = item.provider, item.path
    try:
        return await open_search_note(app, provider, path, regular=regular)
    finally:
        release()


class DocumentSearch:
    """Own one retained route and fence all publications from earlier searches."""

    def __init__(self, app):
        self.app = app
        self.route = None
        self.scope = None
        self.task = None
        self._pending = None
        self._listing = FolderListing(active=self._ready, context=lambda: (self.route, self.query),
                                      location=lambda: None, credentials=self._credentials)

    @cached_property
    def view(self):
        from .search_panels import DocumentSearchView
        return DocumentSearchView(self.app, self._edit)

    @property
    def query(self):
        return self.view.input.value.strip().casefold()

    @property
    def active(self):
        return self.route is not None and self.route.active

    def _ready(self):
        privacy = getattr(self.app, 'screen_privacy', None)
        return (self.active and self.app.active_host and getattr(self.app, 'scene_active', True) is not False
                and (privacy is None or not (privacy.disposed or privacy.folder_work_paused)))

    def _credentials(self):
        client = getattr(self.app, 'cloud_client', None)
        return client, getattr(client, 'generation', None)

    def open(self, *, scope=None, destination='documents'):
        from .search_panels import SearchRoute
        from ..ui.scroll_edges import fill_bottom

        if not self.app.active_host or not self.app.checkpoint():
            return False
        route = self.route
        if self.active:
            if route.destination == destination and self.scope == scope:
                return route if route.show(checkpoint=False) else False
            route.close(checkpoint=False)

        self.scope = scope
        content = self.view.mount(scope)
        route = self.route = SearchRoute(self.app, content, destination=destination, retire=self._retire_route)
        fill_bottom(route.view, self.view.scroll)
        self.view.show_hint()
        if not route.show(checkpoint=False):
            return False
        self.view.input.focus()
        return route

    def close(self):
        if self.active:
            self.route.close()

    def dispose(self):
        if self.active:
            self.route.dispose()

    def _retire_route(self):
        self.route = self.scope = None
        self._invalidate()
        self.view.set_visible(False)
        self.view.detach()

    def sync_visibility(self, roots):
        if self.active:
            from ..app.routes import contains
            self.view.set_visible(bool(self._ready() and any(contains(root, self.route.view) for root in roots)))

    def _invalidate(self):
        self._listing.invalidate()
        if self._pending is not None:
            self._pending.cancel()
            self._pending = None
        if self.task is not None and not self.task.done():
            self.task.cancel()
        self.task = None
        self.view.clear()

    def _edit(self, widget, **kwargs):
        if self.active:
            self._invalidate()
            self._request(debounce=True)

    def pause(self, *, protected):
        if self.active:
            self.view.set_visible(False)
            # A completed ordinary search can keep its rows during an
            # unprotected interruption. Pending work resumes from the query.
            if protected or self.task is None or not self.task.done():
                self._invalidate()

    def resume(self):
        if self._listing.work is None:
            self._request()

    def credentials_changed(self):
        if self.active:
            self._invalidate()
            self.resume()

    def _request(self, *, debounce=False):
        if not self._ready():
            return
        query = self.query
        if not query:
            if not self.view.results.children:
                self.view.show_hint()
            return
        work = self._listing.begin()
        self.view.progress()
        if debounce:
            self._pending = self.app.loop.call_later(SEARCH_DEBOUNCE_SECONDS, self._start, work, query)
        else:
            self._start(work, query)

    def _start(self, work, query):
        if self._listing.work is not work:
            return
        self._pending = None
        if not self._listing.accepts(work, private=True):
            return
        scope = self.scope
        last_report = float('-inf')
        last_location = ''
        last_cache_pass = None
        last_checked = 0
        checked_localcrypt_cache = False
        first_match_shown = False
        finished = False

        def display_progress(checked, cache_phase, hits, location):
            if not finished and self._listing.accepts(work, private=True):
                self.view.progress(checked, cache_phase, hits, location)

        def report(checked, cache_phase, hits, location):
            nonlocal last_report, first_match_shown, last_location, last_cache_pass
            nonlocal last_checked, checked_localcrypt_cache
            now = monotonic()
            first_hit = bool(hits) and not first_match_shown
            cache_pass = cache_phase in ('cached_hints', 'crypt_cached_hints')
            if cache_phase == 'crypt_cached_hints' and checked:
                checked_localcrypt_cache = True
            reset = not checked and last_checked > 0
            last_checked = checked
            if not work.cancel.is_set() and (location != last_location or cache_pass != last_cache_pass
                                             or reset or first_hit or now - last_report >= .25):
                last_report = now
                last_location = location
                last_cache_pass = cache_pass
                first_match_shown = first_match_shown or first_hit
                self.app.loop.call_soon_threadsafe(display_progress, checked, cache_phase, hits, location)

        async def search():
            nonlocal finished
            try:
                options = dict(cancelled=work.cancel.is_set, progress=report)
                if scope is not None:
                    options['scope'] = scope
                hits, failures = await asyncio.to_thread(scan_local_documents, self.app, query, **options)
                finished = True
                if self._listing.accepts(work, private=True):
                    self.view.publish(hits, failures, checked_localcrypt_cache=checked_localcrypt_cache)
            except (asyncio.CancelledError, OperationCancelled):
                work.cancel.set()
            except (OSError, ValueError):
                finished = True
                if self._listing.accepts(work, private=True):
                    self.view.publish([], [('Local files', 'Search could not finish.')])
        self.task = self.app.loop.create_task(search())
