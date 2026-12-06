"""
Bundle Predictor
================
Scores students with the active model bundle registered in Model
Administration (the six-input model trained in the study notebook).

Flow
----
1. load_active(conn)   - read the active bundle from public.model_registry
                         and check its file fingerprint (sha256).
2. build_inputs(df)    - find each input the bundle lists in the merged
                         office data (by name) and feed it the way the
                         bundle's pipeline expects: text for inputs it
                         one-hot encodes, numbers for the rest.
3. run(bundle, ds)     - score complete students, place them in High /
                         Moderate / Low with the cutoffs saved in Settings,
                         and list incomplete students with what is missing.

A student with any input missing, unreadable or outside the range the model
was trained on is NOT scored: the model would quietly fill the gap with the
training median, which hides a data problem behind a normal-looking score.
They are returned as "incomplete" so the office can correct the record.

Contributions
-------------
For the notebook's pipeline (median imputer -> standard scaler -> logistic
regression) each input's share of a student's score is exact: the change in
log-odds when that input is set back to the training average. Inputs that
raise risk are shown as bars; their percentages add up to 100.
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


ENCODERS: dict[str, Callable[[pd.Series], pd.Series]] = {
    "first_sem_grade":     _numeric,
    "household_income":    _income,
    "entrance_exam_score": _numeric,
    "internet_access":     _yes_no,
    "dedicated_device":    _yes_no,
    "tes_grant":           _yes_no,
}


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
        "input_ranges": data.get("input_ranges") or meta.get("input_ranges") or {},
        # optional hints from the notebook: which inputs are text categories,
        # and explicit value -> number maps for coded inputs
        "categorical": list(data.get("categorical_features") or data.get("cat_cols")
                            or data.get("categorical") or []),
        "value_maps": dict(data.get("value_maps") or data.get("encodings") or {}),
        "bundle_thresholds": thresholds,
        "version_label": meta.get("version_label") or str(data.get("version") or ""),
        "model_name": meta.get("model_name") or "Model bundle",
        "model_db_id": model_db_id,
        "metadata": meta,
        "model_ready": True,
    }


def model_tag(bundle: dict) -> str:
    """Short identifier stored with every prediction, e.g. 'v1 (#7)'."""
    v = bundle.get("version_label") or "bundle"
    return f"{v} (#{bundle.get('model_db_id')})"


# ── Inputs ────────────────────────────────────────────────────────────

def find_columns(headers: list[str], bundle: dict) -> dict[str, Optional[str]]:
    """For each bundle feature, the merged-data column that supplies it.

    Tried in order: the feature's own name, the known aliases of its input,
    then a column whose name starts with the feature name or alias (or the
    other way round), e.g. "first_yr_1st_sem" -> "first_yr_1st_sem_gpa".
    Case, spaces and punctuation are ignored throughout."""
    keyed = {model_inputs._key(h): h for h in headers}
    found: dict[str, Optional[str]] = {}
    for feat, canon in zip(bundle["feature_names"], bundle["canonical"]):
        names = [feat] + (list(model_inputs.MODEL_INPUTS[canon][1]) if canon else [])
        names += list(model_inputs.SOURCE_COLUMNS.get(canon, ()))
        keys = [model_inputs._key(n) for n in names]
        col = next((keyed[k] for k in keys if k in keyed), None)
        if col is None:
            for k in keys:
                if len(k) < 6:
                    continue
                near = [h for hk, h in keyed.items()
                        if len(hk) >= 6 and (hk.startswith(k) or k.startswith(hk))]
                if len(near) == 1:
                    col = near[0]
                    break
        found[feat] = col
    return found


# ── What the pipeline expects ─────────────────────────────────────────

def _is_encoder(est) -> bool:
    n = type(est).__name__
    return n.endswith("Encoder") and n != "LabelEncoder"


def _encoder_in(trans):
    if _is_encoder(trans):
        return trans
    for _, st in getattr(trans, "steps", []) or []:
        if _is_encoder(st):
            return st
    return None


def _inner(est):
    """Estimators wrapped inside est: pipeline steps, and the fitted models
    inside a CalibratedClassifierCV (or similar meta-estimator)."""
    for _, st in getattr(est, "steps", []) or []:
        yield st
    for cc in getattr(est, "calibrated_classifiers_", []) or []:
        inner = getattr(cc, "estimator", None) or getattr(cc, "base_estimator", None)
        if inner is not None:
            yield inner
    for attr in ("estimator", "base_estimator"):
        inner = getattr(est, attr, None)
        if inner is not None and not isinstance(inner, str) and \
                not getattr(est, "calibrated_classifiers_", None):
            yield inner


def _column_transformers(est, out=None, _seen=None):
    out = [] if out is None else out
    _seen = set() if _seen is None else _seen
    if est is None or id(est) in _seen:
        return out
    _seen.add(id(est))
    if type(est).__name__ == "ColumnTransformer":
        out.append(est)
    for st in _inner(est):
        _column_transformers(st, out, _seen)
    return out


def input_plan(bundle: dict) -> dict[str, dict]:
    """Per feature: {"kind": "category"|"number", "categories": [...] or None,
    "unknown_ok": bool}. Read from the fitted pipeline: inputs routed to a
    OneHot/Ordinal encoder are text categories, everything else numbers.
    The bundle's own "categorical_features" list, if any, also counts."""
    feats = list(bundle["feature_names"])
    plan = {f: {"kind": "number", "categories": None, "unknown_ok": True}
            for f in feats}
    for f in bundle.get("categorical") or []:
        if f in plan:
            plan[f]["kind"] = "category"
    try:
        for ct in _column_transformers(bundle.get("model")):
            for _, trans, cols in getattr(ct, "transformers_", []):
                if isinstance(trans, str):
                    continue
                enc = _encoder_in(trans)
                if enc is None:
                    continue
                cols = [cols] if isinstance(cols, str) else list(cols)
                cats = getattr(enc, "categories_", None)
                for j, c in enumerate(cols):
                    if isinstance(c, (int, np.integer)) and 0 <= int(c) < len(feats):
                        c = feats[int(c)]
                    if c not in plan:
                        continue
                    plan[c]["kind"] = "category"
                    if cats is not None and j < len(cats):
                        got = plan[c]["categories"] or []
                        for x in cats[j]:
                            if isinstance(x, float) and math.isnan(x):
                                continue
                            if x not in got:
                                got.append(x)
                        plan[c]["categories"] = got
                    plan[c]["unknown_ok"] = (
                        getattr(enc, "handle_unknown", "error") != "error")
    except Exception:
        pass
    return plan


