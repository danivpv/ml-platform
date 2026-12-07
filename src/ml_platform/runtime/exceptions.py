"""
Shared base exception for all ML Platform services. Each service owns a range of
error ids (catalog 1xxx, training 2xxx), so an id alone names the service.
"""


class PlatformException(Exception):
    status_code: int = 500
    error_id: str = "1000"
    message: str = "An unexpected error occurred"

    def __init__(self, message: str | None = None, **kwargs):
        self.message = message or self.message.format(**kwargs)
        super().__init__(self.message)
