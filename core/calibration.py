"""
Gaze calibration: model, profile persistence and sample collection.

GazeModel
    standardise features → degree-2 polynomial → ridge regression (alpha picked
    by cross-validation), with one round of outlier rejection. Predicts global
    desktop coordinates (multi-monitor aware). Serialised as plain JSON so a
    profile loads in milliseconds without pickling sklearn objects.

CalibrationProfile
    model + monitor layout it was trained on + quality report. Version 4.
    Older (v3, face-bbox iris vector) profiles are rejected so the user is
    asked to recalibrate instead of getting garbage predictions.

CalibrationSession
    Associates timestamped camera observations with where the target *was*
    when the frame was captured (minus smooth-pursuit lag), and drops samples
    right after target jumps and during blinks.
"""

from __future__ import annotations

import bisect
import datetime
import json
import sys
from pathlib import Path

import numpy as np

sys.path.append(str(Path(__file__).parent.parent))
import config
from core.gaze_features import N_FEATURES
from core.arrangement import detect_arrangement
from core.screens import Arrangement, Layout, arrange, remap_point

ALPHAS = (0.3, 1.0, 3.0, 10.0, 30.0, 100.0, 300.0)
CLAMP_MARGIN = 0.25  # inputs may exceed the calibrated range by 25% before clamping


class ProfileError(RuntimeError):
    pass


def _design_powers(n_features, quad_idx):
    """
    Exponent matrix: every feature linear, plus squares/cross-terms ONLY among
    `quad_idx` (the eye features). Head-pose terms stay linear: on real data,
    quadratic head terms exploded to 7,000-86,000 px as soon as the user's
    posture differed from calibration.
    """
    rows = []
    for i in range(n_features):
        r = np.zeros(n_features, np.int64)
        r[i] = 1
        rows.append(r)
    q = list(quad_idx)
    for a_ in range(len(q)):
        for b_ in range(a_, len(q)):
            r = np.zeros(n_features, np.int64)
            r[q[a_]] += 1
            r[q[b_]] += 1
            rows.append(r)
    return np.array(rows)


def _expand(z, powers):
    z = np.atleast_2d(z)
    return np.prod(z[:, None, :] ** powers[None, :, :], axis=2)


def _ridge(P, Y, alpha):
    """Closed-form ridge with unpenalised intercept. Returns (coef (k,2), intercept (2,))."""
    pm, ym = P.mean(0), Y.mean(0)
    Pc, Yc = P - pm, Y - ym
    A = Pc.T @ Pc + alpha * np.eye(P.shape[1])
    coef = np.linalg.solve(A, Pc.T @ Yc)
    return coef, ym - pm @ coef


def target_groups(Y, quantum=6.0):
    """Group samples by calibration dot (all samples of a dot share a target)."""
    return np.unique(np.round(np.asarray(Y, float) / quantum), axis=0, return_inverse=True)[1].ravel()


