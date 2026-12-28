# SPDX-License-Identifier: Apache-2.0
"""Measure projections and execute model packages on Shohin."""
from .experiments import Matmul, Measurement, Projection, measure, project

__version__ = "0.1.0"
__all__ = ["Matmul", "Measurement", "Projection", "measure", "project", "Model", "Result", "evaluate"]


def __getattr__(name):
    # The diagnostic and kernel commands also run on minimal KR260 images.
    if name in ("Model", "Result", "evaluate"):
        from . import model
        return getattr(model, name)
    raise AttributeError(name)
