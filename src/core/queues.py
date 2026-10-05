"""Which django-q queue a job goes to.

Two clusters drain two queues in production, so a burst of routine runs or
knowledge reading can never sit in front of someone's chat reply. Both run the
same image; the worker service picks its queue with `Q_CLUSTER_NAME` (see
docker-compose.yml).

The split is opt-in (`Q_SPLIT_QUEUES=true`, set by docker-compose for every
service). A deployment with one worker — local development — leaves it off,
and BACKGROUND is then the same queue as INTERACTIVE; otherwise background
jobs would wait forever for a worker that does not exist.

`INTERACTIVE` is spelled out rather than left as `None`. A job enqueued with no
`cluster` goes to whichever queue the *enqueuing process* drains by default, so
a routine step that asked for an interactive job would have put it on the
background queue.
"""
import os

INTERACTIVE = 'tunnel'  # the Q_CLUSTER "name"; what the default worker drains
SPLIT = os.environ.get('Q_SPLIT_QUEUES', '').strip().lower() == 'true'
BACKGROUND = 'background' if SPLIT else INTERACTIVE