# ── Encoding one input ────────────────────────────────────────────────

def _blank(v) -> bool:
    return v is None or str(v).strip() in ("", "nan", "None", "NaN")


def _norm(v) -> str:
    return " ".join(str(v).strip().lower().split())


def _as_category(s: pd.Series, info: dict) -> pd.Series:
    """Text value as the encoder knows it (matched ignoring case/spacing).
    Unknown values become None unless the encoder ignores unknowns."""
    known = info.get("categories")
    lookup = {_norm(k): k for k in known} if known else None

    def one(v):
        if _blank(v):
            return None
        t = str(v).strip()
        if lookup is None:
            return t
        if _norm(t) in lookup:
            return lookup[_norm(t)]
        try:   # categories saved as numbers
            f = float(t)
            for k in known:
                if isinstance(k, (int, float, np.integer, np.floating)) and float(k) == f:
                    return k
        except ValueError:
            pass
        return t if info.get("unknown_ok") else None
    return s.map(one).astype(object)


def _as_number(s: pd.Series, feat: str, vmap: Optional[dict] = None,
               extra: Optional[dict] = None) -> pd.Series:
    """Number, Yes/No -> 1/0, or a two-valued text column coded by the
    feature's name: for "dedicated_device" a column of Dedicated/Shared
    gives Dedicated = 1, Shared = 0 (for "shared_device" the reverse)."""
    if vmap:
        m = {_norm(k): float(v) for k, v in vmap.items()}
        return s.map(lambda v: np.nan if _blank(v) else m.get(_norm(v), np.nan)).astype(float)

    fkey = model_inputs._key(feat)
    distinct = {_norm(v) for v in s if not _blank(v)}
    texty = [d for d in distinct if not _is_number(d)]
    named = {}
    if len(distinct) == 2 and len(texty) == 2:
        hit = [d for d in texty if model_inputs._key(d) and model_inputs._key(d) in fkey]
        if len(hit) == 1:
            named = {d: (1.0 if d == hit[0] else 0.0) for d in texty}

    def one(v):
        if _blank(v):
            return np.nan
        t = _norm(v)
        if t in named:
            return named[t]
        if extra and t in extra:
            return extra[t]
        if t in _TRUE:
            return 1.0
        if t in _FALSE:
            return 0.0
        try:
            return float(t.replace(",", ""))
        except ValueError:
            return np.nan
    return s.map(one).astype(float)


