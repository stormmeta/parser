"""Errors a caller can branch on without parsing message text."""


class UnsupportedBuildError(Exception):
    """The replay's base build has no usable protocol decoder.

    Fallback to a newer protocol is allowed when it decodes. This is raised
    when that fallback still cannot read the body, so the worker can record a
    terminal failure instead of retrying a build it will never understand.
    """

    def __init__(self, build: int) -> None:
        self.build = int(build)
        super().__init__("unsupported game build %s" % self.build)
