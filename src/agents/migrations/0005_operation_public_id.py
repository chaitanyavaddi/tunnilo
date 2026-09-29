import uuid

from django.db import migrations, models


def backfill_public_ids(apps, schema_editor):
    Operation = apps.get_model('agents', 'Operation')
    for op in Operation.objects.filter(public_id__isnull=True).iterator():
        op.public_id = uuid.uuid4()
        op.save(update_fields=['public_id'])


class Migration(migrations.Migration):

    dependencies = [
        ('agents', '0004_agent_needs_republish'),
    ]

    operations = [
        migrations.AddField(
            model_name='operation',
            name='public_id',
            field=models.UUIDField(db_index=True, editable=False, null=True),
        ),
        migrations.RunPython(backfill_public_ids, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='operation',
            name='public_id',
            field=models.UUIDField(
                db_index=True, default=uuid.uuid4, editable=False, unique=True,
            ),
        ),
    ]
