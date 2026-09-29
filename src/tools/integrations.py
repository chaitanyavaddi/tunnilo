"""Back-compat shim — IntegrationService lives in `integrations.service`.

Models still live in `tools.models` until the table-move migration; the
product surface (enable / connect / resolve) is owned by the integrations app.
"""
from integrations.service import Grant, IntegrationService, models_q_available_to  # noqa: F401


def __getattr__(name):
    # Old templates/views imported a hardcoded shortlist. Live categories
    # come from Composio so a rail click never invents an empty bucket.
    if name == 'BROWSE_CATEGORIES':
        from core import composio
        return [(c['id'], c['name']) for c in composio.categories()]
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
