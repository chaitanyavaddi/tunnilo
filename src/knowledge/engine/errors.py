class IngestError(Exception):
    """A source could not be turned into text. The message is fit to show the
    person who added it — it says what went wrong, never a stack trace."""
