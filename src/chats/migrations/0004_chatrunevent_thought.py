# Generated manually for ChatRunEvent.Kind.THOUGHT

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('chats', '0003_chatrun_operation_chatrun_source_and_more'),
    ]

    operations = [
        migrations.AlterField(
            model_name='chatrunevent',
            name='kind',
            field=models.CharField(
                choices=[
                    ('status', 'Status'),
                    ('tool_call', 'Tool call'),
                    ('thought', 'Thought'),
                    ('error', 'Error'),
                ],
                max_length=20,
            ),
        ),
    ]
