"""The one kind of error these tools raise on purpose. Its message is all that a person gets to see."""


class LabError(Exception):
    """Something is wrong with the lab or the request, and the message says what to do about it."""
