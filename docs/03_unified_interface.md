Now it sitme to do below. 
As of today, we have Agent Groups and Your Agents sections inside inner sidebar of agents menu item. There, I dont want Create agent, All agents, Agent Manager as menu item sinside inner sidebar anymore. Also i dont want create grup , All groups, to be in the menu items in inner sideabr. Lets treat the inner sidebar as two halves vertically. Above two groups we will have a tab section just like existing in the inner sideabar. they say "Yours", "Others", and under it
we will have a search bar, and then title as "Agent Groups", and under it the groups created by him. And second section wont have any tabs or serach bar. Rather direct list of his created agents. Here important point is, both groups and agents can be organized in folders. See in our frotnened somehwre this folder organizatiton logic is already present using jstree but was not actively used nor currenty seen in ui. So, user should have ability to create folder under groups or agents upto one level only. And he can drag and drop any agent from anywhere to anywhere within in that hirarchy. And for folder creation and agent creation we may be a + icon inline to Agents title and and on clicking it can show a dropdown of folder or agent, if user selects folder then folder creates, if he sleects agent, then we create agent in draft state as New Agent, New Agent (1) and so on.. he can rename in agent details page. Same for groups, when user clicks on + icon inline to Agent Groups title, it should show new folder or new group. If new group, it should show a modal and entire group creation should happen in modal itself, not seperate edit page. When I swithc to 'Others' tab I should see every team members level at flat level and then each team member;s folders and agents. 

## Rules

- Always refer `.claude/skills` for CrewAI questions; leverage those facts.
- Always respect OOP. The platform is complex; the code should be clean and
  readable.
- Stick to DDD and SOLID, and use design patterns where they are needed.
- Some of the patterns are in `.claude/commands/patterns.md`.
- No fat comments.
- No imports in the middle of functions — there is an OOP way to solve it.
- test entire flow and fix it by leveraging embedded browser

