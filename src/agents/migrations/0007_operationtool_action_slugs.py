from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('agents', '0006_agent_public_id'),
    ]

    operations = [
        migrations.AddField(
            model_name='operationtool',
            name='action_slugs',
            field=models.JSONField(blank=True, null=True),
        ),
    ]
