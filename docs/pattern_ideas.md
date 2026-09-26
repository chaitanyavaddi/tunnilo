My ideas when it comes to implementing our channels app. 
Channels is all about letting user's integrate thier communication platforms like 
slack, whatsapp, telegram, discord etc.. Later, we will have another app called
integrations which focuses on guithub, excel sheets anything that is not just a 
communication platform but something to operate on. Usually channels are at org level.
Integrations can be at team level, but enabled by org. 

Following is how i visualize interms of coding. Ideally wehave two kinds of apps
One are CRUD for entities - users, authentication, crews, flows, agents etc.. And another kinds are business terms like onboarding, billing etc.. which often cross cut multiple entity
CRUD apps. I am a huge beliver of DDD, and I like deriving right domains from our business
usecases with right domain boundaries. And for channels, I am seeing them as just 
channel integration management app. Ideally we can have 'communication' as an app
which cross cuts, channels, engine, users apps on need. communciation itself is a domain. 

we have in app communication:
1. user can chat with an agent
2. user can chat with a crew (upcoming..)
3. user can initiate a chat from a channel (slack, etc..)

In point 3, every channel interction surfaces are different. Eg. slack has threads
where teams or whatsapp doesnt have any such. So we need to streamline the user 
request to our agents, and agents messages to users correctly despite aof any channel
and thier implmentations should be beautifully encapsulated within our communication
app. 

From my knowledge, I see below as some freidnly patterns (open to feedback if it gives me more scalability or breaking SOLID ; or design patterns). One thing I want to stress again, for us
SOLID & design patterns are the most important ingredients to keep code clean, and also 
they should be blended nicely with django world, not just borrowing something from JAVA and'
pasting here. 

App: Communication

Communication
- Channel
- Task
- etc..


BaseChannel
 - 


SlackChannel(BaseChannel):
  - id
  - bot_token
  - app_token (or whetevr it is, i dont remember rightly)
  - Workspace
  - 

SlackThreadReplier
 - id
 - thread_id
 - modified_username
 - modified_avatar

SlackThreadStreamReplier
 - id
 - thread_id
 - modified_username
 - modified_avatar

SlackThreadInitiator

etc..

I want these kind of classes that are scable nicely without otuching somehting that is devleoped. Our patterns shoudl make code readable like s story, and prefereably 
use objects at every possible place to make this clean and acheivable. 
 


channels:

models:
- SlackThread
- SlackThreadMsg
  -- reactions = [Emoji[Person, Reaction]]
  -- message = ''
  -- username = ''
  -- avatar = ''
  -- is_parent = ''
  -- parent_thread_id = ''

same way for whatsapp, telegram models and all in thier shape.. 

Views & Services:
 - BaseConnection
 - SlackConnection 
 - WhatsAppConnection
 - TelegramConnection
 - InboundMsgListener #resolves source platform, user identity, team, org, & emits an event. 
channels will disptach events.. and communications consume it. 

communications:
 - InboundMsgProcessor #resolves any existing task, gathers thread context
 - OutboundMsgProcessor #calls channels.send(SlackThreadReply)

views:
- channels.get()
- task = tasks.get_or_404()
- if task:
      agent = task.agent
      answer = agent.where_are_we()
      channels.dispatach(NewReply(Event))


