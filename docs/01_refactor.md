let's refactor this project this way.. 

We are a multitenant app as you know, we have Orgs, and 
every org have teams. An org member can be part of multipel teams. 
We have Task manager agent which is one per org, and one team manager agent, one per org team. Task manager + all team managers of loggedin user is a dyanamic crewai's crew object that is default and they will figure out usually on who is best fit to accommodate a request from a user. 

Now we will change crews sidebar to Agent Group. This is a new concept. AgentGroup is nothing but a crew of agents. kind of slack channel for agents. It shall have a name, goal of AgentGroup,  and all the config stuff needed by crewai's crew concept. because this is just mirror concept of of crewai's crew, with slack like frontend. AgentGroup can be created by user, or can be created dynamically by task manager on the fly (we may build this later but for now lets only allow users to create a crew and in db we call it static kind). As shown in image,we will place agent groups above our current inner sidebar sections. 

current agent details page as 1:1 interaction with loggedin user, and it is
private by default. Also every agent will have a status - public or private, and active status, active inactive. Every team member can create public or private agents. For public agents any team member can have 1:1 conversation with any other's agent. For private only the creator and the agent can conevrse 1:1. Sameway these groups can also be public and private. private means that group is only visible to the creator of the group and he can only add his private agents & anyone's public agents. We will have threads concept in our platform as well. Every group chat or a direct 1:1 shall have thread initiated, and one can reply under thread - this is exact lift from slack thread concept. Let's call it TunnelThread, it can be of type parent and child. Under parent TunnelThread, agents and human team members can participate and have active discussion to resolve user query (we will configure skills for task manager later on how to drive a thread).  A thread should indicate (be it parent or child) its orgin (slack), number of replies, time and date, etc heavily inspored from slack adopted to our aesthetics (more on this later)

Every user parent thread will have a task created, and a tunnel's task has 2 phases, PLAN, EXECUTE. Plan phase one is getting clarity on the task by conversing with the user if it is doable or not, if doable whay detaisl it needs. Task Manager should assess every user reply under the thread & discuss with the group's agent members, and make relavant agents ask questions. Once it is done task manager will turn the phase to execute. And the agent team will pick up the task.

Here the discussion among task manager & group members can be under thinking dropdown in the chat thread (like we have in claude or other simialr chat UIs), and then finally the relavent agent which needs clarity can respond. When the task is in PLAN phase, we will not show it in the board. Only when the task moved to execute, it shall be visible on team task board in its own box like "In Queue", "In progress", "Need Human", "Done", "Failed". A plan status task can never be in these boxes.

Also, Let's rename our Task object to TunnelTask. Because django q2, crewai everytone has a task. TunnelTask is different. If it is scheduled, then we may have cron expression to schedule it (internally) while the UI cleanly tells every day, week along woth time selction - we can use standard way of letting user configure it. 

Also a user can initiate the thread from any external channel like slack, whatsapp, telegrame etc.. focus on slack for now, and once webhook reaches, task manager would pick it, create a task with PLAN as phase, & route the request to relavent agent, or agent group (Later we will add ability to create dynamic crew based on request). 


As of today, tunnelTask had a Chat attached, not it is nothign but it shd poin to some thread in a agent group. Or it can redner the same chat thier. Most important tunnelTask chatbox shd have two tabs now. One is chat, other one is activity, and activity shd be the primary one here. 

Activity shows events happened ever since the task was created. 
Until now whatver I described, I want everything to be event driven. Some events are:

Eg.
chats:chat.message_added
groups:group_created
groups:group_updated
tasks:task_created
tasks:task_updated -> like moved to plan, then to execute, etc.
tasks:task_deleted

engine:crew_started
engine:crew_finished 
engine:agent_started
engine:agent_finished

engine also emits events called frame which is from crewai, we need to standardize both our custom events and thier event scoming out of engine. 

Also maintain an events table for a task. 


For task journey, lets create a default flow. Like we aleday have:

