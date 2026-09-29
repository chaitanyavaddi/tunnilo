import uuid

from django.db import migrations, models


def backfill_public_ids(apps, schema_editor):
    Agent = apps.get_model('agents', 'Agent')
    for agent in Agent.objects.filter(public_id__isnull=True).iterator():
        agent.public_id = uuid.uuid4()
        agent.save(update_fields=['public_id'])


class Migration(migrations.Migration):

    dependencies = [
        ('agents', '0005_operation_public_id'),
    ]

    operations = [
        migrations.AddField(
            model_name='agent',
            name='public_id',
            field=models.UUIDField(db_index=True, editable=False, null=True),
        ),
        migrations.RunPython(backfill_public_ids, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='agent',
            name='public_id',
            field=models.UUIDField(
                db_index=True, default=uuid.uuid4, editable=False, unique=True,
            ),
        ),
    ]
