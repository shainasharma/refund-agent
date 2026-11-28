"""Domain errors shared by the database and refund tool."""


class RefundError(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)
