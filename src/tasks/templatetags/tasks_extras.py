from django import template
from django.utils import timezone

register = template.Library()


@register.filter
def short_timesince(value):
    """Compact relative time — '3h 46m ago', not Django's own `timesince`
    ('3 hours, 46 minutes'). Two units at most, largest first.

    The whole phrase, including 'ago', is decided here. Templates used to
    append it themselves, which read as "just now ago" for anything under a
    minute — the kind of seam that only one owner can close.
    """
    if not value:
        return ''
    seconds = int((timezone.now() - value).total_seconds())
    if seconds < 60:
        return 'just now'

    minutes, _ = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    days, hours = divmod(hours, 24)
    weeks, days = divmod(days, 7)

    if weeks:
        return f'{weeks}w {days}d ago' if days else f'{weeks}w ago'
    if days:
        return f'{days}d {hours}h ago' if hours else f'{days}d ago'
    if hours:
        return f'{hours}h {minutes}m ago' if minutes else f'{hours}h ago'
    return f'{minutes}m ago'


@register.filter
def first_name(user):
    """First token of a user's `name`, falling back to their email if no
    name is set — for compact avatar+name chips (meta strip, filter rows)."""
    if not user:
        return ''
    label = user.name or user.email
    return label.split(' ')[0] if label else ''
