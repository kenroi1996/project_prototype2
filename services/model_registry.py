"""
Model Registry table
====================
The public.model_registry table holds every model bundle the Guidance admin
the MIS Office registers in Model Bundles (see services/model_bundle.py, which
registers, checks and activates them, and services/bundle_predictor.py,
which loads the active one for scoring).

The app no longer trains or saves models itself, and no longer reads model
files from ml/saved_models: models are trained in the study notebook and
registered here.
"""
from datetime import datetime
from typing import Any


class ModelRegistry:
    """Schema and JSON helpers for public.model_registry."""

    @classmethod
    def ensure_schema(cls, db_conn) -> None:
        """The table is created with the rest of the schema
        (database/schema.py); nothing to do here."""
        return None

    @staticmethod
    def _make_json_safe(obj: Any) -> Any:
        if isinstance(obj, dict):
            return {k: ModelRegistry._make_json_safe(v) for k, v in obj.items()}
        if isinstance(obj, (list, tuple)):
            return [ModelRegistry._make_json_safe(v) for v in obj]
        try:
            import numpy as np
            if isinstance(obj, np.integer):  return int(obj)
            if isinstance(obj, np.floating): return float(obj)
            if isinstance(obj, np.ndarray):  return obj.tolist()
        except ImportError:
            pass
        try:
            import pandas as pd
            if isinstance(obj, pd.Timestamp): return obj.isoformat()
        except ImportError:
            pass
        if isinstance(obj, datetime):
            return obj.isoformat()
        if not isinstance(obj, (str, int, float, bool, type(None))):
            return str(obj)
        return obj
