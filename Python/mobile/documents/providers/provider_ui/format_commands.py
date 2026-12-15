"""Comic and EPUB commands of the provider reader, forwarded to their format controllers."""


class ProviderFormatCommands:
    """Forward comic, EPUB and reading-appearance commands to the format controllers."""

    async def show_provider_comic_info(self, *args, **kwargs):
        return await self.provider_comic_controller().show_provider_comic_info(*args, **kwargs)

    def fit_private_page(self, *args, **kwargs):
        return self.provider_comic_controller().fit_private_page(*args, **kwargs)

    def show_provider_epub_find(self, *args, **kwargs):
        result = self.provider_book_controller().show_provider_epub_find(*args, **kwargs)
        self.app.adaptive.render()
        return result

    def toggle_provider_epub_tools(self, *args, **kwargs):
        return self.provider_book_controller().toggle_provider_epub_tools(*args, **kwargs)

    async def show_provider_epub_navigation(self, *args, **kwargs):
        return await self.provider_book_controller().show_provider_epub_navigation(*args, **kwargs)

    def open_provider_epub_chapter(self, *args, **kwargs):
        return self.provider_book_controller().open_provider_epub_chapter(*args, **kwargs)

    async def move_provider_comic(self, *args, **kwargs):
        return await self.provider_comic_controller().move_provider_comic(*args, **kwargs)

    def watch_provider_epub_width(self, *args, **kwargs):
        return self.provider_book_controller().watch_provider_epub_width(*args, **kwargs)

    def private_comic_seam(self, *args, **kwargs):
        return self.provider_comic_controller().private_comic_seam(*args, **kwargs)

    def private_comic_mode(self, *args, **kwargs):
        return self.provider_comic_controller().private_comic_mode(*args, **kwargs)

    def private_comic_viewport(self, *args, **kwargs):
        return self.provider_comic_controller().private_comic_viewport(*args, **kwargs)

    def watch_provider_layout(self, *args, **kwargs):
        return self.provider_comic_controller().watch_provider_layout(*args, **kwargs)

    def show_provider_layout(self, widget=None, **kwargs):
        if (self.crypt_reader is None or self.crypt_reader.editable
                or (self.crypt_reader.book is None and self.crypt_reader.kind not in {'.cbz', '.zip'})):
            return
        if self.crypt_reader.book is not None:
            from ....settings.epub import show_from_reader
            return show_from_reader(self, provider=True)
        from features.reading.epub.reader.mobile.appearance import ReaderAppearance
        view = ReaderAppearance(self.preferences.values, self.apply_provider_layout)
        self.provider_appearance = view
        self.provider_layout = view.layout_choice
        self.show_view(view, route='private:' + self.session.id + ':layout',
                       title='Reading appearance', retain_private=self)

    async def apply_provider_layout(self, widget=None, **kwargs):
        from ....app.routes import contains
        view = self.provider_appearance
        privacy = self.app.screen_privacy
        current = self.provider_document().capture()

        def presented():
            return (current() and self.manager.active is self
                    and not privacy.inactive and not privacy.resume_locked
                    and contains(self.app.body, view))

        if self.cloud_busy or self.crypt_reader is None or not presented():
            return
        changes = {key: value for key, value in view.settings().items()
                   if self.preferences.values[key] != value}
        try:
            if changes:
                self.preferences.save(**changes)
        except (OSError, ValueError) as error:
            view.status.text = str(error)
            return
        if changes.keys() & {'comic_layout', 'comic_split_wide'}:
            await self.read_crypt_page(valid=presented)
        if presented():
            self.resume_crypt()

    async def refresh_provider_comic_neighbors(self, *args, **kwargs):
        return await self.provider_comic_controller().refresh_provider_comic_neighbors(*args, **kwargs)

    async def adjacent_provider_comic(self, *args, **kwargs):
        return await self.provider_comic_controller().adjacent_provider_comic(*args, **kwargs)

    async def previous_provider_comic_file(self, *args, **kwargs):
        return await self.provider_comic_controller().previous_provider_comic_file(*args, **kwargs)

    async def next_provider_comic_file(self, *args, **kwargs):
        return await self.provider_comic_controller().next_provider_comic_file(*args, **kwargs)

    def show_provider_read_aloud(self, *args, **kwargs):
        return self.provider_book_controller().show_provider_read_aloud(*args, **kwargs)
