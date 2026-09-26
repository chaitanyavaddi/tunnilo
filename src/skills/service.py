from django.utils.text import slugify

from core.html_text import HtmlToMarkdown
from core.naming import AutoName
from skills.models import Skill

# What the `+` makes before anyone has typed a name. Renamed in the editor's
# own title field, which is where the person already is.
NEW_SKILL = 'New skill'


class SkillService:
    @staticmethod
    def get_skills(org):
        return Skill.objects.filter(org=org).order_by('name')

    @staticmethod
    def name_taken(org, name: str) -> bool:
        return Skill.objects.filter(org=org, slug=slugify(name)).exists()

    @staticmethod
    def create_skill(org, user, data):
        return Skill.objects.create(
            org=org,
            name=data.name,
            slug=slugify(data.name),
            description=data.description,
            created_by=user,
        )

    @staticmethod
    def create_draft(org, user) -> Skill:
        """A nameless, empty skill, made in one click from a `+`.

        Draft because it is: nothing has been written yet, and a skill with no
        body must never reach a prompt.
        """
        rows = Skill.objects.filter(org=org)
        name = AutoName.next(NEW_SKILL, rows.values_list('name', flat=True))
        slug = AutoName.unique_slug(slugify(name), rows.values_list('slug', flat=True))
        return Skill.objects.create(
            org=org, name=name, slug=slug,
            description='', markdown_body='', body_html='',
            status=Skill.Status.DRAFT, created_by=user,
        )

    @staticmethod
    def autosave(skill, *, title, body_html=None, markdown=None,
                 description=None, status=None) -> Skill:
        """One keystroke-driven write.

        Two ways in, one pair of columns. Whichever form was edited is the
        source and the other is derived from it, so the two can never drift
        into the agent reading something the author never wrote:

          * `body_html` — the rich editor. Markdown is derived.
          * `markdown`  — the markdown editor. HTML is derived.

        `markdown_body` is the one form a prompt ever sees.

        The slug is deliberately left alone: it is what every agent already
        linked to this skill resolves through, and renaming a thing should not
        silently detach it from everything that uses it.
        """
        skill.name = (title or '').strip()[:64] or skill.name
        if markdown is not None:
            from core.markdown import render_markdown
            skill.markdown_body = markdown
            skill.body_html = render_markdown(markdown) if markdown.strip() else ''
        else:
            skill.body_html = body_html or ''
            skill.markdown_body = HtmlToMarkdown.convert(skill.body_html)
        if description is not None:
            skill.description = description.strip()[:1024]
        if status is not None:
            skill.status = status
        skill.save(update_fields=['name', 'body_html', 'markdown_body',
                                  'description', 'status', 'updated_at'])
        return skill

    @staticmethod
    def update_skill(skill, data):
        skill.name          = data.name
        skill.description    = data.description
        skill.markdown_body   = data.markdown_body
        skill.license          = data.license
        skill.compatibility      = data.compatibility
        skill.version             = data.version
        skill.allowed_tools         = data.allowed_tools
        skill.save()
        return skill
