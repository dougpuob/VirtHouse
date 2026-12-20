"""Errors from starting or driving a Packer build."""


class BuildError(Exception):
    """The request cannot be done. The message is safe to show."""


class BuildNotFound(BuildError):
    """No pack with this id is in this process."""
