"""The component gallery.

Not a product screen. It is the one route that renders every primitive and
component with all its variants (FRONTEND.md rule 6), so a reviewer comparing
a row against a board has somewhere to look that is not buried three clicks
inside a feature.
"""
from django.conf import settings
from django.http import Http404
from django.views.generic import TemplateView

from dataclasses import dataclass

from core.icons import icon_names

# Every status a dot can carry, in the order the Tasks list shows them
# (DECISIONS section 7) with the agent lifecycle first.
STATUS_NAMES = [
    'draft', 'live', 'in-queue', 'in-progress', 'need-human', 'done', 'failed',
]


@dataclass
class _Approval:
    """Stand-in for an ApprovalRequest, so the gallery can draw the card
    before the model exists (it lands in Phase 9). Deliberately a dataclass
    and not a dict: the component reads `.is_pending`, and a dict that only
    happens to have the right keys would hide a rename."""
    is_pending: bool = True
    decided_by: object = None

    def get_status_display(self):
        return 'Pending'


class GalleryView(TemplateView):
    template_name = 'pages/ui/gallery.html'

    def get(self, request, *args, **kwargs):
        # Off in production: this enumerates the component library, and a
        # component library is not a page a customer has any reason to reach.
        if not settings.DEBUG:
            raise Http404
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            icon_names=icon_names(),
            status_names=STATUS_NAMES,
            pending_approval=_Approval(),
            **kwargs,
        )
