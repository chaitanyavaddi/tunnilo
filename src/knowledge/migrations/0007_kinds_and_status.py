"""One kind and one status for every source.

`source_type` mixed what a source is with what format a file was in, and
`fetch_status` only covered web links. Both become `kind` and `status`; the
CrewAI embedder fields, which nothing ever read, go.
"""
from django.db import migrations, models

_KIND = {'string': 'text', 'url': 'page', 'website': 'website'}
_STATUS = {'': 'ready', 'pending': 'queued', 'ready': 'ready', 'failed': 'failed'}


def forwards(apps, schema_editor):
    Source = apps.get_model('knowledge', 'KnowledgeSource')
    for source in Source.objects.all():
        source.kind = _KIND.get(source.source_type, 'file')
        source.status = _STATUS.get(source.fetch_status, 'ready')
        if source.kind == 'text' and not source.extracted_text:
            source.extracted_text = source.content
        source.save(update_fields=['kind', 'status', 'extracted_text'])


class Migration(migrations.Migration):

    dependencies = [('knowledge', '0006_refresh_schedule')]

    operations = [
        migrations.AddField('knowledgesource', 'kind', models.CharField(
            choices=[('text', 'Text'), ('file', 'File'), ('page', 'Web page'),
                     ('website', 'Website'), ('youtube', 'YouTube')],
            default='text', max_length=10)),
        migrations.AddField('knowledgesource', 'status', models.CharField(
            choices=[('draft', 'Draft'), ('queued', 'Queued'), ('processing', 'Processing'),
                     ('ready', 'Ready'), ('failed', 'Failed')],
            default='ready', max_length=12)),
        migrations.RunPython(forwards, migrations.RunPython.noop),
        migrations.RenameField('knowledgesource', 'file_url', 'url'),
        migrations.RenameField('knowledgesource', 'fetch_error', 'error'),
        migrations.RenameField('knowledgesource', 'fetched_at', 'processed_at'),
        migrations.RemoveField('knowledgesource', 'source_type'),
        migrations.RemoveField('knowledgesource', 'fetch_status'),
        migrations.RemoveField('knowledgesource', 'max_pages'),
        migrations.RemoveField('knowledgesource', 'embedder_provider'),
        migrations.RemoveField('knowledgesource', 'embedder_config'),
        migrations.RemoveField('knowledgesource', 'collection_name'),
        migrations.AddField('knowledgesource', 'page_urls', models.JSONField(blank=True, default=list)),
        migrations.AddField('knowledgesource', 'markdown_key', models.CharField(blank=True, default='', max_length=500)),
        migrations.AddField('knowledgesource', 'progress', models.CharField(blank=True, default='', max_length=200)),
        migrations.AddField('knowledgesource', 'provider', models.CharField(blank=True, default='', max_length=20)),
        migrations.AddField('knowledgesource', 'credits_used', models.PositiveIntegerField(default=0)),
        migrations.AddField('knowledgesource', 'draft_context', models.CharField(blank=True, default='', max_length=80)),
        migrations.AlterField('knowledgesource', 'content', models.TextField(
            blank=True, default='', help_text='What was pasted, for a text source.')),
        migrations.AlterField('knowledgesource', 'url', models.URLField(blank=True, default='', max_length=2000)),
        migrations.AddIndex('knowledgesource', models.Index(fields=['org', 'status'], name='knowledge_org_status_idx')),
    ]