def _is_number(t: str) -> bool:
    try:
        float(t.replace(",", ""))
        return True
    except ValueError:
        return False


def _encode(feat: str, canon: Optional[str], s: pd.Series, info: dict, bundle: dict):
    vmap = (bundle.get("value_maps") or {}).get(feat)
    if info["kind"] == "category" and not vmap:
        return _as_category(s, info)
    if vmap:
        return _as_number(s, feat, vmap)
    if canon == "shared_device":
        return _as_number(s, feat, extra={"shared": 1.0, "dedicated": 0.0,
                                          "own": 0.0, "personal": 0.0})
    if canon == "dedicated_device":
        return _as_number(s, feat, extra={"dedicated": 1.0, "own": 1.0,
                                          "personal": 1.0, "shared": 0.0})
    if canon in ("internet_access", "tes_grant"):
        return _as_number(s, feat)
    if canon in ENCODERS:
        return ENCODERS[canon](s)
    return _as_number(s, feat)


def _in_range(v: float, rng) -> bool:
    try:
        lo, hi = float(rng[0]), float(rng[1])
    except Exception:
        return True
    return lo <= v <= hi


def build_inputs(df: pd.DataFrame, bundle: dict):
    """(X, problems, cols): X has the bundle's columns; problems[i] lists what
    is missing for row i (empty list = complete)."""
    cols = find_columns(list(df.columns), bundle)
    plan = bundle.get("_plan") or input_plan(bundle)
    X = pd.DataFrame(index=df.index)
    problems: list[list[str]] = [[] for _ in range(len(df))]
    ranges = bundle.get("input_ranges") or {}
    for feat, canon in zip(bundle["feature_names"], bundle["canonical"]):
        label = model_inputs.label(feat)
        info = plan.get(feat) or {"kind": "number", "categories": None, "unknown_ok": True}
        src = cols.get(feat)
        if src is None:
            X[feat] = None if info["kind"] == "category" else np.nan
            for p in problems:
                p.append(f"{label}: not in the merged data (no '{feat}' column)")
            continue
        values = _encode(feat, canon, df[src], info, bundle)
        X[feat] = values.values
        rng = ranges.get(feat) if info["kind"] == "number" else None
        for i, v in enumerate(values.tolist()):
            if v is None or (isinstance(v, float) and math.isnan(v)):
                raw = df[src].iloc[i]
                if _blank(raw):
                    problems[i].append(f"{label}: missing")
                elif info["kind"] == "category":
                    problems[i].append(
                        f"{label}: '{str(raw).strip()}' is not a value the model was trained on")
                else:
                    problems[i].append(f"{label}: cannot read '{str(raw).strip()}'")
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


