from dataclasses import dataclass
from django.contrib import messages


@dataclass
class KnowledgeSourceCreateSchema:
    """Basic-info modal only — content/file details are filled in on the
    detail page after creation."""
    name: str
    source_type: str

    @classmethod
    def from_post(cls, request) -> "KnowledgeSourceCreateSchema":
        POST = request.POST
        obj = cls(
            name        = POST.get('name', '').strip(),
            source_type = POST.get('source_type', 'string').strip(),
        )
        obj._request = request
        return obj

    def is_valid_name(self) -> bool:
        if not self.name:
            messages.error(self._request, 'Name is required')
            return False
        return True

    def is_valid_source_type(self) -> bool:
        from knowledge.models import KnowledgeSource
        if self.source_type not in KnowledgeSource.SourceType.values:
            messages.error(self._request, 'Invalid source type')
            return False
        return True

    def is_valid(self) -> bool:
        results = [
            self.is_valid_name(),
            self.is_valid_source_type(),
        ]
        return all(results)  # Run ALL validators, not short-circuit


@dataclass
class KnowledgeSourceEditSchema:
    name: str
    source_type: str
    content: str
    file_url: str
    embedder_provider: str
    collection_name: str

    @classmethod
    def from_post(cls, request) -> "KnowledgeSourceEditSchema":
        POST = request.POST
        obj = cls(
            name              = POST.get('name', '').strip(),
            source_type       = POST.get('source_type', 'string').strip(),
            content           = POST.get('content', '').strip(),
            file_url          = POST.get('file_url', '').strip(),
            embedder_provider = POST.get('embedder_provider', 'openai').strip(),
            collection_name   = POST.get('collection_name', '').strip(),
        )
        obj._request = request
        return obj

    def is_valid_name(self) -> bool:
        if not self.name:
            messages.error(self._request, 'Name is required')
            return False
        return True

    def is_valid_source_type(self) -> bool:
        from knowledge.models import KnowledgeSource
        if self.source_type not in KnowledgeSource.SourceType.values:
            messages.error(self._request, 'Invalid source type')
            return False
        return True

    def is_valid_content_or_file(self) -> bool:
        if self.source_type == 'string' and not self.content:
            messages.error(self._request, 'Inline text sources need content')
            return False
        if self.source_type != 'string' and not self.file_url:
            messages.error(self._request, 'File/URL sources need a file URL')
            return False
        return True

    def is_valid(self) -> bool:
        results = [
            self.is_valid_name(),
            self.is_valid_source_type(),
            self.is_valid_content_or_file(),
        ]
        return all(results)  # Run ALL validators, not short-circuit
