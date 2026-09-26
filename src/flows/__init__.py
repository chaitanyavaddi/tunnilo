"""How work moves through this platform.

Two things live here, and the word "flow" now means only the first.

`TaskFlow` and its collaborators are the runtime: the re-entrant lifecycle that
carries a TunnelTask from arrival to closure, one claim at a time, across
workers and across days. The steps it runs are orchestration's — this app owns
the machinery, not the journey.

`Pipeline` is the designer: a stored graph of start/listen/router steps, which
is what CrewAI's own Flow models. It was called Flow, which put a Django model
and a runtime ABC of the same name in the same sentence with nothing in common
between them.
"""
