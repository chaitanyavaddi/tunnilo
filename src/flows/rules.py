import rules

from teams.rules import is_team_admin, is_team_member


@rules.predicate
def is_pipeline_team_member(user, pipeline):
    if pipeline is None:
        return False
    return is_team_member(user, pipeline.team)


@rules.predicate
def is_pipeline_team_admin(user, pipeline):
    if pipeline is None:
        return False
    return is_team_admin(user, pipeline.team)


@rules.predicate
def is_pipeline_creator(user, pipeline):
    if pipeline is None:
        return False
    return pipeline.created_by_id == user.id


rules.add_perm('flows.view_pipeline',   is_pipeline_team_member | rules.is_superuser)
rules.add_perm('flows.edit_pipeline',   is_pipeline_team_admin | is_pipeline_creator | rules.is_superuser)
rules.add_perm('flows.delete_pipeline', is_pipeline_team_admin | is_pipeline_creator | rules.is_superuser)
