from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('tools', '0005_integration_status_enabled'),
    ]

    operations = [
        migrations.AlterField(
            model_name='integration',
            name='mode',
            field=models.CharField(
                choices=[('shared', 'Shared account'), ('personal', 'Personal accounts')],
                default='personal',
                max_length=10,
            ),
        ),
        migrations.AlterField(
            model_name='integrationtool',
            name='approval',
            field=models.IntegerField(
                choices=[
                    (0, 'No approval'),
                    (1, 'Team member'),
                    (2, 'Team admin'),
                    (3, 'Org admin'),
                ],
                default=1,
            ),
        ),
        migrations.AlterField(
            model_name='teamintegrationtool',
            name='approval',
            field=models.IntegerField(
                blank=True,
                choices=[
                    (0, 'No approval'),
                    (1, 'Team member'),
                    (2, 'Team admin'),
                    (3, 'Org admin'),
                ],
                null=True,
            ),
        ),
    ]