class GazeModel:
    """
    Standardise → (eye features: degree 2, head features: linear) → ridge.
    The ridge strength is chosen by leave-one-DOT-out cross-validation: all
    samples of a calibration dot are held out together. (Leaving out single
    samples, as before, let near-duplicate samples of the same dot leak into
    training and picked far too little regularisation.)
    Inputs are clamped to the calibrated range so a posture change degrades
    accuracy gracefully instead of sending the prediction off-screen.
    """

    def __init__(self, quad_idx=(0, 1, 2)):
        self.quad_idx = tuple(quad_idx)
        self.mean = self.scale = self.lo = self.hi = None
        self.powers = None
        self.coef = None
        self.intercept = None
        self.alpha = None
        self.n_features = None
        self.cv_error = None

    @property
    def is_trained(self):
        return self.coef is not None

    # ------------------------------------------------------------------
    def _clamp(self, X):
        span = self.hi - self.lo
        return np.clip(X, self.lo - CLAMP_MARGIN * span, self.hi + CLAMP_MARGIN * span)

    def _design(self, X, clamp=True):
        X = np.atleast_2d(np.asarray(X, float))
        if clamp:
            X = self._clamp(X)
        return _expand((X - self.mean) / self.scale, self.powers)

    def _select_alpha(self, P, Y, groups):
        uniq = np.unique(groups)
        if len(uniq) < 5:
            return 10.0, None
        if len(uniq) > 30:
            # continuous targets (sweeps): pool dots into 10 folds, still never splitting a dot
            perm = np.random.default_rng(0).permutation(len(uniq))
            fold_of = dict(zip(uniq, perm % 10))
            groups = np.array([fold_of[g] for g in groups])
            uniq = np.unique(groups)
        best = None
        for alpha in ALPHAS:
            errs = []
            for g in uniq:
                tr, te = groups != g, groups == g
                c, i = _ridge(P[tr], Y[tr], alpha)
                pred = P[te] @ c + i
                if len(np.unique(np.round(Y[te]), axis=0)) == 1:  # one dot: error of its median
                    errs.append(np.linalg.norm(np.median(pred, axis=0) - Y[te][0]))
                else:  # pooled fold: median per-sample error
                    errs.append(np.median(np.linalg.norm(pred - Y[te], axis=1)))
            e = float(np.median(errs))
            if best is None or e < best[1]:
                best = (alpha, e)
        return best

    def fit(self, X, Y, reject_outliers=True, groups=None):
        """X: (N, F) features, Y: (N, 2) targets. Returns training RMS error."""
        X = np.asarray(X, float)
        Y = np.asarray(Y, float)
        if len(X) < 10:
            raise ValueError("need at least 10 samples to train")
        self.n_features = X.shape[1]
        self.quad_idx = tuple(i for i in self.quad_idx if i < self.n_features)
        self.lo, self.hi = X.min(axis=0), X.max(axis=0)
        self.mean = X.mean(axis=0)
        self.scale = X.std(axis=0)
        self.scale[self.scale < 1e-9] = 1.0
        self.powers = _design_powers(self.n_features, self.quad_idx)
        groups = target_groups(Y) if groups is None else np.asarray(groups)

        P = self._design(X, clamp=False)
        self.alpha, self.cv_error = self._select_alpha(P, Y, groups)
        keep = np.ones(len(X), bool)
        for _ in range(2 if reject_outliers else 1):
            coef, icpt = _ridge(P[keep], Y[keep], self.alpha)
            resid = np.linalg.norm(P @ coef + icpt - Y, axis=1)
            med = np.median(resid[keep])
            new_keep = resid < max(3.0 * med, 40.0)
            if new_keep.sum() < max(10, 0.6 * len(X)):
                break
            keep = new_keep
        self.coef, self.intercept = _ridge(P[keep], Y[keep], self.alpha)
        resid = np.linalg.norm(P[keep] @ self.coef + self.intercept - Y[keep], axis=1)
        return float(np.sqrt(np.mean(resid**2)))

    def predict_many(self, X):
        return self._design(X) @ self.coef + self.intercept

    def predict(self, features):
        p = self.predict_many(np.asarray(features, float).reshape(1, -1))[0]
        return float(p[0]), float(p[1])

    def out_of_range(self, features, margin=CLAMP_MARGIN):
        """How far (in calibrated-range units) each feature lies outside what was calibrated."""
        f = np.asarray(features, float)
        span = np.maximum(self.hi - self.lo, 1e-9)
        below = (self.lo - margin * span - f) / span
        above = (f - self.hi - margin * span) / span
        return np.maximum(0.0, np.maximum(below, above))

    # ------------------------------------------------------------------
    def to_dict(self):
        return {
            "n_features": int(self.n_features),
            "quad_idx": list(self.quad_idx),
            "mean": self.mean.tolist(),
            "scale": self.scale.tolist(),
            "lo": self.lo.tolist(),
            "hi": self.hi.tolist(),
            "coef": self.coef.tolist(),
            "intercept": self.intercept.tolist(),
            "alpha": self.alpha,
            "cv_error": self.cv_error,
        }

    @staticmethod
    def from_dict(d):
        m = GazeModel(d.get("quad_idx", (0, 1, 2)))
        m.n_features = int(d["n_features"])
        for k in ("mean", "scale", "lo", "hi", "coef", "intercept"):
            setattr(m, k, np.asarray(d[k], float))
        m.alpha = d.get("alpha")
        m.cv_error = d.get("cv_error")
        m.powers = _design_powers(m.n_features, m.quad_idx)
        if m.coef.shape != (len(m.powers), 2):
            raise ProfileError("model coefficient shape mismatch")
        return m


