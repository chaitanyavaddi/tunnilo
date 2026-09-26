"""The component gallery.

Not a product screen. It is the one route that renders every primitive and
component with all its variants (FRONTEND.md rule 6), so a reviewer comparing
a row against a board has somewhere to look that is not buried three clicks
inside a feature.
"""
from django.conf import settings
from django.http import Http404
from django.views.generic import TemplateView

from core.icons import icon_names

# Every status a dot can carry, in the order the Tasks list shows them
# (DECISIONS section 7) with the agent lifecycle first.
STATUS_NAMES = [
    'draft', 'live', 'in-queue', 'in-progress', 'need-human', 'done', 'failed',
]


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
            **kwargs,
        )
