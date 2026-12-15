"""Adapters that project remote browser and activity effects onto the cloud host controls."""

from pathlib import Path


class CloudBrowserPresentation:
    """Translate browser effects to existing controls and navigation callbacks."""
    def __init__(self, cloud):
        self.cloud = cloud

    def population_paused(self):
        return self.cloud.remote_browser.population_paused()

    def busy(self):
        return self.cloud.cloud_busy

    def selection(self):
        entries = self.cloud.cloud_entries
        return [item.value for item in entries.items], entries.value

    def location(self, remote, folder):
        if remote is not None:
            self.cloud.cloud_remote.value = remote
        self.cloud.cloud_location.value = folder

    def status(self, message):
        self.cloud.cloud_status.value = message

    def set_busy(self, value):
        self.cloud.set_cloud_busy(value)

    def labels(self, labels, selected=None):
        self.cloud.cloud_entries.items = labels
        if selected in labels:
            self.cloud.cloud_entries.value = selected

    def activity(self, stage):
        return self.cloud.remote_activity(stage)

    def current(self, client, generation):
        return (self.cloud.active_host and self.cloud.cloud_client is client
                and getattr(client, 'generation', 0) == generation)

    def has_listing(self):
        return self.cloud.remote_browser.tree is not None

    def publish(self, provider, rows, remote, folder):
        cloud = self.cloud
        # Online browsing must not open archives to fetch covers.
        cloud.remote_browser.closed = False
        cloud.remote_browser.thumbnail = None
        cloud.remote_browser.set_entries(provider, folder,
            rows, location=(remote, folder))
        cloud.remote_browser.location_bar.update(folder, remote=True, provider=provider,
            encrypted=remote in cloud.cloud_crypt_remotes, unlocked=True,
            session_only=any(remote in record.get('remotes', ()) and not record.get('saved', False)
                             for record in getattr(cloud.cloud_client, 'package_records', ())),
            name=Path(folder).name if folder else remote)

    def record(self, remote, folder):
        cloud = self.cloud
        cloud.rclone_ui.record_folder(cloud.cloud_view, cloud.remote_browser, 'remote-browser',
                                     remote, folder, cloud.browser_cloud_location)

    def stop(self):
        self.cloud.remote_browser.stop()


class CloudActivityPresentation:
    """Project progress into existing controls; tasks stay with RemoteActivity."""
    def __init__(self, cloud):
        self.cloud = cloud

    def start(self):
        bar = self.cloud.cloud_transfer_progress
        bar.max = None
        bar.start()

    def show(self, message):
        cloud = self.cloud
        cloud.cloud_status.value = message
        status = getattr(cloud, 'folder_picker_status', None)
        if status is not None:
            status.text = message
        if getattr(cloud, '_folder_opening', False):
            cloud.folder_loading_status.text = message

    def stop(self):
        bar = self.cloud.cloud_transfer_progress
        bar.stop()
        bar.max, bar.value = 100, 0
