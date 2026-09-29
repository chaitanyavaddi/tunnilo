from django.db import migrations, models


def pending_to_enabled(apps, schema_editor):
    Integration = apps.get_model('tools', 'Integration')
    Integration.objects.filter(status='pending').update(status='enabled')


def enabled_to_pending(apps, schema_editor):
    Integration = apps.get_model('tools', 'Integration')
    Integration.objects.filter(status='enabled').update(status='pending')


class Migration(migrations.Migration):

    dependencies = [
        ('tools', '0004_integration_integrationtool_accessrequest_and_more'),
    ]

    operations = [
        migrations.AlterField(
            model_name='integration',
            name='status',
            field=models.CharField(
                choices=[
                    ('enabled', 'Enabled'),
                    ('connected', 'Connected'),
                    ('reconnect', 'Needs reconnecting'),
                    ('pending', 'Enabled'),
                ],
                default='enabled',
                max_length=10,
            ),
        ),
        migrations.RunPython(pending_to_enabled, enabled_to_pending),
    ]
