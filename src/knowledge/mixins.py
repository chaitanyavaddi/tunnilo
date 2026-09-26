from core.mixins import org_scoped_permission_mixin
from knowledge.models import KnowledgeSource

KnowledgeSourcePermissionRequiredMixin = org_scoped_permission_mixin(
    KnowledgeSource, lookup_kwarg='source_slug', attr_name='source', request_attr='knowledge_source',
)
