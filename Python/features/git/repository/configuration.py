"""Repository configuration: author identity, commit template, signing settings and remotes."""

from hashlib import sha256
from pathlib import Path

from .command_arguments import argument, remote_url
from .runner import GitError, redact


class RepositoryConfigurationMixin:
    """Read and write a repository's local configuration and remotes; part of ``Repository``."""

    def identity(self):
        return tuple(self.run(['config', '--get', key], check=False).stdout.decode('utf-8', 'replace').strip()
                     for key in ('user.name', 'user.email'))

    def set_identity(self, name, email):
        if not name.strip() or not email.strip() or any(ord(c) < 32 for c in name + email):
            raise GitError('Enter an author name and email without control characters.')
        self.run(['config', '--local', '--', 'user.name', name.strip()])
        return self.run(['config', '--local', '--', 'user.email', email.strip()])

    SETTINGS_KEYS = ('commit.template', 'commit.gpgsign', 'user.signingkey',
                     'gpg.format', 'user.name', 'user.email')

    def config_value(self, key, *, local=False):
        result = self.run(['config', *(['--local'] if local else []), '--get', key], check=False)
        if result.returncode == 1:
            return None
        if result.returncode:
            raise GitError(result.stderr)
        return result.stdout.decode('utf-8', 'replace').removesuffix('\n')

    def template_text(self):
        path = self.run(['config', '--path', '--get', 'commit.template'], check=False)
        if path.returncode == 1 or not path.stdout.strip():
            return ''
        if path.returncode:
            raise GitError(path.stderr)
        template = Path(path.stdout.decode('utf-8', 'replace').removesuffix('\n'))
        if not template.is_absolute():
            template = self.path / template
        try:
            with template.open('rb') as stream:
                data = stream.read(1024 * 1024 + 1)
            if len(data) > 1024 * 1024:
                raise GitError('Commit template exceeds 1 MiB.')
            return data.decode('utf-8', 'replace')
        except OSError as exc:
            raise GitError(f'Could not read commit template: {exc}') from exc

    def read_template(self):
        try:
            return self.template_text(), ''
        except GitError as exc:
            return '', str(exc)

    def settings(self):
        template, warning = self.read_template()
        remote_config = self._remote_configs()
        return {
            'root': str(self.path),
            'local': {key: self.config_value(key, local=True) for key in self.SETTINGS_KEYS},
            'effective': {key: self.config_value(key) for key in self.SETTINGS_KEYS},
            'template_text': template,
            'template_warning': warning,
            'remotes': {name: url for name, (url, _) in remote_config.items()},
            'remote_revisions': {name: revision for name, (_, revision) in remote_config.items()},
        }

    def _remote_configs(self):
        names = self.run(['remote']).stdout.decode('utf-8', 'replace').splitlines()
        return {name: self.remote_config(name) for name in names}

    def save_settings(self, values):
        local = values['local']
        if set(local) != set(self.SETTINGS_KEYS):
            raise GitError('Unexpected repository setting.')
        for key in ('user.name', 'user.email'):
            value = local[key]
            if value is not None and (not value.strip() or any(ord(c) < 32 for c in value)):
                raise GitError('Enter an author name and email without control characters.')
        remotes = values['remotes']
        remote_config = self._remote_configs()
        current = {name: url for name, (url, _) in remote_config.items()}
        original = values.get('original')
        if original is not None:
            current_local = {key: self.config_value(key, local=True) for key in self.SETTINGS_KEYS}
            revisions = {name: revision for name, (_, revision) in remote_config.items()}
            if (current != original['remotes'] or current_local != original['local']
                    or revisions != original.get('remote_revisions', revisions)):
                raise GitError('Repository settings changed while the dialog was open. Reopen Settings before saving.')
        for name, url in remotes.items():
            if current.get(name) != url:
                argument(name, 'Remote name')
                remote_url(url)
        if values['template_mode'] == 'custom' and values.get('template_changed', True):
            from commonUtils.persistence import atomic_write_bytes
            result = self.run(['rev-parse', '--git-path', 'logistics-commit-template.txt'])
            path = Path(result.stdout.decode('utf-8', 'replace').removesuffix('\n'))
            if not path.is_absolute():
                path = self.path / path
            data = values['template_text'].encode('utf-8')
            if len(data) > 1024 * 1024:
                raise GitError('Commit template exceeds 1 MiB.')
            atomic_write_bytes(path, data)
            local = dict(local, **{'commit.template': str(path.resolve())})
        for key, value in local.items():
            if value == self.config_value(key, local=True):
                continue
            if value is None:
                result = self.run(['config', '--local', '--unset-all', key], check=False)
                if result.returncode not in (0, 5):
                    raise GitError(result.stderr)
            else:
                self.run(['config', '--local', '--replace-all', key, value])
        for name in current:
            if name not in remotes:
                self.remote_remove(name)
        for name, url in remotes.items():
            if name not in current:
                self.remote_add(name, url)
            elif current[name] != url:
                self.remote_set_url(name, url, expected_revision=remote_config[name][1])
        return self.settings()

    def remote_add(self, name, url):
        return self.run(['remote', 'add', argument(name.strip(), 'Remote name'), remote_url(url)])

    def remote_set_url(self, name, url, *, expected_revision=None):
        if expected_revision is not None and self.remote_config(name)[1] != expected_revision:
            raise GitError('The configured remote URL changed. Reopen the editor before saving.')
        return self.run(['remote', 'set-url', argument(name), remote_url(url)])

    def remote_remove(self, name):
        return self.run(['remote', 'remove', argument(name)])

    def remote_details(self, name):
        return redact(self.run(['remote', 'get-url', argument(name)]).stdout.decode('utf-8', 'replace').strip())

    def remote_config(self, name):
        # Edit the configured value. Git expands insteadOf for connections and
        # browser links, which may point at a different address.
        result = self.run(['config', '--null', '--get-all', f'remote.{argument(name)}.url'], check=False)
        if result.returncode not in (0, 1):
            raise GitError(result.stderr)
        if result.truncated:
            raise GitError('The remote URL configuration exceeds the read limit.')
        url = result.stdout.partition(b'\0')[0].decode('utf-8', 'replace')
        return redact(url), sha256(result.stdout).hexdigest()
