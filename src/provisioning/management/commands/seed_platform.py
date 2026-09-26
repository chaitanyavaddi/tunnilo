from django.core.management.base import BaseCommand

from provisioning.defaults import PlatformDefaults
from provisioning.service import PlatformService
from teams.models import Team


class Command(BaseCommand):
    help = ("Provision every org's platform defaults — the Task Manager, one "
            "manager per team, their playbooks, the crew definitions and each "
            "member's routing roster. Idempotent: safe to run on every deploy.")

    def add_arguments(self, parser):
        parser.add_argument('--org', dest='subdomain', default=None,
                            help='Limit to one org, by subdomain.')
        parser.add_argument('--refresh-crews', action='store_true', help=(
            'Put every crew brief back to the platform default, DISCARDING any '
            'tuning an admin has done. Needed after a deploy that gives a crew '
            'a new option: a brief written before it existed never mentions '
            'it, so the crew cannot choose it.'))

    def handle(self, *args, **options):
        orgs = Organization.objects.all()
        if options['subdomain']:
            orgs = orgs.filter(subdomain=options['subdomain'])

        for org in orgs:
            if not Team.objects.filter(org=org).exists():
                self.stdout.write(self.style.WARNING(
                    f'{org.subdomain}: no team yet — skipped'))
                continue

            agents = PlatformDefaults.platform_agents(org)
            crews = (PlatformService.refresh_crews(org) if options['refresh_crews']
                     else PlatformDefaults.crews(org))
            # The routing crew and the introductions panel used to be seeded
            # here as hidden AgentGroup rows, one per member. Both are now
            # assembled from a CrewSpec at the moment they run, so there is
            # nothing left to seed and nothing left to go stale.

            self.stdout.write(self.style.SUCCESS(
                f'{org.subdomain}: {len(agents)} platform agent(s), '
                f'{len(crews)} crew definition(s)'
                f'{" (restored)" if options["refresh_crews"] else ""}, '
                f'{len(members)} routing roster(s)'))
