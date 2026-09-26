# Frontend: rebuild from scratch

## Start clean
Delete the existing UI completely before building: all current templates, template tags used only by them, UI views/forms, static CSS and JS, and the old Tailwind config/palette. Do not port or reuse old markup. Keep only what is not UI (settings, auth, integrations, business logic), and refactor models separately as described in `DECISIONS.md`.

The new UI is built only from `design/boards/*.dc.html`, `design/screenshots/`, `design/DECISIONS.md` and the tokens in this folder.

## Template engine
django-cotton compiles to Django's template language. Render all new pages with the `DjangoTemplates` backend with cotton enabled. Do not use cotton tags in Jinja2 templates. If Jinja2 is no longer needed after the rebuild, remove it.

## Folder structure

```
templates/
├── base.html                      # <html>, <head>, fonts, CSS/JS includes, {% block body %}
├── cotton/                        # every reusable component (COTTON_DIR)
│   ├── primitives/                # smallest building blocks, no domain knowledge
│   │   ├── icon.html              # <c-primitives.icon name="tasks" size="15" />
│   │   ├── button.html            # variant: primary | secondary | ghost | danger; size: sm | md
│   │   ├── icon_button.html       # requires label (aria-label)
│   │   ├── pill.html              # tone: neutral | brand | success | amber | danger; optional dot
│   │   ├── count_chip.html
│   │   ├── status_dot.html
│   │   ├── avatar.html            # initials + color
│   │   ├── agent_mark.html        # robot on accent-soft tile; size: 18 | 32 | 44
│   │   ├── switch.html            # role="switch"
│   │   ├── input.html
│   │   ├── textarea.html
│   │   ├── select.html            # soft field with chevron (Alpine dropdown)
│   │   ├── kbd.html
│   │   ├── divider.html
│   │   └── spinner.html
│   ├── components/                # generic composites built from primitives
│   │   ├── common/
│   │   │   ├── card.html          # slots: header (title, count, actions), body
│   │   │   ├── stat_card.html
│   │   │   ├── tabs.html          # + tab.html
│   │   │   ├── tab.html
│   │   │   ├── menu.html          # vertical three-dot menu; slot: items
│   │   │   ├── menu_item.html
│   │   │   ├── dropdown.html
│   │   │   ├── modal.html
│   │   │   ├── empty_state.html
│   │   │   ├── breadcrumb.html
│   │   │   ├── search_field.html
│   │   │   ├── segmented.html     # 7 days / 30 days / All time
│   │   │   ├── ivory_card.html    # Tunnilo proposes, you decide
│   │   │   └── news_card.html     # white card + NEW pill
│   │   ├── table/
│   │   │   ├── table.html         # slot: head, rows
│   │   │   ├── head.html
│   │   │   ├── row.html           # 52px row, optional selected
│   │   │   └── cell_two_line.html # tile + title + subtitle
│   │   ├── form/
│   │   │   ├── prop_row.html      # label + icon left, value right (field, select or text)
│   │   │   ├── textarea_row.html  # 3-line textarea row
│   │   │   └── section_label.html # 11px uppercase
│   │   ├── chat/
│   │   │   ├── message.html       # author, time, operation used, body
│   │   │   ├── tool_call.html
│   │   │   ├── approval_card.html
│   │   │   ├── day_divider.html
│   │   │   └── composer.html
│   │   └── timeline/
│   │       └── item.html
│   ├── layouts/                   # the app shell
│   │   ├── app_shell.html         # frame + rail + panel; slots: sidebar, main, pane
│   │   ├── rail.html
│   │   ├── sidebar.html
│   │   ├── sidebar_nav_item.html
│   │   ├── sidebar_folder.html
│   │   ├── sidebar_agent.html
│   │   ├── topbar.html            # slots: left (breadcrumb), right (actions)
│   │   ├── page_content.html      # 20px/24px padding, 16px gaps
│   │   └── right_pane.html        # width: 380 | 420 | 440 | 320; optional tabs
│   └── features/                  # domain composites, one folder per domain
│       ├── agents/
│       │   ├── agent_header.html
│       │   ├── agent_stats.html
│       │   ├── operations_card.html
│       │   ├── operation_row.html
│       │   ├── recent_runs_card.html
│       │   ├── config_pane.html
│       │   ├── test_chat_pane.html
│       │   ├── activity_pane.html
│       │   └── session_detail.html
│       ├── operations/
│       │   ├── editor_header.html      # name, on/off, 1 of N, prev/next
│       │   ├── when_to_use.html
│       │   ├── instructions_editor.html
│       │   ├── reference_chip.html
│       │   ├── reference_picker.html
│       │   ├── tool_card.html
│       │   ├── operation_pane.html     # Tools / Knowledge / Approvals tabs
│       │   └── checks.html
│       ├── tasks/
│       │   ├── task_toolbar.html
│       │   ├── task_section.html       # one status section
│       │   ├── task_row.html
│       │   ├── task_pane.html
│       │   ├── task_properties.html
│       │   ├── suggestion_card.html
│       │   ├── create_modal.html
│       │   ├── coordination_notes.html
│       │   ├── kanban_column.html
│       │   └── kanban_card.html
│       ├── routines/
│       │   ├── routine_list_item.html
│       │   ├── routine_header.html
│       │   ├── flow_trigger.html
│       │   ├── flow_step.html
│       │   ├── flow_connector.html
│       │   ├── flow_finish.html
│       │   ├── schedule_pane.html
│       │   └── run_row.html
│       └── home/
│           ├── brief_card.html
│           ├── next_up_card.html
│           ├── agents_card.html
│           └── lately_card.html
├── pages/                         # one template per route; only composes components
│   ├── home/index.html
│   ├── tasks/list.html
│   ├── tasks/board.html
│   ├── routines/detail.html
│   ├── agents/detail.html
│   ├── operations/editor.html
│   └── ui/gallery.html            # every primitive and component, all variants
└── partials/                      # HTMX responses (fragments), named with a leading underscore
    ├── agents/_config_field.html
    ├── agents/_operation_row.html
    ├── tasks/_row.html
    ├── tasks/_pane.html
    ├── approvals/_card.html
    └── routines/_step.html

static/
├── css/
│   ├── tokens.css                 # from design/tokens.css
│   ├── app.css                    # Tailwind entry: @import "tailwindcss"; theme from design/tailwind-theme.css
│   └── components.css             # the few rules utilities can't express (switch, details reset, focus)
├── js/
│   ├── app.js                     # Alpine + HTMX setup
│   └── alpine/                    # small Alpine components
│       ├── tabs.js
│       ├── menu.js
│       ├── dropdown.js
│       ├── modal.js
│       └── autosave.js
└── fonts/                         # Inter (or load from Google Fonts in base.html)
```

