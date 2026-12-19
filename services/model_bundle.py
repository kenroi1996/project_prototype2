"""
Model Bundle
============
Checks, registers and activates the prediction model, which is built
outside the app (in the study notebooks) and saved as one bundle file.

Bundle format (a dict saved with joblib). The study notebook's own key
names are accepted too: "model" for the pipeline, top-level "val_auc" and
"test_auc", and a "threshold_table" from which the 20% and 40% rows give
the default High and Moderate thresholds.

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
Exactly one version is active. Only the MIS Office may register or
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

def available_columns(conn=None) -> list[str]:
    """Column names an unknown model input can be read from: every column
    in the offices' uploads, plus the merged dataset's standard columns."""
    from services.merge_engine import UNIFIED_FEATURE_MAP
    cols = set(UNIFIED_FEATURE_MAP)
    for aliases in UNIFIED_FEATURE_MAP.values():
        cols.update(aliases)
    if conn is None:
        try:
            from services.data_store import DataStore
            conn = DataStore.get().db_conn
        except Exception:
            conn = None
    if conn is not None:
        try:
            _ready(conn)
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT DISTINCT jsonb_array_elements_text(cols) FROM ("
                    " SELECT DISTINCT row_data->'_columns' AS cols"
                    " FROM public.stg_office_upload"
                    " WHERE jsonb_typeof(row_data->'_columns') = 'array') t")
                cols.update(r[0] for r in cur.fetchall())
            conn.commit()
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
    return sorted(cols)


def unmatched_inputs(features: list[str], conn=None) -> list[str]:
    """The inputs (of those given) that match no column the app can get,
    using the same name matching as the predictor."""
    if not features:
        return []
    from services.bundle_predictor import find_columns
    headers = available_columns(conn)
    found = find_columns(headers, {"feature_names": list(features),
                                   "canonical": [None] * len(features)})
    return [f for f in features if not found.get(f)]


def inspect_bundle(path: str) -> BundleReport:
    """Load a bundle file and run every check. Never raises."""
    rep = BundleReport(path=str(path))
    if not AuthService.is_mis():
        rep.add("Signed in as the MIS Office", False,
                "Only the MIS Office can open model files.")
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

    if not isinstance(data, dict):
        rep.add("File is a saved model bundle", False,
                f"Expected a dictionary; got {type(data).__name__}.")
        return rep
    pipe = _first(data, PIPELINE_KEYS)
    feats = _first(data, FEATURE_KEYS)
    if pipe is None or feats is None:
        missing = [n for n, v in (("model", pipe), ("features", feats)) if v is None]
        rep.add("File is a saved model bundle", False,
                f"No {' or '.join(missing)} found. Keys in this file: "
                + ", ".join(map(str, data.keys())))
        return rep
    rep.add("File is a saved model bundle", True,
            f"{len(data)} keys" + (f", version {data['version']}" if data.get("version") else ""))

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

    # Inputs the app knows are built by its own rules; any other name must
    # be a column the offices actually upload (or the merge produces), or
    # it could never be filled and every student would be incomplete (TC-15).
    known = [f for f in feats if model_inputs.resolve(f)]
    unmatched = unmatched_inputs([f for f in feats if f not in known])
    rep.add("Every input is a known input or an uploaded column", not unmatched,
            (", ".join(model_inputs.label(f) for f in feats)
             + ("" if len(known) == len(feats) else
                f"  ({len(feats) - len(known)} read by column name)"))
            if not unmatched else
            "Not a known input and not in any office upload: "
            + ", ".join(unmatched)
            + ". Rename these inputs in the notebook to the office column names, "
              "or have the office upload those columns first.")

    # Text (one-hot) inputs need the training mean saved by the notebook to
    # explain each score (linear SHAP); all-number bundles do not.
    cat_inputs = list(data.get("categorical") or [])
    if not cat_inputs:
        try:
            from services.bundle_predictor import categories
            cat_inputs = list(categories({**data, "features": list(feats)}))
        except Exception:
            cat_inputs = []
    bg = data.get("shap_background_mean")
    if cat_inputs:
        ok_bg = bg is not None
        detail = ("training mean saved (linear SHAP)" if ok_bg else
                  "This model has text inputs (" + ", ".join(cat_inputs) + "). "
                  "Save shap_background_mean in the bundle (notebook 5).")
        rep.add("Contributing factors can be shown", ok_bg, detail)
    else:
        rep.add("Contributing factors can be shown", True,
                "change in log-odds against the training average")

    thr = _thresholds(data)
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
        import pandas as pd
        # An empty value (None) in every column, typed as object, works
        # for number inputs and for text inputs that go straight into a
        # OneHotEncoder; a float NaN breaks the latter ("ufunc 'isnan'").
        row = pd.DataFrame([[None] * len(feats)], columns=list(feats), dtype=object)
        p = float(pipe.predict_proba(row)[0, 1])
        rep.add("Test score works", 0.0 <= p <= 1.0, f"score {p:.3f} for a blank record")
    except Exception as exc:
        rep.add("Test score works", False, str(exc))

    return _finish(rep, data)


PIPELINE_KEYS = ("pipeline", "model", "estimator")
FEATURE_KEYS = ("features", "feature_names", "feature_cols")


def _first(data: dict, keys):
    for k in keys:
        if data.get(k) is not None:
            return data[k]
    return None


def _table_rows(data: dict) -> list[dict]:
    """The threshold table with each row as {"flag_%": n, "threshold": p}.
    Accepts the notebook's {"flag_share": "20%", "probability_threshold": p}
    rows as well as the older {"flag_%": 20, "threshold": p} ones."""
    out = []
    for row in data.get("threshold_table") or []:
        if not isinstance(row, dict):
            continue
        share = row.get("flag_%", row.get("flag_share", row.get("flag_pct")))
        thr = row.get("threshold", row.get("probability_threshold"))
        try:
            pct = float(str(share).replace("%", "").strip())
            if pct <= 1:
                pct *= 100
            out.append({**row, "flag_%": round(pct, 1), "threshold": float(thr)})
        except (TypeError, ValueError):
            continue
    return out


def _thresholds(data: dict) -> dict:
    """Explicit thresholds, else the 20% / 40% rows of the threshold table, else defaults."""
    if isinstance(data.get("thresholds"), dict):
        return data["thresholds"]
    by_pct = {round(r["flag_%"]): r["threshold"] for r in _table_rows(data)}
    if 20 in by_pct and 40 in by_pct:
        return {"high": by_pct[20], "moderate": by_pct[40]}
    return dict(DEFAULT_THRESHOLDS)


def is_calibrated(pipe) -> bool:
    """True when the model's scores are calibrated probabilities (a fitted
    CalibratedClassifierCV, alone or as the last step of a pipeline)."""
    if pipe is None:
        return False
    if getattr(pipe, "calibrated_classifiers_", None):
        return True
    steps = getattr(pipe, "steps", None)
    if steps:
        return is_calibrated(steps[-1][1])
    return "calibrat" in type(pipe).__name__.lower()


def meta_is_calibrated(meta: Optional[dict]) -> bool:
    """From a registry record: the saved flag, or, for models registered
    before the flag existed, the model's name ("CalibratedClassifierCV",
    "... (calibrated)")."""
    meta = meta or {}
    if "calibrated" in meta:
        return bool(meta["calibrated"])
    return "calibrat" in str(meta.get("model_name", "")).lower()


def score_name(calibrated: bool) -> str:
    """What a model's 0-100 value is called on screen (FR12)."""
    return "Calibrated probability" if calibrated else "Risk score"


