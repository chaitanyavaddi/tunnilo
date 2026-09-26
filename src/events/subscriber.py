from abc import ABC, abstractmethod

from events.envelope import Envelope


class Subscriber(ABC):
    """Something that reacts to an event.

    An instance, not a function, so a subscriber can hold its own collaborators
    and be swapped wholesale in a test — which is what keeps the bus from
    turning into a pile of module-level callbacks nobody can substitute.
    """

    @abstractmethod
    def handle(self, envelope: Envelope) -> None:
        ...

    @property
    def name(self) -> str:
        return type(self).__name__
