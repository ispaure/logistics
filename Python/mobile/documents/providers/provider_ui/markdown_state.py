"""Host attributes that read and write the provider Markdown workflow's single state owner."""


class _MarkdownState:
    """Compatibility names expose the workflow's single state owner."""
    def __init__(self, name):
        self.name = name
        self.fallback = '_legacy_markdown_' + name

    def __get__(self, owner, cls=None):
        if owner is None:
            return self
        workflow = owner.__dict__.get('_provider_markdown')
        if workflow is not None:
            return getattr(workflow, self.name)
        if self.fallback in owner.__dict__:
            return owner.__dict__[self.fallback]
        raise AttributeError(self.name)

    def __set__(self, owner, value):
        workflow = owner.__dict__.get('_provider_markdown')
        if workflow is not None:
            setattr(workflow, self.name, value)
        else:
            owner.__dict__[self.fallback] = value
