"""Which django-q queue a job goes to.

Two clusters drain two queues, so a burst of routine runs can never sit in
front of someone's chat reply. Both run the same image; the worker service
picks its queue with `Q_CLUSTER_NAME` (see docker-compose.yml).

`INTERACTIVE` is spelled out rather than left as `None`. A job enqueued with no
`cluster` goes to whichever queue the *enqueuing process* drains by default, so
a routine step that asked for an interactive job would have put it on the
background queue.
"""
INTERACTIVE = 'tunnel'  # the Q_CLUSTER "name"; what the default worker drains
BACKGROUND = 'background'
