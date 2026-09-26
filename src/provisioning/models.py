"""The platform's own definitions, per organisation.

The agents already exist as rows — `agents.Agent`, flagged internal — so they
have been editable all along. What was not editable is what the crews they sit
in are *asked*: the routing brief, the execution brief, the shape of the answer
each has to give. Those lived in Python, which meant one org could not be tuned
without retuning everybody.

A row here is one crew's brief for one org. `provisioning.blueprints` is the
factory setting it is seeded from; the row is what actually runs.
"""
from django.db import models

from core.models import BaseModel


class CrewDefinition(BaseModel):
    """One platform crew's goal, brief and output contract, for one org."""

    class Key(models.TextChoices):
        ROUTING   = 'routing',   'Routing — who should take this'
        EXECUTION = 'execution', 'Execution — do the work'
        INTRODUCTION = 'introduction', 'Introductions — what this is and who is here'

    org = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='crew_definitions')
    key = models.CharField(max_length=20, choices=Key.choices)

    name = models.CharField(max_length=200)
    goal = models.TextField(help_text='What this crew exists to achieve.')
    instruction = models.TextField(
        help_text='The brief the crew is given. Written as prose — the request '
                  'itself and the roster are composed around it at run time.')
    expected_output = models.TextField(
        help_text="The contract the crew's answer has to meet. Changing the "
                  'JSON shape here will stop the step reading the answer.')

    is_active = models.BooleanField(
        default=True,
        help_text='Off falls back to the platform default for this crew.')

    class Meta:
        ordering = ['org', 'key']
        unique_together = ('org', 'key')

    def __str__(self):
        return f'{self.name} — {self.org}'
