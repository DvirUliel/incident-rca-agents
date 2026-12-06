class ToolError(Exception):
    """A mistake the agent can fix by changing its call: a bad query, an unknown id.

    The message goes back to the model so it can retry. Any other exception is a bug or an
    outage and is handled by the worker's retry and failure logic instead.
    """
