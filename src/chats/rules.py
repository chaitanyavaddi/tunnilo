import rules

from teams.models import TeamMember


@rules.predicate
def is_chat_team_member(user, chat):
    """Access follows the agent's team — same gate as agents.view_agent, so
    nobody can reach a conversation with an agent they cannot see.

    A task's conversation before it has been routed has no agent yet; the
    ticket's own permission is what gates that, and this one declines rather
    than guessing.
    """
    if chat is None or chat.agent_id is None:
        return False
    return TeamMember.objects.filter(team=chat.agent.team, user=user).exists()


@rules.predicate
def is_chat_owner(user, chat):
    if chat is None:
        return False
    return chat.created_by_id == user.id


rules.add_perm('chats.view_chat',    is_chat_owner | is_chat_team_member | rules.is_superuser)
rules.add_perm('chats.send_message', is_chat_owner | is_chat_team_member | rules.is_superuser)
rules.add_perm('chats.delete_chat',  is_chat_owner | rules.is_superuser)
