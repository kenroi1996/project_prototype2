"""
Model Bundle
============
Checks, registers and activates the prediction model, which is built
outside the app (in the study notebooks) and saved as one bundle file.

Bundle format (a dict saved with joblib):

    {
      "pipeline":   fitted sklearn Pipeline with predict_proba   (required)
      "features":   ordered list of input column names           (required)
      "thresholds": {"high": 0.590, "moderate": 0.503}           (optional)
      "metrics":    {"val_auc": 0.651, "test_auc": 0.644}        (optional)
      "training_cohorts": "2019-2022", "test_cohort": "2023",   (optional)
      "model_name": "Logistic regression, six features",         (optional)
      "input_ranges": {name: [low, high], ...},                   (optional)
      "trained_at": "2026-11-17",                                 (optional)
    }

Registering stores the file in the model_registry table as a new version.
Exactly one version is active. Only the Guidance admin may register or
activate. Loading a bundle runs code inside the file, so only bundles from
the study notebooks should be registered.
"""
from __future__ import annotations

import hashlib
import io
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from services import model_inputs
from services.auth_service import AuthService

BUNDLE_FORMAT = "earlyalert-bundle-1"
MODEL_TYPE = "bundle"
DEFAULT_THRESHOLDS = {"high": 0.590, "moderate": 0.503}


@dataclass
class Check:
    label: str
    ok: bool
    detail: str = ""


@dataclass
class BundleReport:
    path: str
    ok: bool = False
    checks: list[Check] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)
    raw: bytes = b""

    def add(self, label, ok, detail=""):
        self.checks.append(Check(label, bool(ok), detail))
        return ok


# ── Checking a file ───────────────────────────────────────────────────────────

def inspect_bundle(path: str) -> BundleReport:
    """Load a bundle file and run every check. Never raises."""
    rep = BundleReport(path=str(path))
    if not AuthService.is_admin():
        rep.add("Signed in as the Guidance admin", False,
                "Only the Guidance admin can open model files.")
        return rep
    try:
        raw = Path(path).read_bytes()
    except Exception as exc:
        rep.add("File can be read", False, str(exc))
        return rep
    rep.raw = raw
    rep.add("File can be read", True, f"{len(raw):,} bytes")

    try:
        import joblib
        data = joblib.load(io.BytesIO(raw))
    except Exception as exc:
        rep.add("File is a saved model bundle", False,
                f"Could not open it as a joblib file ({exc}).")
        return rep

    if not isinstance(data, dict) or "pipeline" not in data or "features" not in data:
        kind = type(data).__name__
        rep.add("File is a saved model bundle", False,
                f"Expected a dictionary with 'pipeline' and 'features'; got {kind}.")
        return rep
    rep.add("File is a saved model bundle", True)

    pipe = data["pipeline"]
    feats = data["features"]

    ok = hasattr(pipe, "predict_proba")
    classes = list(getattr(pipe, "classes_", []))
    if ok and classes and sorted(int(c) for c in classes) != [0, 1]:
        ok = False
    rep.add("Model gives a risk score for two outcomes", ok,
            f"outcomes {[int(c) for c in classes]}" if classes else
            ("" if ok else "The pipeline has no predict_proba."))

    feats_ok = (isinstance(feats, (list, tuple)) and len(feats) > 0
                and all(isinstance(f, str) for f in feats)
                and len(set(feats)) == len(feats))
    rep.add("Input list is valid", feats_ok,
            f"{len(feats)} inputs" if feats_ok else "Must be a list of unique names.")
    if not feats_ok:
        return _finish(rep, data)

    fitted = getattr(pipe, "feature_names_in_", None)
    if fitted is not None:
        same = list(fitted) == list(feats)
        rep.add("Input list matches the fitted model", same,
                "" if same else f"model was fitted on {list(fitted)}")

    unknown = [f for f in feats if model_inputs.resolve(f) is None]
    rep.add("App can build every input from the merged data", not unknown,
            ", ".join(model_inputs.label(f) for f in feats) if not unknown
            else "Not recognised: " + ", ".join(unknown))

    thr = data.get("thresholds") or DEFAULT_THRESHOLDS
    try:
        hi, mod = float(thr["high"]), float(thr["moderate"])
        thr_ok = 0 < mod < hi < 1
    except Exception:
        thr_ok, hi, mod = False, None, None
    rep.add("Thresholds are valid", thr_ok,
            f"High ≥ {hi:.3f}, Moderate {mod:.3f}–{hi:.3f}" if thr_ok
            else "Need 0 < moderate < high < 1.")

    # Score one empty student: the pipeline must fill blanks and give 0..1.
    try:
        import numpy as np
        import pandas as pd
        row = pd.DataFrame([[np.nan] * len(feats)], columns=list(feats))
        p = float(pipe.predict_proba(row)[0, 1])
        rep.add("Test score works", 0.0 <= p <= 1.0, f"score {p:.3f} for a blank record")
    except Exception as exc:
        rep.add("Test score works", False, str(exc))

    return _finish(rep, data)


