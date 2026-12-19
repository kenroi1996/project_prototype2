"""
Bundle Predictor
================
Scores students with the active model bundle registered in Model
Administration (the six-input model trained in the study notebook).

Flow
----
1. load_active(conn)   - read the active bundle from public.model_registry
                         and check its file fingerprint (sha256).
2. build_inputs(df)    - find the six inputs in the merged office data and
                         turn them into the numbers the notebook used.
3. run(bundle, ds)     - score complete students, place them in High /
                         Moderate / Low with the cutoffs saved in Settings,
                         and list incomplete students with what is missing.

A student with any input missing, unreadable or outside the range the model
was trained on is NOT scored: the model would quietly fill the gap with the
training median, which hides a data problem behind a normal-looking score.
They are returned as "incomplete" so the office can correct the record.

Contributions
-------------
When the bundle carries "explain_model" (the logistic-regression pipeline
inside the calibrated model) and "shap_background_mean" (model_v2, saved by
notebook 5), each input's contribution is its linear SHAP value:
coef x (transformed value - training mean), with one-hot columns of the same
input summed. Values are log-odds of the uncalibrated logistic model; Platt
recalibration keeps their sign and order. They describe what the model
weighs, not what causes non-completion.

Older all-numeric bundles (model_v1) keep the earlier method: the change in
log-odds when an input is set back to the training average.

Either way, inputs that raise risk are shown as bars whose percentages add
up to 100.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
from typing import Any, Callable, Optional

import numpy as np
import pandas as pd

from services import model_inputs
from services.model_bundle import MODEL_TYPE, PIPELINE_KEYS, FEATURE_KEYS

INCOMPLETE = "incomplete"
INCOMPLETE_LABEL = "Incomplete"

_TRUE = {"1", "yes", "y", "true", "t", "with", "has", "available"}
_FALSE = {"0", "no", "n", "false", "f", "none", "without", "not available"}


# ── Encoders ──────────────────────────────────────────────────────────
# How each input becomes a number. These must match the study notebook
# exactly; anything a rule cannot read becomes "missing", never a guess.
# Confirmed against the notebook's cleaning log: grades and exam scores as
# numbers; internet/device "coded 1/0"; income "bands ranked 1-7 (lowest to
# highest)"; tes_scholar from the TES award number (see MergeEngine).

# The seven monthly household income bands used in training, ranked as the
# notebook did (sorted by lower bound, "Below" first).
INCOME_BANDS = (
    "Below ₱9,520.00 per month",
    "Between ₱9,520.00 and ₱19,040.00 per month",
    "Between ₱19,040.00 and ₱38,080.00 per month",
    "Between ₱38,080.00 and ₱66,640.00 per month",
    "Between ₱66,640.00 and ₱114,240.00 per month",
    "Between ₱114,240.00 and ₱190,400.00 per month",
    "Above ₱190,400.00 per month",
)


def _band_key(text: str) -> str:
    """Compare labels ignoring case, spaces, commas, ₱/PHP and '.00'."""
    t = str(text).lower().replace("php", "").replace("₱", "")
    t = t.replace(",", "").replace(".00", "")
    return "".join(t.split())


_INCOME_RANK = {_band_key(b): float(i + 1) for i, b in enumerate(INCOME_BANDS)}


def _income(s: pd.Series) -> pd.Series:
    """Band label -> 1..7. A bare number 1-7 is taken as the rank already.
    Any other text is unreadable (the student is listed as incomplete)."""
    def one(v):
        t = str(v).strip()
        if t in ("", "nan", "None"):
            return np.nan
        rank = _INCOME_RANK.get(_band_key(t))
        if rank is not None:
            return rank
        try:
            f = float(t)
            return f if f in (1, 2, 3, 4, 5, 6, 7) else np.nan
        except ValueError:
            return np.nan
    return s.map(one).astype(float)

def _numeric(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.astype(str).str.strip().replace({"": None}),
                         errors="coerce")


def _yes_no(s: pd.Series) -> pd.Series:
    def one(v):
        t = str(v).strip().lower()
        if t in _TRUE:
            return 1.0
        if t in _FALSE:
            return 0.0
        try:
            f = float(t)
            return f if f in (0.0, 1.0) else np.nan
        except ValueError:
            return np.nan
    return s.map(one).astype(float)


def _device_shared(s: pd.Series) -> pd.Series:
    """Notebook: device_shared = 1 when device_availability == "Shared", else 0.
    Also accepts a column already coded Yes/No or 1/0. Blank is missing."""
    def one(v):
        t = str(v).strip()
        low = t.lower()
        if low in ("", "nan", "none"):
            return np.nan
        if low == "shared":
            return 1.0
        if low in _TRUE or low in _FALSE or low in ("0", "1", "0.0", "1.0"):
            return _yes_no(pd.Series([t])).iloc[0]
        return 0.0          # any other availability answer (e.g. "Own device")
    return s.map(one).astype(float)


def _number_or_yes_no(s: pd.Series) -> pd.Series:
    num = _numeric(s)
    yn = _yes_no(s)
    return num.where(num.notna(), yn)


ENCODERS: dict[str, Callable[[pd.Series], pd.Series]] = {
    "first_sem_grade":     _numeric,
    "household_income":    _income,
    "entrance_exam_score": _numeric,
    "internet_access":     _yes_no,
    "dedicated_device":    _yes_no,
    "tes_grant":           _yes_no,
    "device_shared":       _device_shared,
}

# Blank categories the notebook filled before training (2_clean: blanks in
# residence_type -> "Unknown"). Others stay missing (student is incomplete).
_BLANK_AS_UNKNOWN = {"residence_type"}


# ── Loading ───────────────────────────────────────────────────────────

def _ready(conn) -> None:
    try:
        import psycopg2.extensions as ext
        if conn.get_transaction_status() == ext.TRANSACTION_STATUS_INERROR:
            conn.rollback()
    except Exception:
        pass


def load_active(conn) -> Optional[dict[str, Any]]:
    """The active registered bundle, ready to score; None if there is none.

    Only bundles that passed the admin's checks in Model Administration can
    be active, and the stored file must still match its recorded sha256.
    """
    if conn is None:
        return None
    _ready(conn)
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT model_id, metadata, model_blob FROM public.model_registry "
                "WHERE is_active = TRUE AND model_type = %s "
                "ORDER BY created_at DESC LIMIT 1", (MODEL_TYPE,))
            row = cur.fetchone()
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    if not row:
        return None
    model_db_id, meta, blob = row
    if isinstance(meta, str):
        meta = json.loads(meta or "{}")
    meta = meta or {}
    raw = bytes(blob)
    if meta.get("sha256") and hashlib.sha256(raw).hexdigest() != meta["sha256"]:
        raise ValueError("The stored model file does not match its fingerprint. "
                         "Register the bundle again in Model Administration.")
    import joblib
    data = joblib.load(io.BytesIO(raw))
    pipe = next((data[k] for k in PIPELINE_KEYS if k in data), None)
    features = list(next((data[k] for k in FEATURE_KEYS if k in data), []))
    thresholds = meta.get("thresholds") or {}
    return {
        "kind": "bundle",
        "model": pipe,
        "feature_names": features,
        "canonical": [model_inputs.resolve(f) for f in features],
        "numeric": list(data.get("numeric") or []),
        "categorical": list(data.get("categorical") or []),
        "explain_model": explain_pipeline(data),
        "shap_background_mean": data.get("shap_background_mean"),
        "input_ranges": data.get("input_ranges") or meta.get("input_ranges") or {},
        "bundle_thresholds": thresholds,
        "version_label": meta.get("version_label") or str(data.get("version") or ""),
        "model_name": meta.get("model_name") or "Model bundle",
        "model_db_id": model_db_id,
        "metadata": meta,
        # Calibrated model -> its scores are probabilities (FR12 wording).
        "calibrated": (bool(meta["calibrated"]) if "calibrated" in meta
                       else _is_calibrated(pipe) or "calibrat" in
                       str(meta.get("model_name", "")).lower()),
        "model_ready": True,
    }


def _is_calibrated(pipe) -> bool:
    from services.model_bundle import is_calibrated
    return is_calibrated(pipe)


def model_tag(bundle: dict) -> str:
    """Short identifier stored with every prediction, e.g. 'v1 (#7)'."""
    v = bundle.get("version_label") or "bundle"
    return f"{v} (#{bundle.get('model_db_id')})"


# ── Inputs ────────────────────────────────────────────────────────────

def find_columns(headers: list[str], bundle: dict) -> dict[str, Optional[str]]:
    """For each bundle feature, the merged-data column that supplies it."""
    keyed = {model_inputs._key(h): h for h in headers}
    found: dict[str, Optional[str]] = {}
    for feat, canon in zip(bundle["feature_names"], bundle["canonical"]):
        col = keyed.get(model_inputs._key(feat))
        if col is None and canon:
            for alias in model_inputs.MODEL_INPUTS[canon][1]:
                col = keyed.get(model_inputs._key(alias))
                if col:
                    break
        if col is None:
            # Close name: one column that starts with the input's name or
            # an alias, e.g. "first_yr_1st_sem" -> "first_yr_1st_sem_gpa".
            names = [feat] + (list(model_inputs.MODEL_INPUTS[canon][1]) if canon else [])
            for k in (model_inputs._key(n) for n in names):
                if len(k) < 6:
                    continue
                near = [h for hk, h in keyed.items()
                        if len(hk) >= 6 and (hk.startswith(k) or k.startswith(hk))]
                if len(near) == 1:
                    col = near[0]
                    break
        found[feat] = col
    return found


def explain_pipeline(bundle: dict):
    """The plain prep -> classifier Pipeline: the bundle's "explain_model",
    or the one inside a CalibratedClassifierCV, or the model itself."""
    if bundle.get("explain_model") is not None:
        return bundle["explain_model"]
    model = next((bundle[k] for k in PIPELINE_KEYS if bundle.get(k) is not None), None)
    cals = getattr(model, "calibrated_classifiers_", None)
    if cals:
        return cals[0].estimator
    return model


def categories(bundle: dict) -> dict[str, list]:
    """{feature: categories the model was trained on} for one-hot inputs."""
    out: dict[str, list] = {}
    pipe = explain_pipeline(bundle)
    try:
        steps = getattr(pipe, "named_steps", {})
        prep = steps.get("prep") or next(
            (st for st in steps.values() if hasattr(st, "transformers_")), None)
        for _, trans, cols in prep.transformers_:
            if isinstance(trans, str):
                continue
            steps = getattr(trans, "named_steps", None)
            encs = list(steps.values()) if steps else [trans]
            for enc in encs:
                if hasattr(enc, "categories_"):
                    for c, cats in zip(cols, enc.categories_):
                        out[str(c)] = [str(x) for x in cats]
    except Exception:
        pass
    for f in bundle.get("categorical") or []:
        out.setdefault(f, [])
    return out


def _category(s: pd.Series, known: list, blank_unknown: bool) -> pd.Series:
    """Match text to the training spelling (case and spacing ignored).
    Unreadable or blank values become None (student is incomplete)."""
    lookup = {" ".join(k.lower().split()): k for k in known}
    def one(v):
        t = "" if v is None else str(v).strip()
        if t.lower() in ("", "nan", "none"):
            return "Unknown" if blank_unknown and (not known or "Unknown" in known) else None
        if not known:
            return t
        return lookup.get(" ".join(t.lower().split()))
    return s.map(one).astype(object)


def _in_range(v: float, rng) -> bool:
    try:
        lo, hi = float(rng[0]), float(rng[1])
    except Exception:
        return True
    return lo <= v <= hi


def build_inputs(df: pd.DataFrame, bundle: dict):
    """(X, problems): X has the bundle's columns; problems[i] lists what is
    missing for row i (empty list = complete)."""
    cols = find_columns(list(df.columns), bundle)
    X = pd.DataFrame(index=df.index)
    problems: list[list[str]] = [[] for _ in range(len(df))]
    ranges = bundle.get("input_ranges") or {}
    cats = categories(bundle)
    for feat, canon in zip(bundle["feature_names"], bundle["canonical"]):
        label = model_inputs.label(feat)
        src = cols.get(feat)
        is_cat = feat in cats or canon in model_inputs.CATEGORICAL_INPUTS
        if src is None:
            X[feat] = None if is_cat else np.nan
            for p in problems:
                p.append(f"{label}: not in the merged data")
            continue
        if is_cat:
            values = _category(df[src], cats.get(feat, []),
                               canon in _BLANK_AS_UNKNOWN or feat in _BLANK_AS_UNKNOWN)
        else:
            # Inputs the app has no rule for: a number, or Yes/No as 1/0.
            values = ENCODERS.get(canon, _number_or_yes_no)(df[src])
        X[feat] = values.values
        rng = None if is_cat else ranges.get(feat)
        for i, v in enumerate(values.tolist()):
            if v is None or (isinstance(v, float) and math.isnan(v)):
                raw = df[src].iloc[i]
                shown = "" if raw is None else str(raw).strip()
                problems[i].append(f"{label}: missing" if shown in ("", "nan", "None")
                                   else f"{label}: cannot read '{shown}'")
            elif rng is not None and not _in_range(float(v), rng):
                problems[i].append(f"{label}: {v:g} is outside {rng[0]}–{rng[1]}")
    return X, problems, cols


# ── Scoring ───────────────────────────────────────────────────────────

def _log_odds(pipe, X: pd.DataFrame) -> np.ndarray:
    if hasattr(pipe, "decision_function"):
        try:
            return np.asarray(pipe.decision_function(X), dtype=float)
        except Exception:
            pass
    p = np.clip(pipe.predict_proba(X)[:, 1], 1e-9, 1 - 1e-9)
    return np.log(p / (1 - p))


def _baseline(pipe, features: list[str], X: pd.DataFrame) -> dict[str, float]:
    """The training average of each input (from the fitted scaler), or the
    imputer's value, or this batch's median as a last resort."""
    base: dict[str, float] = {}
    try:
        prep = pipe.named_steps.get("prep")
        for _, trans, cols in getattr(prep, "transformers_", []):
            steps = getattr(trans, "named_steps", {})
            src = None
            for st in steps.values():
                if hasattr(st, "mean_"):
                    src = st.mean_
                    break
            if src is None:
                for st in steps.values():
                    if hasattr(st, "statistics_"):
                        src = st.statistics_
                        break
            if src is not None:
                for c, m in zip(cols, src):
                    base[str(c)] = float(m)
    except Exception:
        pass
    for f in features:
        if f not in base:
            med = pd.to_numeric(X[f], errors="coerce").median()
            base[f] = float(med) if pd.notna(med) else 0.0
    return base


def _format(canon: Optional[str], v) -> str:
    if isinstance(v, str):
        return v
    if canon in ("internet_access", "dedicated_device", "tes_grant", "device_shared"):
        return "Yes" if v >= 0.5 else "No"
    return f"{v:.3g}"


def _source_feature(name: str, feats: list[str]) -> str:
    """'cat__residence_type_Boarding House' -> 'residence_type'."""
    raw = name.split("__", 1)[-1]
    if raw in feats:
        return raw
    for f in sorted(feats, key=len, reverse=True):      # longest prefix wins
        if raw.startswith(f + "_"):
            return f
    raise KeyError(f"Cannot match model column {name!r} to an input")


def linear_shap(bundle: dict, X: pd.DataFrame) -> pd.DataFrame:
    """Exact linear SHAP per student x input (log-odds of the logistic model).
    Needs bundle["shap_background_mean"] (saved by notebook 5)."""
    pipe = explain_pipeline(bundle)
    prep, clf = pipe.named_steps["prep"], pipe.steps[-1][1]
    feats = list(bundle["feature_names"])
    Xt = np.asarray(prep.transform(X[feats]), dtype=float)
    mean_t = np.asarray(bundle["shap_background_mean"], dtype=float)
    if mean_t.shape[-1] != Xt.shape[1]:
        raise ValueError("shap_background_mean does not match the model's columns")
    phi = (Xt - mean_t) * np.asarray(clf.coef_[0], dtype=float)
    names = list(prep.get_feature_names_out())
    groups = [_source_feature(n, feats) for n in names]
    out = pd.DataFrame(phi, columns=names).T.groupby(groups, sort=False).sum().T
    return out.reindex(columns=feats, fill_value=0.0)


def _bars(deltas_row: dict, X: pd.DataFrame, i: int, bundle: dict) -> list:
    ups = [(d, f, c) for (f, c) in zip(bundle["feature_names"], bundle["canonical"])
           for d in [deltas_row[f]] if d > 1e-9]
    total = sum(d for d, _, _ in ups) or 1.0
    ups.sort(key=lambda t: t[0], reverse=True)
    bars = [(f, model_inputs.label(f), _format(c, X[f].iloc[i]),
             round(d / total * 100)) for d, f, c in ups]
    return [b for b in bars if b[3] > 0]   # drop bars that round to 0%


def contributions(pipe, X: pd.DataFrame, bundle: dict) -> list[list]:
    """Per student: [(feature, label, value, pct), ...] for inputs that raise
    risk, largest first; pct values add up to 100."""
    feats = bundle["feature_names"]
    if X.empty:
        return []
    if bundle.get("shap_background_mean") is not None:
        phi = linear_shap(bundle, X)
        return [_bars(phi.iloc[i].to_dict(), X, i, bundle) for i in range(len(X))]
    if any(f in categories(bundle) for f in feats):
        # Categorical bundle without a saved background: no exact method.
        return [[] for _ in range(len(X))]
    base = _baseline(pipe, feats, X)
    full = _log_odds(pipe, X)
    deltas = {}
    for f in feats:
        Xb = X.copy()
        Xb[f] = base[f]
        deltas[f] = full - _log_odds(pipe, Xb)
    return [_bars({f: deltas[f][i] for f in feats}, X, i, bundle)
            for i in range(len(X))]


def classify(p: float, high: float, moderate: float) -> str:
    if p >= high:
        return "high_risk"
    if p >= moderate:
        return "moderate_risk"
    return "low_risk"


def run(bundle: dict, unified_dataset: dict, progress_cb=None):
    """Score the merged dataset. Returns a PredictionResult."""
    from services.prediction_engine import (
        PredictionEngine, PredictionResult, risk_label)
    from services.system_config import SystemConfig

    cb = progress_cb or (lambda s, p: None)
    headers = list(unified_dataset.get("headers") or [])
    rows = list(unified_dataset.get("rows") or [])
    if not headers or not rows:
        return PredictionResult(success=False, errors=["The merged dataset is empty."])

    cb("Reading student details…", 10)
    # Reuse the engine's student-detail extraction; a row number rides along
    # as a pseudo-feature so each student lines up with their inputs.
    rows_n = [list(r) + [str(i)] for i, r in enumerate(rows)]
    _, sids, metas, raw = PredictionEngine._prepare(
        headers + ["__row__"], rows_n, ["__row__"], "")
    if not sids:
        return PredictionResult(success=False, errors=[
            "No student IDs were found in the merged dataset."])
    order = [int(float(r["__row__"])) for r in raw]

    df = pd.DataFrame([rows[i] for i in order], columns=headers)
    cb("Building the model inputs…", 25)
    X, problems, _ = build_inputs(df, bundle)

    high = SystemConfig.risk_high_cutoff()
    moderate = SystemConfig.risk_moderate_cutoff()
    tag = model_tag(bundle)

    ok = [i for i, p in enumerate(problems) if not p]
    cb(f"Scoring {len(ok)} complete students…", 45)
    pipe = bundle["model"]
    probas = np.array([])
    factors: list = []
    if ok:
        Xok = X.iloc[ok].reset_index(drop=True)
        probas = pipe.predict_proba(Xok)[:, 1]
        cb("Working out each student's main factors…", 70)
        factors = contributions(pipe, Xok, bundle)

    predictions = []
    pos = {i: k for k, i in enumerate(ok)}
    for i, sid in enumerate(sids):
        meta = metas[i]
        base = {
            "student_id": sid,
            "name": meta.get("name", "—"),
            "program": meta.get("program", "—"),
            "college": meta.get("college", "—"),
            "gwa": meta.get("gwa", "—"),
            "absences": meta.get("absences", "—"),
            "model_version": tag,
            "calibrated": bool(bundle.get("calibrated")),
            **{k: v for k, v in meta.items()},
        }
        if i in pos:
            k = pos[i]
            p = float(probas[k])
            cat = classify(p, high, moderate)
            f = factors[k]
            base.update({
                "score": round(p * 100, 1), "category": cat,
                "label": risk_label(cat),
                "factor": f[0][1] if f else "—",
                "shap_factors": f, "missing_inputs": [],
            })
        else:
            base.update({
                "score": None, "category": INCOMPLETE, "label": INCOMPLETE_LABEL,
                "factor": "—", "shap_factors": [],
                "missing_inputs": problems[i],
            })
        predictions.append(base)

    cb("Building summary…", 90)
    scored = [p for p in predictions if p["category"] != INCOMPLETE]
    summary = PredictionEngine._build_summary(scored)
    summary.incomplete = len(predictions) - len(scored)
    summary.model_version = tag
    cb("Done ✅", 100)
    # Only scored students go into the results the other pages read;
    # incomplete ones are listed separately for correction.
    result = PredictionResult(success=True, predictions=scored, summary=summary)
    result.incomplete = [p for p in predictions if p["category"] == INCOMPLETE]
    result.model_version = tag
    return result


def refresh_store(store=None) -> Optional[dict]:
    """Load the active bundle into DataStore (or clear it if none is active).
    Called at login and right before every prediction run, so activating a
    different version in Model Administration takes effect immediately."""
    from services.data_store import DataStore
    store = store or DataStore.get()
    conn = store.db_conn
    try:
        bundle = load_active(conn)
    except Exception as exc:
        print(f"[BundlePredictor] Could not load the active model: {exc}")
        bundle = None
    store.trained_model = bundle
    store.model_ready = bundle is not None
    try:
        store._notify("trained_model")
    except Exception:
        pass
    return bundle
