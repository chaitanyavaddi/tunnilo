**The Vision:**

Achieve comprehensive automation testing coverage and develop autonomous testing agents that understand current product features and the roadmap, write tests, triage issues, and maintain the highest quality for our clients.

**The Goal:**

- Build an OS3 Sanity Suite ASAP (~200 Tests)

**The Background:**

- RC needs manual testing support (50+ Resource Days)
- Automation initiatives during Sep, 2023 (Cyborg)
- Automation initiatives during Mar, 2024 (Jarvis)
- Automation initiatives during Feb, 2025 (Momentic)
    - Flaky cos’ of momentic cloud, even with CLI no luck
    - Frequent UI changes
    - Less flexible & reliable (Eg. intermodule ref. NA, Conditional checks NA)
    - Less tidy
    - No migration support, everything is yml
    - No great DX ; Low Velocity (hallucinates etc)
- Current pass percentage is btw 40% and 50%

**Corrective Actions:**

- Strategy over on-the-fly decisions
- 100% of time to automation
- Match full skillset
- Quality over quantity
- High Velocity - Claude code

# Strategy

**Option 0:**

- Revive momentic
- Current state is bad, explore how can we do patches
- Business Analytics are hard, hiring is hard

**Option 1:**

- Test Repository (Tests + TD +  Config) → Github Actions → Scheduled Run → Email Trigger
- Fastest Route but less visibility, Parallelism not scalable

**Option 2:**

- Instead of using AI to test, we use AI to propel test script development
- Setup an automation infra (Handle tenants, envs, suites, user leasing, scalable parallel exe.)
- 1.5 - 2 months for a stable runs with ~~50 tests~~ 200+ tests

!image.png

## Principles

### Team Split

- ~~20% - Writes `certa` infra & maintain AI context~~
- ~~80% - Writes Tests~~
- Both go hand in hand, it is must for everyone to do both

### Cleaner API - PCOM

```tsx
certa.loginPage.loginAsTeam()
certa.sideBar.clickDashboard()
certa.dashboardPage.sidePane.search('CV Dashboard')
certa.dashboardPage.verifyChartsCount(2)
certa.dashboardPage.more.clickEditDashboard()
certa.dashboardPage.editDashboardPopup.fillDashboardName('CV Dashboard Updated')
certa.dashboardPage.editDashboardPopup.fillDashboardDesc('Description Updated')
certa.dashboardPage.editDashboardPopup.clickUpdate()
```

### AI Driven

- Maintain enough context in LLM files and MCP.
- AI should be fully aware of certa module and UI Screens
- A prompt should draft any test case

### Dev Context

- The core team should be involved in FE & BE planning activities

## **Outcomes**

**Phase 1 (Completed, Achieved - Apr 30):**

- Every morning, a sanity report will be in your inbox
- Ability to trigger on demand run from Github Actions
- Execution dashboard - find insights about coverage, feature stability, performance etc.

**Phase 2 (In progress, aiming by mid-August):**

- Scale to 2000+ (number to be decided) tests
- Every PR towards staging env includes a report as comment
- A control plane to orchestrate test, monitor, analyze runs

**Phase 3:**

- Self-healing tests using claude code: fully automated
- (Suggested by Rajat) - markdown based testing agents

### How We Work?

- Outcomes First
- Fully AI & Agent Driven
- Fully Independent (Tech, Skills etc.)
- Fast Paced

## **Linear Board:**

https://linear.app/certa/team/AUT/cycle/active