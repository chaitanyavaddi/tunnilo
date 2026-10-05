"""The hourly job that re-fetches web knowledge on its refresh interval.

A data migration rather than a subscriber: it is one row for the whole
deployment, not one per source, and it should exist before anyone adds a link.
"""
from django.db import migrations

NAME = 'knowledge:refresh_due'


def create(apps, schema_editor):
    from core.queues import BACKGROUND
    Schedule = apps.get_model('django_q', 'Schedule')
    Schedule.objects.update_or_create(name=NAME, defaults=dict(
        func='knowledge.tasks.refresh_due', schedule_type='H', repeats=-1,
        cluster=BACKGROUND))


def remove(apps, schema_editor):
    apps.get_model('django_q', 'Schedule').objects.filter(name=NAME).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('knowledge', '0005_web_sources'),
        ('django_q', '0019_alter_task_options_alter_ormq_key_alter_ormq_lock_and_more'),
    ]

    operations = [migrations.RunPython(create, remove)]