class GazeMapper:
    """
    Two-stage gaze mapping in *physical* space.

    1. Global model: features → millimetres on the physically arranged desktop
       (real monitor sizes, real left/right order). Eye rotation is roughly
       linear in physical distance, so this space is far easier to fit than
       GNOME's logical pixel layout, and it never has the "sawtooth" that a
       mis-configured display arrangement creates.
    2. Local model per monitor: features → pixels inside that monitor. Each
       monitor has its own distance/angle/size, which one global polynomial
       cannot capture well. Near a physical border the two neighbours' local
       predictions are blended so the circle glides across smoothly.

    predict() returns a point in the *physical pixel* layout of calibration time.
    """

    BLEND_MM = 35.0
    OFF_DESKTOP_MM = 110.0
    MIN_LOCAL_SAMPLES = 60

    def __init__(self, layout: Layout, arrangement: Arrangement):
        self.layout = layout
        self.arrangement = arrangement
        self.mm = arrange(layout, arrangement, "mm")
        self.phys = arrange(layout, arrangement, "px")
        self.global_model = GazeModel()
        self.local: dict[str, GazeModel] = {}

    # ------------------------------------------------------------------
    def _pitch(self, connector):
        return self.layout.by_connector(connector).mm_per_px()

    def fit(self, X, connectors, local_px):
        X = np.asarray(X, float)
        connectors = np.asarray(connectors)
        local_px = np.asarray(local_px, float)
        mm_t = np.zeros_like(local_px)
        for c in set(connectors.tolist()):
            sel = connectors == c
            m = self.mm.by_connector(c)
            k = self._pitch(c)
            mm_t[sel] = local_px[sel] * k + np.array([m.x, m.y])
        stats = {"global_rms_mm": self.global_model.fit(X, mm_t)}
        for c in set(connectors.tolist()):
            sel = connectors == c
            if sel.sum() >= self.MIN_LOCAL_SAMPLES:
                lm = GazeModel()
                stats[f"local_rms_px:{c}"] = lm.fit(X[sel], local_px[sel])
                self.local[c] = lm
        return stats

    def _local_px(self, connector, features, gx_mm, gy_mm):
        """Local pixel prediction for one monitor (local model, sanity-checked against global)."""
        mon = self.layout.by_connector(connector)
        m_mm = self.mm.by_connector(connector)
        k = self._pitch(connector)
        from_global = ((gx_mm - m_mm.x) / k, (gy_mm - m_mm.y) / k)
        lm = self.local.get(connector)
        if lm is None:
            return from_global
        lx, ly = lm.predict(features)
        # A local model extrapolating far outside its monitor is less trustworthy than the global one.
        if not (-0.3 * mon.width <= lx <= 1.3 * mon.width and -0.3 * mon.height <= ly <= 1.3 * mon.height):
            return from_global
        return (lx, ly)

    def predict(self, features):
        gx, gy = self.global_model.predict(features)
        x0, y0, x1, y1 = self.mm.bounds()
        off = self.OFF_DESKTOP_MM
        if gx < x0 - off or gx > x1 + off or gy < y0 - off or gy > y1 + off:
            return None  # looking away from all screens
        m = self.mm.nearest_monitor(gx, gy)
        lx, ly = self._local_px(m.connector, features, gx, gy)
        pm = self.phys.by_connector(m.connector)
        px, py = pm.x + lx, pm.y + ly

        # Blend with the physically adjacent monitor near the shared edge.
        order = self.arrangement._full_order(self.layout)
        i = order.index(m.connector)
        ax = 0 if self.arrangement.axis == "x" else 1
        lo = m.x if ax == 0 else m.y
        hi = lo + (m.width if ax == 0 else m.height)
        g = gx if ax == 0 else gy
        for j, edge in ((i - 1, lo), (i + 1, hi)):
            if 0 <= j < len(order) and abs(g - edge) < self.BLEND_MM:
                n = order[j]
                d_inside = abs(g - edge)
                w_m = 0.5 + 0.5 * min(d_inside / self.BLEND_MM, 1.0)
                nlx, nly = self._local_px(n, features, gx, gy)
                pn = self.phys.by_connector(n)
                px = w_m * px + (1 - w_m) * (pn.x + nlx)
                py = w_m * py + (1 - w_m) * (pn.y + nly)
        return (px, py)

    # ------------------------------------------------------------------
    def to_dict(self):
        return {
            "layout": self.layout.to_list(),
            "arrangement": self.arrangement.to_dict(),
            "global": self.global_model.to_dict(),
            "local": {c: m.to_dict() for c, m in self.local.items()},
        }

    @staticmethod
    def from_dict(d):
        mp = GazeMapper(Layout.from_list(d["layout"]), Arrangement.from_dict(d["arrangement"]))
        mp.global_model = GazeModel.from_dict(d["global"])
        mp.local = {c: GazeModel.from_dict(m) for c, m in d.get("local", {}).items()}
        for mdl in [mp.global_model, *mp.local.values()]:
            if mdl.n_features != N_FEATURES:
                raise ProfileError("profile feature set does not match this version")
        return mp


