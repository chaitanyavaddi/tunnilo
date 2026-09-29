"""Migrate elevated IntegrationTool approvals into sparse exceptions."""

from django.db import migrations


def forwards_migrate_elevated_approvals(apps, schema_editor):
    """Keep intentional floors (team admin+); drop mass WRITE→member defaults."""
    IntegrationTool = apps.get_model('tools', 'IntegrationTool')
    IntegrationActionPolicy = apps.get_model('tools', 'IntegrationActionPolicy')

    # Team admin (2) and Org admin (3) only — Team member (1) was the old
    # risk-default for every write action and must not become exceptions.
    seen = set()
    for tool in IntegrationTool.objects.filter(approval__gte=2).iterator():
        key = (tool.integration_id, tool.slug)
        if key in seen:
            existing = IntegrationActionPolicy.objects.filter(
                integration_id=tool.integration_id, action_slug=tool.slug,
            ).first()
            if existing and tool.approval > existing.approval:
                existing.approval = tool.approval
                existing.save(update_fields=['approval'])
            continue
        seen.add(key)
        IntegrationActionPolicy.objects.update_or_create(
            integration_id=tool.integration_id,
            action_slug=tool.slug,
            defaults={
                'action_name': tool.name or tool.slug,
                'approval': tool.approval,
                'approver_id': tool.approver_id,
                'orphaned': False,
            },
        )

    IntegrationTool.objects.filter(approval__gt=0).update(approval=0)
    IntegrationTool.objects.filter(is_enabled=False).update(is_enabled=True)


def backwards_noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('tools', '0003_action_policy_sparse_approvals'),
    ]

    operations = [
        migrations.RunPython(forwards_migrate_elevated_approvals, backwards_noop),
    ]
