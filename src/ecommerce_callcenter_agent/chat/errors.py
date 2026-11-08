"""Safe domain errors for persistent chat."""

class ChatError(Exception):
    """An expected chat-domain failure, identified without user data."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)
