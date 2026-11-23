"""
Model Registry table
====================
The public.model_registry table holds every model bundle the Guidance admin
registers in Model Administration (see services/model_bundle.py, which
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
        with db_conn.cursor() as cur:
            cur.execute(
                "CREATE TABLE IF NOT EXISTS public.model_registry ("
                "model_id SERIAL PRIMARY KEY, model_name VARCHAR(100) NOT NULL, "
                "model_type VARCHAR(50) NOT NULL, "
                "created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, "
                "is_active BOOLEAN DEFAULT FALSE, metadata JSONB)"
            )
            cur.execute("ALTER TABLE public.model_registry "
                        "ADD COLUMN IF NOT EXISTS model_blob BYTEA")
        db_conn.commit()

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
