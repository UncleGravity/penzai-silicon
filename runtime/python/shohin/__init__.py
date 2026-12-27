# SPDX-License-Identifier: Apache-2.0
"""Run a Shohin model package and inspect its projections."""

__version__ = "0.1.0"
__all__ = ["Model", "Result", "evaluate"]


def __getattr__(name):
    # The diagnostic and kernel commands also run on minimal KR260 images.
    if name in __all__:
        from . import model
        return getattr(model, name)
    raise AttributeError(name)