def score_note(calibrated: bool) -> str:
    return ("The model is calibrated: a value of 30% means about 30 in 100 "
            "similar students were at risk." if calibrated else
            "The model is not calibrated: the value ranks students by risk "
            "and is not a probability.")


def _model_name(data: dict, pipe) -> str:
    if data.get("model_name"):
        return str(data["model_name"])
    est, calibrated = pipe, False
    cals = getattr(pipe, "calibrated_classifiers_", None)
    if cals:
        calibrated = True
        est = getattr(cals[0], "estimator", None) or getattr(cals[0], "base_estimator", est)
    if hasattr(est, "steps"):
        est = est.steps[-1][1]
    kind = type(est).__name__
    pretty = {"LogisticRegression": "Logistic regression"}.get(kind, kind)
    if calibrated:
        pretty += " (calibrated)"
    n = len(_first(data, FEATURE_KEYS) or [])
    return f"{pretty}, {n} inputs" + (f" ({data['version']})" if data.get("version") else "")


def _finish(rep: BundleReport, data: dict) -> BundleReport:
    thr = _thresholds(data)
    metrics = data.get("metrics") or {}
    pipe = _first(data, PIPELINE_KEYS)
    feats = list(_first(data, FEATURE_KEYS) or [])
    ci = data.get("test_ci95")
    rep.meta = {
        "format":           BUNDLE_FORMAT,
        "model_name":       _model_name(data, pipe),
        "calibrated":       is_calibrated(pipe),
        "version_label":    str(data.get("version") or ""),
        "features":         feats,
        "feature_labels":   [model_inputs.label(f) for f in feats],
        "feature_count":    len(feats),
        "thresholds":       {"high": float(thr.get("high", DEFAULT_THRESHOLDS["high"])),
                             "moderate": float(thr.get("moderate", DEFAULT_THRESHOLDS["moderate"]))},
        "val_auc":          _num(metrics.get("val_auc", data.get("val_auc"))),
        "test_auc":         _num(metrics.get("test_auc", data.get("test_auc"))),
        "test_ci95":        [_num(x) for x in ci] if isinstance(ci, (list, tuple)) else None,
        "training_cohorts": data.get("training_cohorts") or data.get("trained_on"),
        "test_cohort":      data.get("test_cohort"),
        "trained_at":       str(data.get("trained_at") or data.get("created") or ""),
        "prediction_moment": data.get("prediction_moment"),
        "score_note":       data.get("score_note"),
        "threshold_table":  ModelRegistryJSON.safe(_table_rows(data)),
        "input_ranges":     ModelRegistryJSON.safe(data.get("input_ranges") or {}),
        "file_name":        Path(rep.path).name,
        "sha256":           hashlib.sha256(rep.raw).hexdigest() if rep.raw else "",
        "size_bytes":       len(rep.raw),
    }
    rep.ok = bool(rep.checks) and all(c.ok for c in rep.checks)
    return rep


