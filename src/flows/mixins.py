from core.mixins import org_scoped_permission_mixin
from flows.models import Pipeline

PipelinePermissionRequiredMixin = org_scoped_permission_mixin(
    Pipeline, lookup_kwarg='pipeline_slug', attr_name='pipeline',
)