class CalibrationProfile:
    def __init__(self, mapper: GazeMapper, quality=None, created=None, camera_device=None,
                 n_samples=0, stats=None, bias=None, method=None):
        self.mapper = mapper
        self.method = method  # calibration method that produced it (fixation / sweep / ...)
        # Recentre correction (physical px, calibration layout): fixes posture drift
        self.bias = tuple(bias) if bias else (0.0, 0.0)
        self.quality = quality or {}
        self.created = created or datetime.datetime.now().isoformat(timespec="seconds")
        self.camera_device = camera_device
        self.n_samples = n_samples
        self.stats = stats or {}

    @property
    def layout(self):
        return self.mapper.layout

    @property
    def arrangement(self):
        return self.mapper.arrangement

    def physical_layout(self, current_layout: Layout | None = None) -> Layout:
        """Physical pixel layout for the given (current) logical layout."""
        return arrange(current_layout if current_layout and current_layout.monitors else self.layout,
                       self.arrangement, "px")

    def predict(self, features, current_layout: Layout | None = None):
        """Gaze point in the *current physical* layout, or None (looking away / monitor gone)."""
        p = self.mapper.predict(features)
        if p is None:
            return None
        p = (p[0] + self.bias[0], p[1] + self.bias[1])
        if current_layout is None or not current_layout.monitors:
            return p
        return remap_point(p[0], p[1], self.mapper.phys, self.physical_layout(current_layout))

    def predict_unbiased(self, features):
        """Prediction in the calibration's physical layout without the recentre bias."""
        return self.mapper.predict(features)

    def head_out_of_range(self, features):
        """Largest head-pose deviation outside the calibrated range (0 = within range)."""
        oor = self.mapper.global_model.out_of_range(features)
        return float(oor[3:].max()) if len(oor) > 3 else 0.0

    def recommended_focus_size(self):
        return self.quality.get("recommended_focus_size")

    # ------------------------------------------------------------------
    def save(self, path=config.DEFAULT_PROFILE_FILE):
        path = Path(path)
        data = {
            "version": config.PROFILE_VERSION,
            "created": self.created,
            "camera_device": self.camera_device,
            "n_samples": self.n_samples,
            "stats": self.stats,
            "bias": list(self.bias),
            "method": self.method,
            "mapper": self.mapper.to_dict(),
            "quality": self.quality,
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        with open(tmp, "w") as f:
            json.dump(data, f, indent=2)
        tmp.replace(path)

    @staticmethod
    def load(path=config.DEFAULT_PROFILE_FILE):
        path = Path(path)
        if not path.exists():
            raise ProfileError(f"no calibration profile at {path}")
        try:
            with open(path) as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            raise ProfileError(f"unreadable profile: {e}") from e
        if data.get("version") != config.PROFILE_VERSION:
            raise ProfileError(
                f"profile version {data.get('version')} is outdated "
                f"(need {config.PROFILE_VERSION}); please recalibrate"
            )
        try:
            mapper = GazeMapper.from_dict(data["mapper"])
        except (KeyError, ValueError, TypeError) as e:
            raise ProfileError(f"corrupt profile: {e}") from e
        return CalibrationProfile(mapper, data.get("quality"), data.get("created"),
                                  data.get("camera_device"), data.get("n_samples", 0),
                                  data.get("stats"), data.get("bias"), data.get("method"))


def profile_status(path=config.DEFAULT_PROFILE_FILE):
    """(ok: bool, message: str) for UI / startup checks."""
    try:
        CalibrationProfile.load(path)
        return True, "ok"
    except ProfileError as e:
        return False, str(e)


class CalibrationSession:
    """
    Collects (features, target) training pairs.

    The UI calls `set_target(t, x, y, moving)` every animation tick and
    `jump(t)` when the target teleports (new monitor / new hold point). The
    camera thread's observations are added with `add_observation(obs)`; they
    are matched against the target timeline at `obs.timestamp - lag`.
    """

    def __init__(self, lag=config.CALIBRATION_PURSUIT_LAG, settle=config.CALIBRATION_SETTLE_SECONDS):
        self.lag = lag
        self.settle = settle
        self._times: list[float] = []
        self._pos: list[tuple] = []
        self._jumps: list[float] = []
        self.X: list = []
        self.Y: list = []
        self.dropped = {"blink": 0, "settle": 0, "no_face": 0, "no_target": 0}

    def set_target(self, t, x, y):
        self._times.append(t)
        self._pos.append((x, y))

    def jump(self, t):
        self._jumps.append(t)

    def target_at(self, t):
        if not self._times or t < self._times[0]:
            return None
        i = bisect.bisect_right(self._times, t) - 1
        if i >= len(self._times) - 1:
            return self._pos[-1] if t - self._times[-1] < 0.2 else None
        t0, t1 = self._times[i], self._times[i + 1]
        (x0, y0), (x1, y1) = self._pos[i], self._pos[i + 1]
        a = 0.0 if t1 <= t0 else (t - t0) / (t1 - t0)
        return (x0 + a * (x1 - x0), y0 + a * (y1 - y0))

    def _recent_jump(self, t):
        i = bisect.bisect_right(self._jumps, t) - 1
        return i >= 0 and t - self._jumps[i] < self.settle

    def add_observation(self, obs):
        if obs.features is None or obs.face_count < 1:
            self.dropped["no_face"] += 1
            return False
        if obs.blink:
            self.dropped["blink"] += 1
            return False
        t = obs.timestamp - self.lag
        if self._recent_jump(t):
            self.dropped["settle"] += 1
            return False
        tgt = self.target_at(t)
        if tgt is None:
            self.dropped["no_target"] += 1
            return False
        self.X.append(np.asarray(obs.features, float))
        self.Y.append(tgt)
        return True

    def __len__(self):
        return len(self.X)

    def split_by_monitor(self, layout: Layout):
        """Per-sample (connector, local px, local 0..1) for logical target points."""
        conns, local_px, local_norm = [], [], []
        for x, y in self.Y:
            m = layout.nearest_monitor(x, y)
            lx = min(max(x - m.x, 0.0), m.width)
            ly = min(max(y - m.y, 0.0), m.height)
            conns.append(m.connector)
            local_px.append((lx, ly))
            local_norm.append((lx / m.width, ly / m.height))
        return np.array(conns), np.array(local_px, float), np.array(local_norm, float)

    def train(self, layout: Layout, arrangement="auto"):
        """
        Fit a GazeMapper. `arrangement`: "auto" (detect physical arrangement from
        the eye data), "display" (trust GNOME's display settings), an Arrangement,
        or a settings spec like "x:HDMI-1,eDP-1".
        """
        X = np.array(self.X)
        conns, local_px, local_norm = self.split_by_monitor(layout)
        if isinstance(arrangement, Arrangement):
            arr = arrangement
        elif arrangement == "auto":
            arr = detect_arrangement(X, conns, local_norm, layout)
        else:
            arr = Arrangement.parse(arrangement, layout)
        mapper = GazeMapper(layout, arr)
        stats = mapper.fit(X, conns, local_px)
        return mapper, stats
