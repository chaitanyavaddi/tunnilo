"""The sidebar and rail controls a person actually clicks.

Four of these shipped as buttons with no behaviour at all: the team switcher,
the AGENTS +, Create new, and the rail's add-team tile. They rendered, they
were the right size and colour, and nothing happened when you pressed them.

No status code and no template test catches that. A button whose handler is
missing is indistinguishable from one whose handler works, until something
presses it.
"""
import os, pathlib
from playwright.sync_api import sync_playwright

SP = pathlib.Path(os.environ['SP']) / 'flow'
BASE = 'http://acme.lvh.me:8000'
steps = []
note = lambda ok, label, detail='': (steps.append(ok),
    print(f'{"PASS" if ok else "FAIL"}  {label}' + (f'  — {detail}' if detail else '')))

with sync_playwright() as pw:
    page = pw.chromium.launch().new_page(viewport={'width': 1440, 'height': 900})
    page.set_default_timeout(15000)
    page.goto('http://lvh.me:8000/login/')
    page.fill('input[name=email]', 'dana@acme.test'); page.fill('input[name=password]', 'x')
    page.click('button[type=submit]'); page.wait_for_load_state('networkidle')
    page.goto(f'{BASE}/dashboard/'); page.wait_for_load_state('networkidle')

    # 1 ── team switcher opens and lists teams
    sw = page.locator('button[aria-label="Switch team"]')
    note(sw.count() == 1, 'Team switcher is a real control')
    sw.click(); page.wait_for_timeout(300)
    menu = page.locator('div[role=menu][aria-label=Teams]')
    open_now = menu.is_visible()
    items = menu.locator('button, a').all_inner_texts() if open_now else []
    page.screenshot(path=str(SP / '20-team-switcher.png'))
    note(open_now, 'Team switcher opens', ' / '.join(t.strip() for t in items))
    note(any('New team' in t for t in items), 'Switcher offers New team')

    # 2 ── New team opens the create modal
    page.click('div[role=menu][aria-label=Teams] button:has-text("New team")')
    page.wait_for_timeout(300)
    dialog = page.locator('dialog#new-team')
    open_now = dialog.is_visible()
    page.screenshot(path=str(SP / '21-new-team.png'))
    note(open_now, 'New team opens the modal')
    if open_now:
        page.keyboard.press('Escape')

    # 3 ── switching team from the sidebar
    page.goto(f'{BASE}/dashboard/'); page.wait_for_load_state('networkidle')
    before = page.locator('button[aria-label="Switch team"]').inner_text().strip()
    page.locator('button[aria-label="Switch team"]').click(); page.wait_for_timeout(300)
    others = page.locator('div[role=menu][aria-label=Teams] form button')
    picked = None
    for i in range(others.count()):
        text = others.nth(i).inner_text().strip()
        if text != before:
            picked = text; others.nth(i).click(); break
    page.wait_for_load_state('networkidle')
    after = page.locator('button[aria-label="Switch team"]').inner_text().strip()
    note(picked is not None and after != before, 'Switching team works',
         f'{before!r} -> {after!r}')

    # 4 ── AGENTS "+"
    plus = page.locator('button[aria-label="Add an agent or folder"]')
    note(plus.count() == 1, 'AGENTS + is a real control')
    plus.click(); page.wait_for_timeout(300)
    agent_menu = page.locator('div[role=menu][aria-label="Add an agent or folder"]')
    opts = agent_menu.locator('button').all_inner_texts() if agent_menu.is_visible() else []
    page.screenshot(path=str(SP / '22-agents-plus.png'))
    note(agent_menu.is_visible(), 'AGENTS + opens', ' / '.join(o.strip() for o in opts))

    agents_before = page.locator('aside a[href*="/agents/"]').count()
    agent_menu.locator('button:has-text("New agent")').click()
    page.wait_for_load_state('networkidle')
    note('/agents/' in page.url and page.url.rstrip('/').split('/')[-1] != 'agents',
         'New agent creates one and opens it', page.url)

    # 5 ── Create new
    page.goto(f'{BASE}/dashboard/'); page.wait_for_load_state('networkidle')
    cn = page.locator('button:has-text("Create new")')
    cn.click(); page.wait_for_timeout(300)
    create_menu = page.locator('div[role=menu][aria-label=Create]')
    made = create_menu.locator('button, a').all_inner_texts() if create_menu.is_visible() else []
    page.screenshot(path=str(SP / '23-create-new.png'))
    note(create_menu.is_visible(), 'Create new opens', ' / '.join(m.strip() for m in made))

    # 6 ── rail add-team tile opens the same modal
    tile = page.locator('button[aria-label="Add a team"]')
    note(tile.count() == 1, 'Rail add-team tile is a real control')
    tile.click(); page.wait_for_timeout(300)
    note(page.locator('dialog#new-team').is_visible(), 'Rail add-team opens the modal')

    print(f'\n{sum(1 for s in steps if s)}/{len(steps)} passed')