class ModelRegistryJSON:
    @staticmethod
    def safe(obj):
        from services.model_registry import ModelRegistry
        return ModelRegistry._make_json_safe(obj)


def _num(v):
    try:
        return round(float(v), 4)
    except (TypeError, ValueError):
        return None


# ── Registry (model_registry table) ───────────────────────────────────────────

def _require_admin():
    # FR7: registering and activating model bundles is the MIS Office's job.
    if not AuthService.is_mis():
        raise PermissionError("Only the MIS Office can manage the model.")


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
            cur.execute("SELECT COUNT(*) FROM public.model_registry")
            version = f"v{cur.fetchone()[0] + 1}"
            meta["version"] = version
            cur.execute(
                "INSERT INTO public.model_registry "
                "(model_name, model_type, version, is_active, metadata, model_blob, created_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING model_id",
                (meta["model_name"][:100], MODEL_TYPE, version, bool(activate),
                 json.dumps(meta), psycopg2.Binary(rep.raw), datetime.now()),
            )
            new_id = cur.fetchone()[0]
        from services.activity_logger import ActivityLogger
        ActivityLogger.log(conn, action="MODEL_REGISTERED", entity_type="MODEL",
                           entity_id=version,
                           description=f"Registered model {version} ({meta['model_name']})"
                                       + (" and made it active." if activate else "."),
                           new_values={"version": version, "active": bool(activate),
                                       "sha256": meta.get("sha256")})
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
                        "WHERE model_id = %s RETURNING version", (int(version_id),))
            ver = (cur.fetchone() or [str(version_id)])[0]
        from services.activity_logger import ActivityLogger
        ActivityLogger.log(conn, action="MODEL_ACTIVATED", entity_type="MODEL",
                           entity_id=str(ver),
                           description=f"Made model {ver} the active model.")
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def list_versions(conn) -> list[dict[str, Any]]:
    """Every registered model, newest first (MIS Office only)."""
    _require_admin()
    return _versions(conn)


def _versions(conn, active_only: bool = False) -> list[dict[str, Any]]:
    """Registered models, newest first. Old random-forest rows are 'legacy'.
    No permission check: reading which model is active is allowed for
    everyone (the Guidance pages show it)."""
    _ready(conn)
    with conn.cursor() as cur:
        cur.execute("SELECT model_id, model_name, model_type, created_at, is_active, "
                    "metadata, version FROM public.model_registry "
                    + ("WHERE is_active " if active_only else "")
                    + "ORDER BY created_at DESC, model_id DESC")
        rows = cur.fetchall()
    conn.commit()
    out = []
    for mid, name, mtype, created, active, meta, version in rows:
        if isinstance(meta, str):
            try:
                meta = json.loads(meta)
            except Exception:
                meta = {}
        meta = meta or {}
        if version and not meta.get("version"):
            meta["version"] = version
        out.append({
            "id": mid, "model_name": name, "created_at": created,
            "is_active": bool(active), "legacy": mtype != MODEL_TYPE,
            "meta": meta,
        })
    return out


def active_version(conn) -> Optional[dict[str, Any]]:
    for v in _versions(conn, active_only=True):
        if v["is_active"] and not v["legacy"]:
            return v
    return None