def _finish(rep: BundleReport, data: dict) -> BundleReport:
    thr = data.get("thresholds") or DEFAULT_THRESHOLDS
    metrics = data.get("metrics") or {}
    feats = list(data.get("features") or [])
    rep.meta = {
        "format":           BUNDLE_FORMAT,
        "model_name":       data.get("model_name") or "Logistic regression",
        "features":         feats,
        "feature_labels":   [model_inputs.label(f) for f in feats],
        "feature_count":    len(feats),
        "thresholds":       {"high": float(thr.get("high", DEFAULT_THRESHOLDS["high"])),
                             "moderate": float(thr.get("moderate", DEFAULT_THRESHOLDS["moderate"]))},
        "val_auc":          _num(metrics.get("val_auc")),
        "test_auc":         _num(metrics.get("test_auc")),
        "training_cohorts": data.get("training_cohorts"),
        "test_cohort":      data.get("test_cohort"),
        "trained_at":       str(data.get("trained_at") or ""),
        "input_ranges":     data.get("input_ranges") or {},
        "file_name":        Path(rep.path).name,
        "sha256":           hashlib.sha256(rep.raw).hexdigest() if rep.raw else "",
        "size_bytes":       len(rep.raw),
    }
    rep.ok = bool(rep.checks) and all(c.ok for c in rep.checks)
    return rep


def _num(v):
    try:
        return round(float(v), 4)
    except (TypeError, ValueError):
        return None


# ── Registry (model_registry table) ───────────────────────────────────────────

def _require_admin():
    if not AuthService.is_admin():
        raise PermissionError("Only the Guidance admin can manage the model.")


def _ready(conn):
    try:
        import psycopg2.extensions as ext
        if conn.get_transaction_status() == ext.TRANSACTION_STATUS_INERROR:
            conn.rollback()
    except Exception:
        pass


def register(conn, rep: BundleReport, activate: bool) -> int:
    """Store a checked bundle as a new version. Returns its version id."""
    _require_admin()
    if not rep.ok:
        raise ValueError("This bundle did not pass every check.")
    import psycopg2
    from services.model_registry import ModelRegistry
    _ready(conn)
    ModelRegistry.ensure_schema(conn)
    user = AuthService.current_user() or {}
    meta = dict(rep.meta)
    meta["registered_by"] = user.get("full_name") or user.get("username")
    meta["registered_at"] = datetime.now().isoformat(timespec="seconds")
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT model_id FROM public.model_registry "
                        "WHERE model_type = %s AND metadata->>'sha256' = %s",
                        (MODEL_TYPE, meta["sha256"]))
            if cur.fetchone():
                raise ValueError("This exact file is already registered.")
            if activate:
                cur.execute("UPDATE public.model_registry SET is_active = FALSE "
                            "WHERE is_active = TRUE")
            cur.execute(
                "INSERT INTO public.model_registry "
                "(model_name, model_type, is_active, metadata, model_blob, created_at) "
                "VALUES (%s, %s, %s, %s, %s, %s) RETURNING model_id",
                (meta["model_name"][:100], MODEL_TYPE, bool(activate),
                 json.dumps(meta), psycopg2.Binary(rep.raw), datetime.now()),
            )
            new_id = cur.fetchone()[0]
        conn.commit()
        return new_id
    except Exception:
        conn.rollback()
        raise


def activate(conn, version_id: int) -> None:
    """Make one registered bundle the active model."""
    _require_admin()
    _ready(conn)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT model_type FROM public.model_registry WHERE model_id = %s",
                        (int(version_id),))
            row = cur.fetchone()
            if not row:
                raise ValueError("That version no longer exists.")
            if row[0] != MODEL_TYPE:
                raise ValueError("Old-format models cannot be activated.")
            cur.execute("UPDATE public.model_registry SET is_active = FALSE "
                        "WHERE is_active = TRUE")
            cur.execute("UPDATE public.model_registry SET is_active = TRUE "
                        "WHERE model_id = %s", (int(version_id),))
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def list_versions(conn) -> list[dict[str, Any]]:
    """Every registered model, newest first. Old random-forest rows are 'legacy'."""
    _require_admin()
    _ready(conn)
    from services.model_registry import ModelRegistry
    ModelRegistry.ensure_schema(conn)
    with conn.cursor() as cur:
        cur.execute("SELECT model_id, model_name, model_type, created_at, is_active, metadata "
                    "FROM public.model_registry ORDER BY created_at DESC, model_id DESC")
        rows = cur.fetchall()
    out = []
    for mid, name, mtype, created, active, meta in rows:
        if isinstance(meta, str):
            try:
                meta = json.loads(meta)
            except Exception:
                meta = {}
        meta = meta or {}
        out.append({
            "id": mid, "model_name": name, "created_at": created,
            "is_active": bool(active), "legacy": mtype != MODEL_TYPE,
            "meta": meta,
        })
    return out


def active_version(conn) -> Optional[dict[str, Any]]:
    for v in list_versions(conn):
        if v["is_active"] and not v["legacy"]:
            return v
    return None
