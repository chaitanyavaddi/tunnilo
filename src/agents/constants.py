"""Slugs the platform's own agents are addressed by.

Here rather than beside the code that creates them: several layers need to
recognise a manager agent, and an entity app is the one place all of them are
allowed to import from.
"""
TASK_MANAGER_SLUG = 'task-manager'
TEAM_MANAGER_SLUG = 'team-manager'


def is_task_manager(agent) -> bool:
    return bool(agent) and agent.is_internal and agent.slug == TASK_MANAGER_SLUG


def is_team_manager(agent) -> bool:
    return bool(agent) and agent.is_internal and agent.slug.startswith(f'{TEAM_MANAGER_SLUG}-')