def _baseline(pipe, features: list[str], X: pd.DataFrame,
              plan: Optional[dict] = None) -> dict:
    """Reference value of each input: the training average of a number input
    (from the fitted scaler, else the imputer), the imputer's most frequent
    value of a text input; this batch's median / most common value last."""
    plan = plan or {}
    base: dict = {}
    try:
        for ct in _column_transformers(pipe):
            for _, trans, cols in getattr(ct, "transformers_", []):
                if isinstance(trans, str):
                    continue
                cols = [cols] if isinstance(cols, str) else list(cols)
                cols = [features[int(c)] if isinstance(c, (int, np.integer)) else str(c)
                        for c in cols]
                steps = [st for _, st in getattr(trans, "steps", [])] or [trans]
                is_cat = _encoder_in(trans) is not None
                src = None
                if not is_cat:
                    src = next((st.mean_ for st in steps if hasattr(st, "mean_")), None)
                if src is None:
                    src = next((st.statistics_ for st in steps
                                if hasattr(st, "statistics_")), None)
                if src is not None and len(src) == len(cols):
                    for c, m in zip(cols, src):
                        base.setdefault(c, m if is_cat else float(m))
    except Exception:
        pass
    for f in features:
        if f in base:
            continue
        if (plan.get(f) or {}).get("kind") == "category":
            mode = X[f].dropna().mode()
            base[f] = mode.iloc[0] if len(mode) else X[f].iloc[0]
        else:
            med = pd.to_numeric(X[f], errors="coerce").median()
            base[f] = float(med) if pd.notna(med) else 0.0
    return base


def _format(canon: Optional[str], v, raw=None) -> str:
    if canon in ("internet_access", "dedicated_device", "tes_grant", "shared_device"):
        try:
            return "Yes" if float(v) >= 0.5 else "No"
        except (TypeError, ValueError):
            pass
    if raw is not None and not _blank(raw) and not _is_number(str(raw).strip()):
        return str(raw).strip()          # show the student's own text value
    try:
        return f"{float(v):.3g}"
    except (TypeError, ValueError):
        return str(v)


def contributions(pipe, X: pd.DataFrame, bundle: dict,
                  raw: Optional[pd.DataFrame] = None) -> list[list]:
    """Per student: [(feature, label, value, pct), ...] for inputs that raise
    risk, largest first; pct values add up to 100."""
    feats = bundle["feature_names"]
    if X.empty:
        return []
    plan = bundle.get("_plan") or input_plan(bundle)
    base = _baseline(pipe, feats, X, plan)
    full = _log_odds(pipe, X)
    deltas = {}
    for f in feats:
        Xb = X.copy()
        Xb[f] = [base[f]] * len(Xb)
        try:
            deltas[f] = full - _log_odds(pipe, Xb)
        except Exception:
            deltas[f] = np.zeros(len(X))
    cols = (bundle.get("_cols") or {})
    out = []
    for i in range(len(X)):
        ups = [(deltas[f][i], f, c) for f, c in zip(feats, bundle["canonical"])
               if deltas[f][i] > 1e-9]
        total = sum(d for d, _, _ in ups) or 1.0
        ups.sort(key=lambda t: t[0], reverse=True)
        bars = []
        for d, f, c in ups:
            rv = None
            if raw is not None and cols.get(f) in raw.columns:
                rv = raw[cols[f]].iloc[i]
            bars.append((f, model_inputs.label(f), _format(c, X[f].iloc[i], rv),
                         round(d / total * 100)))
        out.append([b for b in bars if b[3] > 0])   # drop bars that round to 0%
    return out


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
    bundle = dict(bundle)
    bundle["_plan"] = input_plan(bundle)
    X, problems, cols = build_inputs(df, bundle)
    bundle["_cols"] = cols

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
        factors = contributions(pipe, Xok, bundle,
                                raw=df.iloc[ok].reset_index(drop=True))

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
