"""Localnet Lite: test Bittensor subnets on a laptop.

    import localnet_lite
    client = localnet_lite.connect()    # LNL_MODE=lite | real | unset (plain SDK client)

Importing this package stays light (no bittensor import) so `lnl doctor` keeps its budget.
"""

from importlib.metadata import PackageNotFoundError, version

from .errors import LiteUnsupportedError

try:
    __version__ = version("localnet-lite")
except PackageNotFoundError:  # running from a source tree without an install
    __version__ = "0.0.0+unknown"


def connect(network=None, **kw):
    """An async bittensor Client chosen by LNL_MODE (see localnet_lite._connect)."""
    from ._connect import connect as _connect

    return _connect(network, **kw)


def connect_blocking(network=None, **kw):
    """A blocking bittensor Subtensor chosen by LNL_MODE (see localnet_lite._connect)."""
    from ._connect import connect_blocking as _connect_blocking

    return _connect_blocking(network, **kw)


__all__ = ["LiteUnsupportedError", "__version__", "connect", "connect_blocking"]