Cotton tag names follow the folders: `cotton/features/agents/operation_row.html` is used as `<c-features.agents.operation-row>`.

## Rules (React-style composition)
1. **Dependency direction only goes down:** pages → features → components/layouts → primitives. A primitive never includes a component; a component never includes a feature.
2. **One component per file.** Props via attributes, defaults via `<c-vars>`, extra attributes passed through with `{{ attrs }}`, content via default and named slots.
3. **No data access in templates.** Components never touch the request or the database. Views call services that return plain context (dataclasses or dicts); pages pass it down as props.
4. **Pages only compose.** No raw styling in `pages/`; if a page needs markup that isn't a component, make it a component first.
5. **Tokens only.** No hex colors, no arbitrary pixel values outside the theme. Everything comes from the Tailwind theme built from the design tokens.
6. **Gallery first.** Every primitive and component appears in `pages/ui/gallery.html` with all its variants before it is used in a screen.
7. **Interactivity:** Alpine for local state (tabs, menus, dropdowns, modals, accordions); HTMX for server actions (autosave config fields, approve or decline, load the task pane, reorder routine steps). Every HTMX endpoint returns a template from `partials/`.
8. **Accessibility:** real buttons and links, `aria-label` on icon buttons, `role="tab"` with `aria-selected`, `role="switch"` with `aria-checked`.
9. **Match the boards.** Sizes, spacing and copy come from the board markup. Verify each page against its screenshot at 1440×900 before moving on.
