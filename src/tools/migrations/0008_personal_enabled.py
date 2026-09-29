from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('tools', '0007_shared_lane'),
    ]

    operations = [
        migrations.AddField(
            model_name='integration',
            name='personal_enabled',
            field=models.BooleanField(default=True),
        ),
    ]
