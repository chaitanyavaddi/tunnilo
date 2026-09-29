from django.db import migrations, models


def forwards(apps, schema_editor):
    Integration = apps.get_model('tools', 'Integration')
    IntegrationTool = apps.get_model('tools', 'IntegrationTool')

    # Old XOR "shared" mode → shared lane on, personal stays the base.
    Integration.objects.filter(mode='shared').update(shared_enabled=True, mode='personal')

    # Existing tool rows are the personal-lane policy.
    IntegrationTool.objects.filter(lane='').update(lane='personal')
    IntegrationTool.objects.filter(lane__isnull=True).update(lane='personal')


def backwards(apps, schema_editor):
    Integration = apps.get_model('tools', 'Integration')
    Integration.objects.filter(shared_enabled=True).update(mode='shared')


class Migration(migrations.Migration):

    dependencies = [
        ('tools', '0006_personal_default_team_member'),
    ]

    operations = [
        migrations.AddField(
            model_name='integration',
            name='shared_enabled',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='integrationtool',
            name='lane',
            field=models.CharField(
                choices=[('personal', 'Personal'), ('shared', 'Shared')],
                default='personal',
                max_length=10,
            ),
        ),
        migrations.AlterUniqueTogether(
            name='integrationtool',
            unique_together={('integration', 'lane', 'slug')},
        ),
        migrations.RunPython(forwards, backwards),
    ]
