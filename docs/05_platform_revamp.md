

I would like to revamp the following:

Backend changes:
If you can read our prev. files isnide docs/ that are numbered from 01 to 05, you'll understand about out group chats.
Now, we are making a shift, agent groups are just a roaster mapping and they will not have any chats. You can drop all migrations to make the following changes. 
1. When a task arrives from slack, if the thread is new, it's going to create a new task in our platform. and a task will have a chat appended. In other words, now conversation is mapped to a task. A task can be assigned to a single agent or it can be assigned to a agent group. Agent group is nothing but a roaster registry, it no more will have chat interface like we had earlier. We will remvoe all of thsoe frontend components as well (will write more on this later below)
2. The team roaster registry is like a simple mapping of a Group Name, Group Goal, Group members (agents)
3. So, we drop any models that are involved in conversation surface of the group chats. We will only have models related to task, and its chat. And, when a task is arrived, task manager retreive user's team managers and the team managers shall bring the roaster which contaisn all agents the user has permision to, and the agent groups, and that task can be assigned by task manager to that agent ot agent group. But chat surface is always with task itself. 
4. Once task is on an agen tor agent group they will work via django - q which is already in place.
4. Drop all the models or backend logic features that are no longer needed as per all above.
5. Also there should be no planning mode at all. drop it. a task is in queue, and it will stay in queue untol its requirement is clear. And it is natural for a task to jump between states, its fine. So, there is nothing like putting in planning and bugging user to get info which agent already have is mad. I heard it is bothering users a lot interms of asking bulshit even for simple tasks it already knwos how to, i ll tweks this myself with prompt anyway. 
6. Now every agent we create will not have open ended skills. We are introducing a new conept called "Operation". An agent can perform any number of operations. And an operation will have one skill, several tools, several knowledge can be attachged. (we already made this chanegs in frotnend, look you'll understand). When I open a agent I will see its operations table now, and if i clikc on any entry i will its operation instructions (skill file), and there itself I can add tools, and knowledge - see ref2.png and ref3.png
7. To support this, we need to revamp backend models, and introduce operation model and estbalish relations accordignly. Also the tools and knowledge can be referred inside the skill editor using {{ }}, means if user types {{ automatically the list of tavailable ools shoild be suggested. so that we cna claerly specificy the instructions. we need to parse the markdown nicely while user experience in frotnend is smooth.
8. Tools and knowledge should be able to add direclty inside the page itself, there is no need to get into global tools or skills etc. we are dropping them as well. There will only be Library as menu item which will internally have files, 

Frontend changes:
1. You'll find image in docs/imgs/ref1.png - Thats how I am visualizing our platform in terms of aesthetics not funcitonality.
2. In that image you'll find sideabr has two sections, sidebar rail with logos and ending with + icon, and then sidebar items with menu items followed by channels and direct messages. There, The menu items should be as "Home", "Tasks", "Agent Groups", "Library", "Notifications". And you'll have to remove the Channels itself as we dropped conversaitonal interface from our app. You'll have to rename Direct messages as "Agents", and under it you'll have to bring our current inner sideabr agents folders list (Current Sidebar -> agents -> Yours tab -> agents list). We will show same folders listed there, and importatnly lets remove the arrows before the folders. If the folder is open we wll show agents list under it, if not we can show empty placeholder saying no agents in thsi folder yet. we are dropping current inner sidebar totally. 
3. Logo - as shown in ref1.png lets mvoe it to sideabr rail, and inline to it in sideabr we can show team dropdown. 
4. In the sidebar rail, you can include dark mode icon, settings icon, and in the bottom we can have support icon as shown in ref1 image followed by avatar. 
5. You'll also have to adopt this ref1 styles to tasks page, and in tasks page the pane default is activity pane as of now. Now that shoudl be Chat again. Make sure SSE is intact for chat updates and task board update. 
6. Reg point 7 in backend changes, we need to support that tool mentioning in editor, and that should list down availabel tools that are enabled at org level nicely, and we shojuld be able to reference, also see ref3.png, the heading is bad, the sub heading is bad, I rpefer the editor should occupy whole section and give a nice writing experience. 

Rules:
- Always use only htmx. I suggest to avoid alpine js from our platform, we have hx-live in htmx 4 release - refer https://jackielii.github.io/hx-live-vs-alpine/
- Dont overcomment, have nice data flow from top to bottom, leverage django cotton strengths for composition, & variants
- Respect DDD, SOLID, desing patterns like we already have code conventions
- All interactivity must be driven only through htmx or htmx live, avoid custom js if not needed. 
- First lets try to adopt using our current frontend styles, I eman current lements, components, etc.. if it didnt workout, we will do full revamp after I tell you. But one thing is in ref1, the surfaces are nice, but you see our current ref2, ref3, everyhting seems patchy with uneven patterns of color usage. The surfaces you need to modifyc for sure to match the vibve of ref1
- Somehow you setup your feedback loop, like seeing the application in browser and after every crucial chunk of change, verify that flow in browser. 
- Go with the flow, dont ask me questions.