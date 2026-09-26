"""Assign a task in the browser and watch the agent actually answer it.

This is the part a status code cannot tell you anything about: the task
manager has to route (or honour the pick), the flow has to advance on a
worker, and the reply has to land in the transcript the pane is showing.
"""
import os, pathlib, time
from playwright.sync_api import sync_playwright

SP = pathlib.Path(os.environ['SP']) / 'flow'
BASE = 'http://acme.lvh.me:8000'
steps = []
note = lambda ok, label, detail='': (steps.append(ok),
    print(f'{"PASS" if ok else "FAIL"}  {label}' + (f'  — {detail}' if detail else '')))

with sync_playwright() as pw:
    page = pw.chromium.launch().new_page(viewport={'width': 1440, 'height': 900})
    page.set_default_timeout(20000)
    errors = []
    page.on('response', lambda r: r.status >= 500 and errors.append(f'{r.status} {r.url}'))
    shot = lambda n: page.screenshot(path=str(SP / f'{n}.png'))

    page.goto('http://lvh.me:8000/login/')
    page.fill('input[name=email]', 'dana@acme.test'); page.fill('input[name=password]', 'x')
    page.click('button[type=submit]'); page.wait_for_load_state('networkidle')

    # ── open Tasks and the create modal ──────────────────────────────
    page.goto(f'{BASE}/tasks/'); page.wait_for_load_state('networkidle')
    page.click('button:has-text("New task")')
    page.wait_for_timeout(400)
    modal_open = page.locator('#new-task').evaluate('d => d.open')
    shot('11-task-modal')
    note(modal_open, 'Create-task modal opens')

    page.fill('#new-task input[name=title]', 'Why was I charged twice in March?')
    page.fill('#new-task textarea[name=description]',
              'A customer says they see two identical charges on 14 March. Explain what happened.')

    # ── pick agents explicitly; coordination notes must appear at two ──
    # sr-only inputs: check them directly and fire the change hx-on listens for.
    choose = page.locator('#new-task input[name=mode][value=choose]')
    choose.check(force=True); choose.dispatch_event('change')
    page.wait_for_timeout(250)
    boxes = page.locator('#new-task input[name=agents]')
    n = boxes.count()
    note(n > 0, 'Agent picker lists this team\'s agents', f'{n} agents')

    notes_box = page.locator('#new-task textarea[name=coordination_notes]')
    boxes.nth(0).check(force=True); boxes.nth(0).dispatch_event('change')
    page.wait_for_timeout(250)
    hidden_at_one = not notes_box.is_visible()

    if n > 1:
        boxes.nth(1).check(force=True); boxes.nth(1).dispatch_event('change')
        page.wait_for_timeout(250)
        shown_at_two = notes_box.is_visible()
    else:
        shown_at_two = None
    shot('12-coordination-notes')
    note(hidden_at_one and (shown_at_two is not False),
         'Coordination notes appear only with 2+ agents',
         f'hidden at 1: {hidden_at_one}, shown at 2: {shown_at_two}')

    if n > 1:
        boxes.nth(1).uncheck(force=True); boxes.nth(1).dispatch_event('change')
        page.wait_for_timeout(250)

    page.click('#new-task button:has-text("Create task")')
    page.wait_for_load_state('networkidle')
    shot('13-task-created')
    created = 'Why was I charged twice' in page.content()
    note(created, 'Create a task', page.url)

    # ── the agent has to actually answer ─────────────────────────────
    print('\nwaiting for the agent to reply (real LLM call)...')
    # Assert the TRANSCRIPT GREW, not that the agent's name appears somewhere.
    # Its name is in the sidebar and in the Agents property before anything has
    # happened, which made earlier versions of this pass "after 0s" against a
    # task nobody had answered.
    def transcript():
        return page.locator('aside[aria-label="Task detail"]').inner_text()

    before = transcript()
    replied, waited = False, 0
    while waited < 240:
        time.sleep(8); waited += 8
        page.reload(); page.wait_for_load_state('networkidle')
        now = transcript()
        if len(now) > len(before) + 80:
            replied = True
            break
    shot('14-agent-replied')
    note(replied, 'Agent participates in the task',
         f'transcript grew after {waited}s' if replied else f'nothing after {waited}s')

    print('\n' + '-' * 50)
    if errors:
        print('5xx seen:', *dict.fromkeys(errors), sep='\n  ')
    print(f'{sum(1 for s in steps if s)}/{len(steps)} passed')
