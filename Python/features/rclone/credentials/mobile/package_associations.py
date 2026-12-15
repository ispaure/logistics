"""Credential package lookups: retained packages, remote associations and catalog groups."""

from .catalog import CredentialCatalog, remember_association


class CredentialPackageAssociations:
    """Read retained and loaded package state for CredentialWorkflow without unlocking anything."""

    def retained_packages(self, *, for_forget=False):
        cloud = self.cloud
        if getattr(getattr(cloud, 'cloud_client', None), 'vault', None) is None:
            return None
        if (for_forget or not hasattr(cloud, 'credential_packages')
                or cloud.credential_packages.client is not cloud.cloud_client):
            from features.rclone.credentials.mobile.packages import CredentialPackages
            from services.protected_vault import ProtectedVault
            cloud.credential_packages = CredentialPackages(ProtectedVault.for_app(cloud.app, packages=True), cloud.cloud_client,
                document_cache_root=cloud.app.credential_document_lists.root, load=not for_forget)
        return cloud.credential_packages

    def remember_credential_association(self, name, remotes, *, session_only):
        cloud = self.cloud
        import json
        previous = json.loads(cloud.preferences.values['remote_packages'])
        update = remember_association(previous, getattr(self.state, 'session_credential_packages', ()),
                                      name, remotes, session_only=session_only)
        self.state.session_credential_packages = update.sessions
        if not session_only and update.saved != previous:
            cloud.preferences.save(remote_packages=json.dumps(update.saved))

    def visible_remote_names(self, names):
        cloud = self.cloud
        catalog = CredentialCatalog(getattr(cloud.cloud_client, 'package_records', ()))
        return catalog.visible_remotes(names, cloud.rclone_ui.exclusions())

    def package_remote_names(self, label, fallback):
        cloud = self.cloud
        method = getattr(cloud.cloud_client, 'package_remotes', None)
        return method(label, fallback) if method else fallback

    def remember_loaded_packages(self, label, names, *, session_only):
        records = getattr(self.cloud.cloud_client, 'package_records', ())
        if records:
            for item in records:
                self.remember_credential_association(
                    item['package_name'], self.visible_remote_names(item['remotes']), session_only=not item['saved'])
        else:
            self.remember_credential_association(label, self.visible_remote_names(names), session_only=session_only)

    def loaded_package_label(self):
        cloud = self.cloud
        catalog = CredentialCatalog(getattr(cloud.cloud_client, 'package_records', ()))
        return catalog.label(getattr(cloud.cloud_client, 'package_name', ''))

    def _credential_catalog(self, loaded):
        cloud = self.cloud
        records = getattr(cloud.cloud_client, 'package_records', ())
        if not hasattr(cloud.cloud_client, 'package_records'):
            name = getattr(cloud.cloud_client, 'package_name', '')
            records = [dict(package_name=name, remotes=loaded)] if name and loaded else []
        retained = [dict(package_name=item['zip'], remotes=item['remotes'], saved=False)
                    for item in cloud.retained_credential_associations()
                    if item['zip'] not in {record['package_name'] for record in records}]
        return CredentialCatalog([*records, *retained])

    def credential_hidden_remotes(self, *, loaded_remotes=None):
        """Remotes only hidden (legacy) credentials provide; All leaves them out."""
        cloud = self.cloud
        loaded = set(cloud.loaded_remote_names() if loaded_remotes is None else loaded_remotes)
        return self._credential_catalog(loaded).hidden_remotes(
            visible=lambda name: cloud.location_visible(credential=name))

    def credential_groups(self, choices=None, *, loaded_remotes=None):
        cloud = self.cloud
        loaded = set(cloud.loaded_remote_names() if loaded_remotes is None else loaded_remotes)
        catalog = self._credential_catalog(loaded)
        folders = cloud.folder_choices() if choices is None else choices
        available = {copy['remote'] for entry in folders.values()
                     for copy in entry.get('copies', ()) if copy.get('remote')}
        if choices is None:
            available.update(loaded)
        return catalog.groups(available,
                              visible=lambda name: cloud.location_visible(credential=name))

    def home_unlock_candidates(self):
        """Inspect retained metadata/files only; never restore or decode credentials."""
        cloud = self.cloud
        try:
            cache = cloud.retained_packages()
            loaded = {item['package_name'] for item in
                      getattr(getattr(cloud, 'cloud_client', None), 'package_records', ())}
            return sorted(((key, item) for key, item in getattr(cache, 'items', {}).items()
                           if item['zip'] not in loaded
                           and cloud.location_visible(credential=item['zip'])
                           and cache.path(key).is_file()), key=lambda row: row[1]['zip'].casefold())
        except (OSError, ValueError):
            return []

    def retained_credential_associations(self):
        cloud = self.cloud
        try:
            cache = cloud.retained_packages()
            return [dict(zip=item['zip'], remotes=list(item['remotes']), identities=dict(item['remotes']), session_only=True,
                         crypt_remotes=list(item.get('crypt_remotes', ())))
                    for item in getattr(cache, 'items', {}).values()] if cache is not None else []
        except (OSError, ValueError):
            return []
