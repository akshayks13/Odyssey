class PlanningError(RuntimeError):
    """Actionable planning failure with a message safe to display."""

    def __init__(self, message: str, code: str = "planning_input"):
        super().__init__(message)
        self.code = code
