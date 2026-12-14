"""Host-owned access and privacy policy for a retained Notes Library surface."""


class NotesDocumentAccess:
    """Host-owned access/privacy policy for a retained Notes Library surface."""
    def __init__(self, provider, *, client, active, privacy_gate, privacy_gates):
        from services.documents.storage import DocumentPolicy
        self.provider, self.client, self.active = provider, client, active
        self.privacy_gate, self.privacy_gates = privacy_gate, privacy_gates
        self.policy = DocumentPolicy.for_provider(provider)
        capture = getattr(provider, 'capture_access', None)
        self._check_access = capture('') if capture is not None else lambda: None
        self.label = 'Remote' if getattr(provider, 'remote_storage', False) else ('Private storage' if not self.policy.persistent else 'Local')

    def valid(self):
        if not self.active():
            return False
        if not self.policy.persistent and any(gate.locked for gate in self.privacy_gates()):
            return False
        try:
            self._check_access()
        except ValueError:
            return False
        # Provider I/O validates its grant. Do not call check() from a cancellation
        # predicate: scoped provider checks themselves consult this predicate.
        return True

    def webview(self, *, max_bytes, **options):
        from types import SimpleNamespace
        from services.documents.mobile_views import document_webview
        view = document_webview(SimpleNamespace(policy=self.policy), inline_video=True, **options)
        if not self.policy.persistent:
            view.max_html_bytes = max_bytes
        return view

    def title(self, path):
        return path if self.policy.persistent else ''

    def speech_gate(self):
        return None if self.policy.persistent else self.privacy_gate()

    def validate_preview(self, html, max_bytes):
        if not self.policy.persistent and len(html.encode('utf-8')) > max_bytes:
            raise ValueError(f'This page exceeds the {max_bytes / (1024 * 1024):g} MiB '
                             'in-memory preview limit. Reduce its embedded media and try again.')