default agents:
1. Task Manager
2. Team Manager (one per team in the org, forms dynamically based on user's memership in teams, this agent provides team roaster - agents and thier goals, humans in the team etc..)

default crew:
- Task Manager + Team Managers
  -- lets say user is part of three teams in the org, when he creates a task, task manager will pull all team managers (these will tell which humans and what agents the team have), and they route the task to the right team

  this is default becasue at least one team will always be there for user to continue

If user interacts from external platform:
0. user creates slack parent thread
1. webhook received by our service - code can do
2. task created -  code can do (emits tasks:task_created and triggers below crewai flow)

default Flow:
  1. task manager + team managers crew kicksoff - emits engine:crew_started
    - once they decide the best fit agent or group
  2. task manager messages in agent's or group's chat - emits chats:chat.message_added
  3. task managers + group members crew kicksoff - they loop and task managers awaits to move the task to execute until unless the crew gives green.
  see if we need to leverage https://docs.crewai.com/v1.15.4/en/learn/human-in-the-loop

  4. once things go well, the crew shall work and bring the putcome and task manager closes the ticket.

Above are platform defaults, and they shd be editable only for superuer in db and these agent skills cant be visible to users.

Rules:
- Always refer .claude/skills for crewai related questions, leverage those facts
- Always respects OOPs. The platform is complex, the code should be clean & readable
- Stick to SOLID, & use design patterns wherever it is needed
- Some of the patterns you can find in .claude/commands/patterns.md
- Dont add fat comments, for events design, you can alsmot copy slack events model
- Dont do impports in between functions, there will be OOP way to solve it



Part 2:
groups and chats are one context wearing two app labels. A group's channel is a OneToOne with CASCADE. Delete the group, the channel goes. They share a lifecycle and the accepts() invariant spans both.
Two rules are genuinely broken. TunnelTask.thread points at TunnelThread, which is an entity inside the Chat aggregate, not its root. That is exactly why task.chat had to become a property that hops two aggregates. And Event.task cascades, so deleting a ticket deletes its own audit trail. You saw the consequence of that already: the delete event has to carry the id in its payload because the envelope cannot reference the row it is recording the death of.
There are two real problems inside orchestration, and neither is import count.

platform.py is not orchestration. It provisions agents, skills and groups, and runs at team creation and seeding, not during a request. Different reason to change, twenty-seven call sites, wrong home.
intake.py is the only place orchestration reaches into the integration context directly. That is the one seam where a thin translation function would genuinely earn its place.

If you want to cut orchestration down, split it by responsibility rather than by entity. Move provisioning out, keep the flow. But splitting tasks in two is worth more than anything you do to orchestration, and merging groups with chats is worth more than that.

Also, Now our hightest priority is, Slack integration. 
When some one initiates a slack thread, it will fire webhook to 
https://tunnel.certa.dev/channels/webhook/slack/ which is this app in prod. Belo are events which we are going to receive:

Event Name	Description	Required Scope
agent_session_stopped
chat:write

agent_session_title_changed
chat:write

app_context_changed
The context changed while an app was visible

assistant:write

app_mention
Subscribe to only the message events that mention your app or bot

app_mentions:read

assistant_thread_context_changed
The context changed while an App Agent thread was visible

none

assistant_thread_started
An App Agent thread was started

none

file_shared
A file was shared

files:read

link_shared
A message was posted containing one or more links relevant to your application

links:read

message.channels
A message was posted to a channel

channels:history

message.groups
A message was posted to a private channel

groups:history

message.im
A message was posted in a direct message channel

im:history

message.mpim
A message was posted in a multiparty direct message channel

mpim:history

reaction_added
A member has added an emoji reaction to an item

reactions:read

reaction_removed
A member removed an emoji reaction

reactions:read

team_join
A new member has joined

We shall use slack python sdk web client - https://docs.slack.dev/tools/python-slack-sdk/web & now we need to have a translator that will convert this slack message to the threads we already have in our platform. 

When a user messages in slack, it fires webhook as he tags our bot there. And once we receive the webhook, following are the ones we do. 
1. We take email & see who is the sender
2. Get sender's orgs, and teams in each org. 
3. Resolve which org was connected to this slack workspace
4. If he is part of atleast one org and one team,  create as TunnelTask in planning status
5. Kickoff default crew to find intent & assignee - Task Manager + sender's team's team managers. Intent beocmes easy if user hints in his prompt on who to handle this, like he can mention an agent's name or group name. If he didn't, then the default crew should try to find the best fit.
if they are not able to, then poilktely send response as can't find right agent to address this need. 
6. In step 5, if we're able to find the right assignee, then task manager assigns it to the agent or the group, and then on the assigned agent or the group is responsible to drive the plan mode until they get what they need to get the task executed. 
6. Some how this slack and othee platforms (later planned for othe rplatforms) will also listed to message posted in our task thread and stream it to slack. 

One thing is very important, a user can hit the thread in slack, and come back to our app and write under same thread. The event shd be cleanly organized which comes first and later. Let's say, user messages in while the crew is working, and we need to handle this event and we shd rethink and reply.. Also, please stream the thinking. As of now, once user drops message in our app, it goes silent. i understand it is in queue, being assigned, agents discussing, and i dont want to wait until things are resolved fo r an anserr, I want all the internal mechanics to be streame donto UI. Please use SSE, serve sent event sto acheive this. Not polling. 

Rules:
- Always refer .claude/skills for crewai related questions, leverage those facts
- Always refer slack docs on how latest api is existing
- Always respects OOPs. The platform is complex, the code should be clean & readable
- Stick to our DDD, SOLID, & use design patterns wherever it is needed
- Some of the patterns you can find in .claude/commands/patterns.md
- Dont add fat comments, for events design, you can alsmot copy slack events model
- In this session, slack integration is highest priprity, keep an eye on right bounded context
- As you progress with milestones, use embedded browser to verify flows