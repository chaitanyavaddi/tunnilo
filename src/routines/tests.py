"""Routine flow editor — schemas and step service."""
from datetime import time

from django.contrib.auth import get_user_model
from django.test import TestCase

from agents.models import Agent
from orgs.models import OrgMember, Organization
from routines.models import Routine, RoutineStep
from routines.schemas import AddStepData, StepUpdateData, TriggerUpdateData
from routines.service import RoutineService, RoutineStepService, RoutineTriggerService
from teams.models import Team, TeamMember


User = get_user_model()


class RoutineFlowTests(TestCase):

    def setUp(self):
        self.org = Organization.objects.create(name='Acme', subdomain='acme-rt')
        self.user = User.objects.create_user(email='ravi@acme.test', password='x', name='Ravi')
        OrgMember.objects.create(org=self.org, user=self.user, role=OrgMember.Role.OWNER)
        self.team = Team.objects.create(org=self.org, name='QA', slug='qa')
        TeamMember.objects.create(team=self.team, user=self.user)
        self.agent = Agent.objects.create(
            org=self.org, team=self.team, owner=self.user,
            name='QA agent', slug='qa-agent',
            role='QA', goal='Find failures', status=Agent.Status.LIVE,
        )
        self.routine = RoutineService.create(self.org, self.team, self.user, 'Daily QA')

    def test_add_task_and_wait_steps(self):
        work = RoutineStepService.add(self.routine, RoutineStep.Kind.WORK)
        wait = RoutineStepService.add(self.routine, RoutineStep.Kind.WAIT)
        self.assertEqual(work.order, 0)
        self.assertEqual(wait.order, 1)
        self.assertTrue(work.is_work)
        self.assertTrue(wait.is_wait)
        self.assertEqual(wait.wait_amount, 2)

    def test_update_work_step_agents_and_prompt(self):
        step = RoutineStepService.add(self.routine, RoutineStep.Kind.WORK)
        data = StepUpdateData(
            title='Pull failures', instructions='From last night',
            produces='Failure list', coordination_notes='QA owns the dig',
            agent_ids=[self.agent.pk], wait_amount=None, wait_unit='hours',
        )
        RoutineStepService.update(step, data)
        step.refresh_from_db()
        self.assertEqual(step.produces, 'Failure list')
        self.assertEqual(step.agent_id, self.agent.pk)
        self.assertEqual(step.coordination_notes, 'QA owns the dig')
        self.assertEqual([a.pk for a in step.assigned_agents], [self.agent.pk])

    def test_update_wait_clears_agents(self):
        step = RoutineStepService.add(self.routine, RoutineStep.Kind.WAIT)
        data = StepUpdateData(
            title='', instructions='', produces='', coordination_notes='',
            agent_ids=[self.agent.pk], wait_amount=3, wait_unit='days',
        )
        RoutineStepService.update(step, data)
        step.refresh_from_db()
        self.assertIsNone(step.agent_id)
        self.assertEqual(step.wait_amount, 3)
        self.assertEqual(step.wait_unit, 'days')
        self.assertEqual(step.title, 'Wait 3 days')

    def test_delete_resequences(self):
        a = RoutineStepService.add(self.routine, RoutineStep.Kind.WORK)
        b = RoutineStepService.add(self.routine, RoutineStep.Kind.WORK)
        c = RoutineStepService.add(self.routine, RoutineStep.Kind.WORK)
        RoutineStepService.delete(b)
        orders = list(self.routine.steps.order_by('order').values_list('order', 'pk'))
        self.assertEqual([o for o, _ in orders], [0, 1])
        self.assertEqual([pk for _, pk in orders], [a.pk, c.pk])

    def test_reorder_up_and_down(self):
        a = RoutineStepService.add(self.routine, RoutineStep.Kind.WORK)
        b = RoutineStepService.add(self.routine, RoutineStep.Kind.WORK)
        RoutineStepService.move(b, 'up')
        self.assertEqual(
            list(self.routine.steps.order_by('order').values_list('pk', flat=True)),
            [b.pk, a.pk],
        )
        RoutineStepService.move(b, 'down')
        self.assertEqual(
            list(self.routine.steps.order_by('order').values_list('pk', flat=True)),
            [a.pk, b.pk],
        )

    def test_trigger_schedule_weekdays(self):
        data = TriggerUpdateData(
            trigger_kind=Routine.TriggerKind.SCHEDULE,
            schedule_time=time(7, 0),
            schedule_weekdays=[0, 1, 2, 3, 4],
            schedule_timezone='Asia/Kolkata',
            slack_match='mention',
            post_channel_id='',
            post_channel_name='',
        )
        RoutineTriggerService.update(self.routine, data)
        self.routine.refresh_from_db()
        self.assertEqual(self.routine.schedule_weekdays, '0,1,2,3,4')
        self.assertEqual(self.routine.schedule_kind, 'weekly')
        self.assertIn('Weekdays', self.routine.trigger_label)

    def test_trigger_both_keeps_schedule_and_slack(self):
        class Post(dict):
            def getlist(self, key):
                v = self.get(key, [])
                return v if isinstance(v, list) else [v]
        post = Post({
            'schedule_time': '09:00',
            'schedule_weekdays': ['0', '1', '2', '3', '4', '5', '6'],
            'schedule_timezone': 'UTC',
            'slack_on_demand': '1',
        })
        data = TriggerUpdateData.from_post(post)
        RoutineTriggerService.update(self.routine, data)
        self.routine.refresh_from_db()
        self.assertTrue(self.routine.is_both_trigger)
        self.assertTrue(self.routine.uses_schedule)
        self.assertTrue(self.routine.uses_slack)
        self.assertEqual(self.routine.cron_expression, '0 9 * * *')
        self.assertIn('on demand from Slack', self.routine.trigger_label)

    def test_trigger_slack_toggle_off_is_schedule_only(self):
        self.routine.trigger_kind = Routine.TriggerKind.BOTH
        self.routine.save()
        class Post(dict):
            def getlist(self, key):
                v = self.get(key, [])
                return v if isinstance(v, list) else [v]
        data = TriggerUpdateData.from_post(Post({
            'schedule_time': '07:00',
            'schedule_weekdays': ['0', '1', '2', '3', '4'],
            'schedule_timezone': 'UTC',
            'slack_on_demand': '0',
        }))
        RoutineTriggerService.update(self.routine, data)
        self.routine.refresh_from_db()
        self.assertTrue(self.routine.is_schedule_trigger)
        self.assertFalse(self.routine.uses_slack)

    def test_reorder_by_ids(self):
        a = RoutineStepService.add(self.routine, RoutineStep.Kind.WORK)
        b = RoutineStepService.add(self.routine, RoutineStep.Kind.WORK)
        c = RoutineStepService.add(self.routine, RoutineStep.Kind.WORK)
        RoutineStepService.reorder(self.routine, [c.pk, a.pk, b.pk])
        self.assertEqual(
            list(self.routine.steps.order_by('order').values_list('pk', flat=True)),
            [c.pk, a.pk, b.pk],
        )

    def test_add_step_schema_rejects_unknown_kind(self):
        self.assertFalse(AddStepData(kind='approval').is_valid())
        self.assertTrue(AddStepData(kind='work').is_valid())
        self.assertTrue(AddStepData(kind='wait').is_valid())

    def test_create_stores_goal(self):
        r = RoutineService.create(
            self.org, self.team, self.user, 'Digest', goal='Ship a weekly digest')
        self.assertEqual(r.goal, 'Ship a weekly digest')
        self.assertEqual(r.status, Routine.Status.PAUSED)

    def test_publish_requires_work_step_and_cron(self):
        errors = RoutineService.publish_errors(self.routine)
        self.assertTrue(any('Task step' in e for e in errors))
        RoutineStepService.add(self.routine, RoutineStep.Kind.WORK)
        errors = RoutineService.publish_errors(self.routine)
        self.assertTrue(any('schedule' in e.lower() for e in errors))

    def test_publish_and_pause_sync_django_q_schedule(self):
        from django_q.models import Schedule
        from orchestration.routine_scheduling import RoutineScheduler

        RoutineStepService.add(self.routine, RoutineStep.Kind.WORK)
        data = TriggerUpdateData(
            trigger_kind=Routine.TriggerKind.SCHEDULE,
            schedule_time=time(9, 0),
            schedule_weekdays=[0, 1, 2, 3, 4, 5, 6],
            schedule_timezone='UTC',
            slack_match='mention',
            post_channel_id='',
            post_channel_name='',
        )
        RoutineTriggerService.update(self.routine, data)
        self.routine.refresh_from_db()

        RoutineService.publish(self.routine, actor=self.user)
        self.routine.refresh_from_db()
        self.assertTrue(self.routine.is_active)
        name = RoutineScheduler.name_for(self.routine)
        self.assertTrue(Schedule.objects.filter(name=name).exists())
        self.assertIsNotNone(self.routine.next_run_at)

        RoutineService.pause(self.routine, actor=self.user)
        self.routine.refresh_from_db()
        self.assertFalse(self.routine.is_active)
        self.assertFalse(Schedule.objects.filter(name=name).exists())

    def test_runner_creates_task_for_first_work_step(self):
        from routines.runner import RoutineRunner
        from tasks.models import TunnelTask

        step = RoutineStepService.add(self.routine, RoutineStep.Kind.WORK)
        step.title = 'Research topic'
        step.instructions = 'Look into X'
        step.produces = 'Research notes'
        step.save()

        run = RoutineRunner.start(self.routine, actor=self.user)
        self.assertEqual(run.status, 'running')
        task = TunnelTask.objects.filter(routine_run=run).first()
        self.assertIsNotNone(task)
        self.assertEqual(task.routine_step_id, step.pk)
        self.assertEqual(task.origin, 'routine')
        self.assertIn('Look into X', task.raw_text)
