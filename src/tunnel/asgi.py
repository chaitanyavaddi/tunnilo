"""
ASGI config for tunnel project.

It exposes the ASGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/6.1/howto/deployment/asgi/
"""

import os
import sys

# Add src to sys.path so asgi server can find apps if run from project root
current_path = os.path.dirname(os.path.abspath(__file__))
src_path = os.path.dirname(current_path)
if src_path not in sys.path:
    sys.path.insert(0, src_path)

from django.core.asgi import get_asgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'tunnel.settings.dev')

application = get_asgi_application()
