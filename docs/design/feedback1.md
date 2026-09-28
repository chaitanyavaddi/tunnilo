1. In homepage, breadcrumb icon is not coming. In the mock, you see therre is home icon before the team name. Also the search bar has background like our sidebar with shortcut key listed inside it in the right. And inside your agents section, I am not seeing table liek structure like in reference. There we shouldnt render agent role or goal, just show owned by person under the agent name, and we have two more columns called 'tasks', 'last run'. You need to match our mock exactly.. And beside lately label have a number and add border bottom like in your agents section with inline link button as All activity. Also current selction item in sidebar is not beign shown. we need that light plum color from our token to show as menu item backgroudn for slected one - check reference pls

2. In tasks page, in the task row the agent, createdby person avatar, and date are too close. Give a little spacing among these three. And the tabs on the above filter tabs 7 days, 30 days, All time - the tabgroup backrgound color shd be same as our sideabr. Also the active tab bg color is our white shade. check reference. ALso, all members dropdown icon is different and both All members and All agents dropdpwns are not working. They expand but i cant see current loggin user atleast as he is part of team, and all agents list is also empty.. And in the task details pane reduce gap between task id and task title a bit. status icon is nto rednering, remove repeats menu item, Add avatar before user name or email in requested by item. Somehow display task created time inline to task id itself so that we can remvoe that from the metadata list. ALso status, agents dropdpwns are not working even if i click. Also tabs are not working chat, activity - i am not able to navigate. 

3. Both in task chat and in test chat of agents page, I am not abel to send messages. 
docs/design/pb/composer.png - thats how it is looking. And even if i type and click send, the message is not beign sent in chat. Here when i send message I want to do it with htmx, and then htmx would use SSE to live stream agent responses. If any agent in the chat uses any tool that will change any data in ui like task status or task sidebar menu item inoine count or anything, an approval notification that should also be streamed through SSE to the relavent logged in user or team or org. We will have to design a notifications page for this. The inline three dot menu to task id has dropdown and inside it replace "set repeat" to 'Convert to routine'. On clicking it should create a new routine with same task's title and descriotion and agent assignment and redirect to that new routine so that user can furthur configure and publish it. 

4. sideabar - tasks menu item should show in queue or in progress tasks total count as inline number pill like it is shown in the mock.Also I see i am able to create folder under agents section, but not able to rename, drag and drop other agents, can create agent isnide it. Here's how this should work. On this note, i want our application state to be in url. I see even for agents, you are representign with agent name, but it could change. better use ids everywhere. maybe like ag:0001, op:0001 for operations, to:0001 for tools, kn:0001, or maybe form a composure of strings ag:0001-op:0001 etc.. you know the best way to handle state in these applciations. Also the folders expanded, collpased should have state. you can use fo prefix for folders.. I should be able to drag and drop my agents in folders and outside folders. And when a task is being created I want to show same folder organized list on clicking assign agent + icon like that so that user can pick agent or agents, until he clisk sway this shd not be closed. see the beest ux for this, a task can be assigned oto one or more agents. Sameway int eh sideabr, the folder on click it shoulkd expand, and again on click clsoe. no indenation chanegs except for the oens that are in folders. 

5. In tasks page, the new tasks composer box is missing from tasks rows section bottom screen. If user types soemhtign there and clicks send, it will open a modal with that typed filled as task title, and then cursor blinks at descriotion. Also ux imporvement is user should be able to attach any kind of files to task modal upto 100MB (you can put this config in settings.py), and we should nicely show the uplaoded fiel pills with ability to dismiss.. we will interannly write logic later on how these will be used.The new task modal is deviated froim our design, the descriotion is a clean editor with bold, italic and a few formatting options along with file attachments. but you made it as plain text area box. Also who works on it cards are different cards with full width each sharing hlaf with subtext, and a section for coordination notes when more than one agent is added. And does not repeat button now makes no sense. Maybe convertign it to retries might make sense? Also until task is created, somehow we need to save state of typed sraft in user browser storage or somwehre. So that if modal is closed, we shouldnt lose changes. if there is no need to store its fine as long as openign and closing new task model would preserve last non created task draft. 


6. new Routine button on clickign it nothign is happening. It should a modal with minim to be filled and then take me to routine composer where I can add tasks to the routine. Same with new agent creation it should first show modal asking agent name, goal, goal, backstory, and then on clicking create it will create and take me to agent config page. 

7. Also in geenral i observe that every text box is getting heavy olum border flaoting on focus. that s not our brand characcter. the focus is too loud and doesn tfit to out minimal aesthetics.

8. In agent detaisl page, I have chanegd my mind. I want to shoft layout to docs/design/screenshots/AgentPage.png where we will have three tabs. config tab at docs/design/screenshots/AgentConfig.png & docs/design/screenshots/AgentActivity.png tabs. we will drop our current layout and have right pane reserved for test chat as it is in the mock. And here please rethink the agent creation, publishing and editing flow. Today it is unclear if chanegs were made ther eis no indication if chanegs were live, published or how it is. we will show unsaved changes and have explicity save button. Whenver he made chages, he have to explcitiy publish everytime. 

9. Operations page - remvoe the 1 of 1 arrows in right , adn mvoe swtich radio button to right. Also when an new operation is created it should be disblae by default and content should be below:
**Operation role**
What is this operation responsible for?

**Inputs**
What information does this operation receive?

**Actions**
- What should this operation do?
- When should it use tools or APIs?

**Output**
- What should the response look like?
- Include any structure, formatting, or fields required.

**Rules**
Any constraints this operation must follow.

And we can have toggle enabek disbale radio buttons in operations table per row in the end tiself. And in the right pane, the number beside tools tba name should have bg like our sideabr color. Also the chesks card is floating in center rather it should be sticky to bottomn. Diplay numbers for knowledg eand approvals as well. When we have no tools we should a tiny button to add new tool, and here we need to list the composio tools. I have enabled gmail and slack and github in composio dashboard. I have added composio apo key in dev env. with key name as COMPOSIO_API_KEY

When user clicks add tool we should show platforms available, and inline button to click, and user should be able to connect his gmail or relabent platform using our composio. You can read composio skills or docs for more implementation details. And once connected, the tool should be able to be exopanded as accordion and be able to checkbox tick or untik specific actions. And in the operations editor, when i type {{ I should see the enabled tool list from right pane as dropdown here do that I can easily refence and write my operaion instructions.. We can have add tool button as something liek we have in new routine button in routiens.. 

10. Also kindly develop our homepage and map it to root url. you can see mock of our homepage and its html.

Rules:
- DOnt overcomment or import in middle of functions
- Do this step by step and i have added integrate dbrowser in vscode, you may use it to naviaget and test your implementations, debug and screenshting and getting your stuff done. this is your feedback loop. Do this connection check upofront and let me know if yo need any permissions
