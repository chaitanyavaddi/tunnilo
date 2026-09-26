I see that in frontend templates folder, everything seems to be disorganized. 
I see frontend structuring as ui refered, meaning we should not segerate by domain
but segregate by what we see in screens. Backend is organized by domains which is fine. The structure should be react inspired in terms of structuring. 

I see structure to be as follows:

1. primitives - Just a single html input element, defines how they look in our platform, can have variants
   -- radio
   -- button
   -- dropdown
   -- slider
   -- icon
   -- avatar
2. components - two or more html elements form a component, and these use primtives & django cotton ui kit to compose. 
   -- common
      -- sidebar
      -- Inner Sidebar
      -- Side rail
   -- chats
      -- ChatComposer - textarea + send btn + attachment icons etc..
      -- ChatMessage - avatar + message + timestamp
      -- ChatThinkingBlock - drodown with sub messages for loop
      -- ChatLayout
   -- agents (03_image.png from docs/imgs)
      -- AgentsInnerSidebar - uses Inner Sidebar from common 
      -- AgentsGroupsList - sec 1 in image
      -- AgentsList - sec 2 in image
      -- AgentMetaDataCard - sec 3
      -- AgentTabs - sec 4
      -- AgentChat - sec 5, uses ChatLayout from chats
      -- AgentInfoPanel - sec 6 shows first tab as AgentPreviewTab - shows recent tassk, routines etc.., next AgentVersionTab, and AgentHistoryTab will remain empty..

      Note: here I want section 6 accordions to move as a tab new tab under agent card, we will have tab as config, and thats where agent is configured. And at number 7, I want to remove that top ribbon somehow and move the agent meta daat card to top itself. And I want same experience for group chats as well. As of now group chats exist as a seperate sidebar menu item and speerate menu, but ideally I prefer to have group chats and agent chats have a same chat view. The view will be similar to slack, which i will describe later below. Section 6 will become a quick preview of recent tasks of agent, and its routines. Routines is a new term in our app that is essentially scheduled tasks for that agent. Also somehow fold save draft and public buttons as well as we dont tend to do those actions every day. 

3. pages
  -- AgentsPage - composes all from agents folder..
  -- TasksPage etc..


So, you need to refactor this way. 


## Rules

- Always use only htmx. I suggest to avoid alpine js from our platform, we have hx-live in htmx 4 release - refer https://jackielii.github.io/hx-live-vs-alpine/
- Dont overcomment, have nice data flow from top to bottom, leverage django cotton strengths for composition, & variants
- All interactivity must be driven only through htmx or htmx live, avoid custom js if not needed. 