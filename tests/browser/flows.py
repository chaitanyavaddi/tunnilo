"""Drive the real app in a real browser.

Every assertion is about what a person can see and click, not a status code —
the point of this pass is the things a 200 hides.
"""
import os, pathlib, time
from playwright.sync_api import sync_playwright

SP = pathlib.Path(os.environ['SP']) / 'flow'
BASE, MAIN = 'http://acme.lvh.me:8000', 'http://lvh.me:8000'
steps, errors = [], []


def note(ok, label, detail=''):
    steps.append((ok, label))
    print(f'{"PASS" if ok else "FAIL"}  {label}' + (f'  — {detail}' if detail else ''))


with sync_playwright() as pw:
    page = pw.chromium.launch().new_page(viewport={'width': 1440, 'height': 900})
    page.set_default_timeout(20000)
    page.on('pageerror', lambda e: errors.append(f'pageerror: {e}'))
    page.on('console', lambda m: m.type == 'error' and errors.append(f'console: {m.text}'))
    page.on('response', lambda r: r.status >= 500 and errors.append(f'HTTP {r.status} {r.url}'))
    shot = lambda n: page.screenshot(path=str(SP / f'{n}.png'))

    # 1 ── sign in
    page.goto(f'{MAIN}/login/')
    page.fill('input[name=email]', 'dana@acme.test')
    page.fill('input[name=password]', 'x')
    page.click('button[type=submit]')
    page.wait_for_load_state('networkidle')
    note(page.url != f'{MAIN}/login/', 'Sign in', page.url)

    # 2 ── home brief
    page.goto(f'{BASE}/dashboard/'); page.wait_for_load_state('networkidle')
    h1 = page.locator('h1').first.inner_text().replace('\n', ' ')
    shot('02-home')
    note('Your agents' in h1, 'Home brief renders', h1[:64])

    # 3 ── create a team (modal from the rail)
    page.goto(f'{BASE}/dashboard/'); page.wait_for_load_state('networkidle')
    page.locator('button[aria-label="Add a team"]').click()
    page.wait_for_timeout(300)
    dialog = page.locator('dialog#new-team')
    dialog.locator('input[name=name]').fill('Support Team')
    dialog.locator('textarea[name=bio]').fill('Answers customer questions about billing and accounts.')
    dialog.locator('button:has-text("Create team")').click()
    page.wait_for_load_state('networkidle')
    page.goto(f'{BASE}/org/teams/'); page.wait_for_load_state('networkidle')
    shot('03-teams')
    note(page.locator('text=Support Team').count() > 0, 'Create a team')

    # 3b ── the row menu is hx-live state; prove it opens
    menu = page.locator('[data-open]').first
    was = menu.get_attribute('data-open')
    menu.locator('button[aria-haspopup=menu]').click()
    page.wait_for_timeout(250)
    now = menu.get_attribute('data-open')
    shot('03b-menu-open')
    note(was == 'false' and now == 'true', 'Row menu opens (hx-live)', f'{was} -> {now}')
    page.keyboard.press('Escape')

    # 4 ── open the team, switch to it
    page.click('a[href="/teams/support-team/"]')
    page.wait_for_load_state('networkidle')
    shot('04-team-detail')
    note(page.locator('h1').first.inner_text() == 'Support Team', 'Team detail page')

    page.click('button:has-text("Switch to this team")')
    page.wait_for_load_state('networkidle')
    page.goto(f'{BASE}/dashboard/'); page.wait_for_load_state('networkidle')
    sidebar_team = page.locator('aside button').first.inner_text().strip()
    shot('04b-switched')
    note('Support' in sidebar_team, 'Switch team', f'sidebar says {sidebar_team!r}')

    # 5 ── create an agent
    page.goto(f'{BASE}/agents/'); page.wait_for_load_state('networkidle')
    shot('05-agents-empty')
    page.click('button:has-text("Create an agent")')
    page.wait_for_load_state('networkidle')
    on_detail = '/agents/' in page.url and page.url.rstrip('/').split('/')[-1] not in ('agents',)
    shot('06-agent-new')
    note(on_detail, 'Create an agent', page.url)

    agent_url = page.url.split('?')[0]

    # 6 ── configure it (autosave, no Save button)
    page.fill('input[name=name]', 'Billing helper')
    page.locator('input[name=role]').fill('Billing support')
    page.locator('textarea[name=goal]').fill(
        'Answer billing questions using the current pricing notes. Say plainly when you do not know.')
    page.locator('textarea[name=goal]').blur()
    page.wait_for_timeout(1500)
    page.reload(); page.wait_for_load_state('networkidle')
    saved_name = page.locator('input[name=name]').input_value()
    saved_goal = page.locator('textarea[name=goal]').input_value()
    shot('07-agent-configured')
    note(saved_name == 'Billing helper' and 'pricing notes' in saved_goal,
         'Agent config autosaves', f'name={saved_name!r}')

    # 7 ── add an operation
    page.click('button:has-text("Add operation")')
    page.wait_for_timeout(300)
    page.fill('#new-operation input[name=name]', 'Explain a charge')
    page.click('#new-operation button:has-text("Create operation")')
    page.wait_for_load_state('networkidle')
    on_editor = '/agents/ops/' in page.url
    shot('08-operation-editor')
    note(on_editor, 'Create an operation', page.url)

    if on_editor:
        page.fill('input[name=description]', 'When someone asks why they were charged something.')
        page.locator('input[name=description]').blur()
        page.wait_for_timeout(1200)
        page.reload(); page.wait_for_load_state('networkidle')
        nm = page.locator('input[name=name]').input_value()
        wh = page.locator('input[name=description]').input_value()
        shot('09-operation-saved')
        note(nm == 'Explain a charge' and wh.startswith('When someone asks'),
             'Operation autosaves', f'{nm!r} / {wh[:34]!r}')

        checks = page.locator('text=Has a "when to use" line').count()
        note(checks > 0, 'Checks card present')

    # 8 ── back to the agent, publish it
    page.goto(agent_url); page.wait_for_load_state('networkidle')
    ops_count = page.locator('text=Explain a charge').count()
    note(ops_count > 0, 'Operation shows on the agent page')
    page.click('button:has-text("Publish")'); page.wait_for_load_state('networkidle')
    live = page.locator('text=Live').count() > 0
    shot('10-agent-live')
    note(live, 'Publish the agent')

    print('\n--- browser flow done ---')
    if errors:
        print('Errors seen:')
        for e in dict.fromkeys(errors):
            print('  ', e[:150])
    print(f'\n{sum(1 for ok, _ in steps if ok)}/{len(steps)} passed')
