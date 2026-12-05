import logging

from sandbox_common.metrics import build_info

logger = logging.getLogger("release")


class Release:
    """The version a service is running. A simulated deploy swaps it at runtime."""

    def __init__(self) -> None:
        self.base_version = "0.0.0"
        self.version = "0.0.0"

    def init(self, version: str) -> None:
        self.base_version = version
        self.version = version
        build_info.labels(version=version).set(1)

    def deploy(self, version: str) -> None:
        build_info.remove(self.version)
        self.version = version
        build_info.labels(version=version).set(1)
        # A real deploy restarts the process and prints a startup line, so we do the same.
        logger.info("service started", extra={"event": "startup"})

    def reset(self) -> None:
        if self.version != self.base_version:
            self.deploy(self.base_version)


release = Release()
