"""Préparation des données et construction des variables (features) ML.

Cohérence entraînement / production :
- ``make_features_core`` n'utilise QUE ``temperature``, ``humidity`` et des variables
  dérivées (retards, moyennes/écarts-types glissants, pente, heure de la journée).
  Ces variables sont disponibles en temps réel dans le modèle ``Dht11``.
- ``make_features_extended`` ajoute ``ambient_temp``, ``door_status``, ``compressor``
  et ``power_status`` uniquement pour l'entraînement comparatif ou si ces champs sont
  un jour alimentés en base en temps réel.
"""

from __future__ import annotations

import logging
import math
import os
from pathlib import Path
from typing import Mapping

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

# Intervalle de mesure en production (minutes)
STEP_MIN = int(os.environ.get("STEP_MIN", "20"))
# Trou maximal comblé (en pas) ; les trous plus longs restent vides
MAX_INTERP_STEPS = 1
CSV_TIMEZONE = "Africa/Casablanca"
# Identifiant des mesures qui n'ont pas encore de device_id
DEFAULT_DEVICE_ID = os.environ.get("DEFAULT_DEVICE_ID", "default")

# Retards (en nombre de pas) pour la température dans le modèle de base
TEMP_LAGS: tuple[int, ...] = (0, 1, 2, 3, 6, 12, 24)

# Retards (en nombre de pas) pour la température ambiante dans le modèle étendu
AMBIENT_LAGS: tuple[int, ...] = (0, 1, 3, 6)

# Fenêtres glissantes (en nombre de pas)
ROLLING_WINDOWS: tuple[int, ...] = (6, 12)

# Colonnes canoniques
CORE_RAW_COLS: tuple[str, ...] = ("temperature", "humidity")
EXTENDED_RAW_COLS: tuple[str, ...] = (
    "ambient_temp",
    "door_status",
    "compressor",
    "power_status",
)
ALL_RAW_COLS: tuple[str, ...] = CORE_RAW_COLS + EXTENDED_RAW_COLS

# Alias possibles dans l'en-tête CSV (comparés en minuscules sans espaces/underscores superflus)
COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "timestamp": ("timestamp", "time", "datetime", "date_time", "date", "dt", "ts"),
    "temperature": ("temperature", "temp", "temp_c", "temperature_c", "t"),
    "humidity": ("humidity", "hum", "rh", "humidity_pct", "humidite"),
    "ambient_temp": (
        "ambient_temp",
        "ambient_temperature",
        "temp_ambiante",
        "ambient",
        "t_amb",
        "ext_temp",
    ),
    "door_status": (
        "door_status",
        "door",
        "door_open",
        "door_state",
        "porte",
        "etat_porte",
    ),
    "compressor": (
        "compressor",
        "compressor_status",
        "compressor_state",
        "comp",
        "compresseur",
    ),
    "power_status": (
        "power_status",
        "power",
        "power_state",
        "mains_power",
        "alimentation",
    ),
}

# Valeurs textuelles reconnues pour la normalisation binaire 0/1
_POSITIVE_TOKENS = {
    "door_status": {"1", "1.0", "true", "yes", "oui", "on", "open", "opened", "ouvert", "ouverte"},
    "compressor": {"1", "1.0", "true", "yes", "oui", "on", "running", "active", "marche", "actif"},
    "power_status": {"1", "1.0", "true", "yes", "oui", "on", "ok", "up", "powered", "normal", "actif"},
}

_NEGATIVE_TOKENS = {
    "door_status": {"0", "0.0", "false", "no", "non", "off", "closed", "close", "ferme", "fermé", "fermee", "fermée"},
    "compressor": {"0", "0.0", "false", "no", "non", "off", "stopped", "stop", "inactive", "arret", "arrêt", "inactif"},
    "power_status": {"0", "0.0", "false", "no", "non", "off", "ko", "down", "cut", "outage", "coupure", "inactif"},
}


def _norm_colname(name: str) -> str:
    return name.strip().lower().replace(" ", "_").replace("-", "_")


def infer_column_mapping(columns: list[str], overrides: Mapping[str, str] | None = None) -> dict[str, str]:
    """Déduit le mapping ``nom_canonique -> nom_colonne_csv`` depuis l'en-tête.

    ``overrides`` peut être fourni sous la forme ``{"temperature": "MaTemp", ...}``.
    """
    normalized_header = {_norm_colname(col): col for col in columns}
    resolved: dict[str, str] = {}

    if overrides:
        for canonical, col_name in overrides.items():
            if not col_name:
                continue
            if col_name in columns:
                resolved[canonical] = col_name
            elif _norm_colname(col_name) in normalized_header:
                resolved[canonical] = normalized_header[_norm_colname(col_name)]
            else:
                raise ValueError(
                    f"Colonne '{col_name}' (pour '{canonical}') introuvable dans l'en-tête CSV : {list(columns)}"
                )

    for canonical, aliases in COLUMN_ALIASES.items():
        if canonical in resolved:
            continue
        for alias in aliases:
            if alias in normalized_header:
                resolved[canonical] = normalized_header[alias]
                break

    for required in ("timestamp", "temperature"):
        if required not in resolved:
            raise ValueError(
                f"Colonne obligatoire '{required}' introuvable dans l'en-tête CSV : {list(columns)}. "
                "Précisez-la via le paramètre mapping."
            )
    return resolved


def normalize_binary_series(series: pd.Series, column_key: str) -> pd.Series:
    """Normalise une série binaire (numérique, booléen ou texte ON/OFF, Open/Closed…) en float 0.0 / 1.0."""
    positives = _POSITIVE_TOKENS.get(column_key, {"1", "1.0", "true", "yes", "oui", "on"})
    negatives = _NEGATIVE_TOKENS.get(column_key, {"0", "0.0", "false", "no", "non", "off"})

    def _convert(val):
        if pd.isna(val):
            return np.nan
        if isinstance(val, (bool, np.bool_)):
            return 1.0 if val else 0.0
        if isinstance(val, (int, float, np.number)):
            fval = float(val)
            if not math.isfinite(fval):
                return np.nan
            if fval == 0.0:
                return 0.0
            if fval == 1.0:
                return 1.0
            return 1.0 if fval > 0 else 0.0
        token = str(val).strip().lower()
        if not token:
            return np.nan
        if token in positives:
            return 1.0
        if token in negatives:
            return 0.0
        try:
            fval = float(token.replace(",", "."))
            if not math.isfinite(fval):
                return np.nan
            return 1.0 if fval > 0 else 0.0
        except ValueError:
            return np.nan

    return series.map(_convert).astype("float64")


def _to_utc_index(ts_series: pd.Series, naive_tz: str = "UTC") -> pd.DatetimeIndex:
    """Convertit une série de timestamps en ``DatetimeIndex`` UTC."""
    parsed = pd.to_datetime(ts_series, errors="coerce")
    if getattr(parsed.dt, "tz", None) is None:
        # Timestamps naïfs localisés dans `naive_tz` puis convertis en UTC
        localized = parsed.dt.tz_localize(naive_tz, ambiguous="NaT", nonexistent="NaT")
        return pd.DatetimeIndex(localized.dt.tz_convert("UTC"), name="timestamp")
    return pd.DatetimeIndex(parsed.dt.tz_convert("UTC"), name="timestamp")


def load_csv(
    path: str | Path,
    mapping: Mapping[str, str] | None = None,
    naive_tz: str = CSV_TIMEZONE,
    device_id: str = DEFAULT_DEVICE_ID,
) -> pd.DataFrame:
    """Lit un CSV d'entraînement, normalise les colonnes et passe les horodatages en UTC."""
    csv_path = Path(path)
    if not csv_path.is_file():
        raise FileNotFoundError(f"Fichier CSV introuvable : {csv_path}")

    raw = pd.read_csv(csv_path)
    # Si le CSV contient un device_id, on ne garde que cet appareil
    id_col = next((c for c in raw.columns if _norm_colname(c) == "device_id"), None)
    if id_col:
        ids = raw[id_col].fillna("").astype(str).str.strip().replace("", DEFAULT_DEVICE_ID)
        raw = raw[ids == device_id].reset_index(drop=True)
        if raw.empty:
            raise ValueError(f"Aucune ligne du CSV pour l'appareil '{device_id}'.")
    resolved = infer_column_mapping(list(raw.columns), overrides=mapping)

    ts_idx = _to_utc_index(raw[resolved["timestamp"]], naive_tz=naive_tz)
    data: dict[str, pd.Series] = {}

    for col in ("temperature", "humidity", "ambient_temp"):
        if col in resolved:
            data[col] = pd.to_numeric(raw[resolved[col]], errors="coerce").astype("float64")
        elif col == "humidity":
            data[col] = pd.Series(np.nan, index=raw.index, dtype="float64")

    for bin_col in ("door_status", "compressor", "power_status"):
        if bin_col in resolved:
            data[bin_col] = normalize_binary_series(raw[resolved[bin_col]], bin_col)

    df = pd.DataFrame(data)
    df.index = ts_idx
    df.index.name = "timestamp"
    df = df[df.index.notna()]
    df = df.sort_index()
    if df.index.has_duplicates:
        df = df.groupby(level=0).mean(numeric_only=True)
    return df


def load_df(device_id: str, since=None) -> pd.DataFrame:
    """Charge les mesures ``Dht11`` depuis la base pour ``device_id`` (horodatages en UTC)."""
    from DHT.models import Dht11

    ids = ["", device_id] if device_id == DEFAULT_DEVICE_ID else [device_id]
    qs = Dht11.objects.filter(device_id__in=ids).order_by("dt")
    if since is not None:
        qs = qs.filter(dt__gte=since)

    rows = list(qs.values("dt", "temp", "hum"))
    if not rows:
        empty_idx = pd.DatetimeIndex([], tz="UTC", name="timestamp")
        return pd.DataFrame(
            {"temperature": pd.Series(dtype="float64"), "humidity": pd.Series(dtype="float64")},
            index=empty_idx,
        )

    df = pd.DataFrame(rows).rename(columns={"dt": "timestamp", "temp": "temperature", "hum": "humidity"})
    df.index = _to_utc_index(df["timestamp"], naive_tz="UTC")
    df = df[["temperature", "humidity"]].copy()
    df["temperature"] = pd.to_numeric(df["temperature"], errors="coerce").astype("float64")
    df["humidity"] = pd.to_numeric(df["humidity"], errors="coerce").astype("float64")
    df = df[df.index.notna()].sort_index()
    if df.index.has_duplicates:
        df = df.groupby(level=0).mean(numeric_only=True)
    return df


def infer_step_min(df: pd.DataFrame, default: int = 5) -> int:
    """Déduit le pas de temps médian (en minutes entières >= 1) depuis l'index temporel."""
    if df is None or len(df) < 2:
        return max(1, int(default))
    diffs = df.index.to_series().diff().dropna().dt.total_seconds() / 60.0
    diffs = diffs[diffs > 0]
    if diffs.empty:
        return max(1, int(default))
    median_min = float(diffs.median())
    if not math.isfinite(median_min) or median_min <= 0:
        return max(1, int(default))
    return max(1, int(round(median_min)))


def _short_gap_mask(series: pd.Series, max_steps: int) -> pd.Series:
    """Vrai pour les valeurs présentes et les trous d'au plus ``max_steps`` pas."""
    missing = series.isna()
    gap_size = missing.groupby((~missing).cumsum()).transform("sum")
    return ~missing | (gap_size <= max_steps)


def resample_df(
    df: pd.DataFrame,
    step_min: int | None = None,
    max_interp_steps: int = MAX_INTERP_STEPS,
    offset_min: int | None = None,
) -> tuple[pd.DataFrame, int]:
    """Rééchantillonne le DataFrame à un pas régulier ``step_min`` minutes.

    - Chaque point est la dernière mesure instantanée connue (pas de moyenne).
    - ``offset_min=None`` : grille calée sur la dernière mesure (production) ;
      sinon grille décalée de ``offset_min`` minutes (entraînement).
    - Seuls les trous d'au plus ``max_interp_steps`` pas sont comblés.
    """
    resolved_step = max(1, int(step_min)) if step_min is not None else infer_step_min(df)
    if df is None or df.empty:
        cols = list(df.columns) if df is not None else list(CORE_RAW_COLS)
        empty_idx = pd.DatetimeIndex([], tz="UTC", name="timestamp")
        return pd.DataFrame({c: pd.Series(dtype="float64") for c in cols}, index=empty_idx), resolved_step

    work = df.copy()
    if work.index.tz is None:
        work.index = work.index.tz_localize("UTC")
    else:
        work.index = work.index.tz_convert("UTC")
    work = work.sort_index()

    rule = f"{resolved_step}min"
    grid = {"origin": "end"} if offset_min is None else {"origin": "epoch", "offset": f"{offset_min}min"}
    resampled = work.resample(rule, closed="right", label="right", **grid).last()

    for col in resampled.columns:
        series = resampled[col]
        binary = col in ("door_status", "compressor", "power_status")
        filled = series.ffill() if binary else series.interpolate(method="linear", limit_area="inside")
        resampled[col] = filled.where(_short_gap_mask(series, max_interp_steps))

    resampled.index.name = "timestamp"
    return resampled, resolved_step


def has_extended_columns(df: pd.DataFrame) -> bool:
    """Vérifie si les quatre colonnes étendues existent et contiennent au moins une valeur."""
    if df is None or df.empty:
        return False
    return all(col in df.columns and df[col].notna().any() for col in EXTENDED_RAW_COLS)


def _consecutive_state_duration(series: pd.Series, step_min: int) -> pd.Series:
    """Calcule la durée (en minutes) pendant laquelle la série binaire est restée dans son état actuel."""
    values = series.to_numpy(dtype="float64")
    durations = np.full(len(values), np.nan, dtype="float64")
    run_len = 0
    prev_state = np.nan
    for i, val in enumerate(values):
        if np.isnan(val):
            run_len = 0
            prev_state = np.nan
            continue
        state = 1.0 if val >= 0.5 else 0.0
        if not np.isnan(prev_state) and state == prev_state:
            run_len += 1
        else:
            run_len = 1
            prev_state = state
        durations[i] = run_len * float(step_min)
    return pd.Series(durations, index=series.index, dtype="float64")


def make_features_core(df: pd.DataFrame) -> pd.DataFrame:
    """Construit les variables du modèle de base (disponibles en temps réel en DB).

    Variables produites :
    - retards de la température : 0, 1, 2, 3, 6, 12, 24 pas ;
    - humidité (valeur courante) ;
    - moyennes et écarts-types glissants de la température (fenêtres 6 et 12 pas) ;
    - pente de la température sur 3 pas ;
    - heure de la journée (fractionnelle + encodage cyclique sin/cos).
    """
    if "temperature" not in df.columns:
        raise ValueError("La colonne 'temperature' est requise pour make_features_core.")

    temp = pd.to_numeric(df["temperature"], errors="coerce").astype("float64")
    if "humidity" in df.columns:
        hum = pd.to_numeric(df["humidity"], errors="coerce").astype("float64")
    else:
        hum = pd.Series(np.nan, index=df.index, dtype="float64")

    feats: dict[str, pd.Series] = {}

    for lag in TEMP_LAGS:
        feats[f"temp_lag_{lag}"] = temp.shift(lag)

    feats["humidity"] = hum

    for win in ROLLING_WINDOWS:
        feats[f"temp_roll_mean_{win}"] = temp.rolling(window=win, min_periods=1).mean()
        feats[f"temp_roll_std_{win}"] = temp.rolling(window=win, min_periods=1).std(ddof=0).fillna(0.0)

    feats["temp_slope_3"] = (temp - temp.shift(3)) / 3.0

    idx = df.index
    if getattr(idx, "tz", None) is not None:
        idx_utc = idx.tz_convert("UTC")
    else:
        idx_utc = idx
    hour_frac = idx_utc.hour.astype("float64") + idx_utc.minute.astype("float64") / 60.0
    feats["hour_of_day"] = pd.Series(hour_frac, index=df.index, dtype="float64")
    radians = 2.0 * np.pi * hour_frac / 24.0
    feats["hour_sin"] = pd.Series(np.sin(radians), index=df.index, dtype="float64")
    feats["hour_cos"] = pd.Series(np.cos(radians), index=df.index, dtype="float64")

    return pd.DataFrame(feats, index=df.index)


def make_features_extended(df: pd.DataFrame, step_min: int = 1) -> pd.DataFrame:
    """Construit les variables du modèle étendu (base + capteurs non présents en DB).

    Ajoute :
    - ``ambient_temp`` et ses retards (0, 1, 3, 6 pas) ;
    - ``door_status`` (0/1), nombre d'ouvertures (transitions 0→1) et durée ouverte
      (en minutes) sur les 6 et 12 derniers pas ;
    - ``compressor`` (0/1) et durée dans l'état actuel (en minutes) ;
    - ``power_status`` (0/1).
    """
    missing = [col for col in EXTENDED_RAW_COLS if col not in df.columns]
    if missing:
        raise ValueError(
            f"Colonnes étendues manquantes pour make_features_extended : {missing}"
        )

    step = max(1, int(step_min))
    base = make_features_core(df)
    ext: dict[str, pd.Series] = {}

    ambient = pd.to_numeric(df["ambient_temp"], errors="coerce").astype("float64")
    for lag in AMBIENT_LAGS:
        ext[f"ambient_temp_lag_{lag}"] = ambient.shift(lag)

    door = normalize_binary_series(df["door_status"], "door_status")
    door_binary = (door >= 0.5).astype("float64").where(door.notna(), np.nan)
    door_prev = door_binary.shift(1).fillna(0.0)
    door_open_event = ((door_binary == 1.0) & (door_prev == 0.0)).astype("float64").where(
        door_binary.notna(), np.nan
    )
    ext["door_status"] = door_binary
    for win in ROLLING_WINDOWS:
        ext[f"door_open_count_{win}"] = door_open_event.rolling(window=win, min_periods=1).sum()
        ext[f"door_open_duration_{win}"] = (
            door_binary.rolling(window=win, min_periods=1).sum() * float(step)
        )

    compressor = normalize_binary_series(df["compressor"], "compressor")
    comp_binary = (compressor >= 0.5).astype("float64").where(compressor.notna(), np.nan)
    ext["compressor"] = comp_binary
    ext["compressor_state_duration"] = _consecutive_state_duration(comp_binary, step)

    power = normalize_binary_series(df["power_status"], "power_status")
    power_binary = (power >= 0.5).astype("float64").where(power.notna(), np.nan)
    ext["power_status"] = power_binary

    return pd.concat([base, pd.DataFrame(ext, index=df.index)], axis=1)


def compute_horizons(step_min: int, max_horizon_min: int = 120) -> list[int]:
    """Retourne la liste des horizons en nombre de pas, de 1 pas à ``max_horizon_min`` minutes."""
    step = max(1, int(step_min))
    max_steps = max(1, max_horizon_min // step)
    return list(range(1, max_steps + 1))


def detect_breach_in_curve(
    curve: Mapping[int | str, float],
    low_limit: float,
    high_limit: float,
    step_min: int,
) -> dict:
    """Analyse une courbe ``{minutes: temperature}`` vis-à-vis des seuils ``[low_limit, high_limit]``.

    Retourne :
    - ``breach_expected`` : bool
    - ``breach_start_min`` : premier horizon en dépassement (ou None)
    - ``breach_duration_min`` : nombre de pas en dépassement × ``step_min`` (ou 0)
    - ``breach_extreme`` : température la plus extrême parmi les points en dépassement (ou None)
    """
    if not curve:
        return {
            "breach_expected": False,
            "breach_start_min": None,
            "breach_duration_min": 0,
            "breach_extreme": None,
        }

    ordered = sorted(((int(k), float(v)) for k, v in curve.items()), key=lambda kv: kv[0])
    breach_points: list[tuple[int, float]] = []
    for minutes, temp in ordered:
        if temp < low_limit or temp > high_limit:
            breach_points.append((minutes, temp))

    if not breach_points:
        return {
            "breach_expected": False,
            "breach_start_min": None,
            "breach_duration_min": 0,
            "breach_extreme": None,
        }

    start_min = breach_points[0][0]
    duration_min = len(breach_points) * max(1, int(step_min))

    # Extremum : point le plus éloigné de la plage autorisée [low_limit, high_limit]
    def _severity(val: float) -> float:
        if val > high_limit:
            return val - high_limit
        if val < low_limit:
            return low_limit - val
        return 0.0

    _, extreme_temp = max(breach_points, key=lambda kv: _severity(kv[1]))
    return {
        "breach_expected": True,
        "breach_start_min": start_min,
        "breach_duration_min": duration_min,
        "breach_extreme": round(extreme_temp, 2),
    }


def check_csv_db_consistency(
    csv_df: pd.DataFrame,
    db_df: pd.DataFrame,
) -> list[str]:
    """Compare pas de temps et ordre de grandeur (unités) entre CSV et base.

    Retourne une liste de messages d'avertissement (vide si cohérent).
    """
    warnings: list[str] = []
    if csv_df.empty or db_df.empty:
        return warnings

    csv_step = infer_step_min(csv_df)
    db_step = infer_step_min(db_df)
    if csv_step != db_step:
        warnings.append(
            f"Pas de temps différent entre CSV (~{csv_step} min) et base (~{db_step} min). "
            "Le rééchantillonnage alignera les deux séries, mais vérifiez la pertinence du pas."
        )

    csv_temp = csv_df["temperature"].dropna()
    db_temp = db_df["temperature"].dropna()
    if not csv_temp.empty and not db_temp.empty:
        csv_med = float(csv_temp.median())
        db_med = float(db_temp.median())
        # Heuristique simple °F vs °C (différence importante ou valeurs autour de 35-50)
        if abs(csv_med - db_med) > 15.0 or ((csv_med > 25.0) != (db_med > 25.0)):
            warnings.append(
                f"Écart important de température médiane (CSV={csv_med:.2f}, DB={db_med:.2f}). "
                "Vérifiez que les deux sources utilisent la même unité (°C)."
            )

    if "humidity" in csv_df.columns and "humidity" in db_df.columns:
        csv_hum = csv_df["humidity"].dropna()
        db_hum = db_df["humidity"].dropna()
        if not csv_hum.empty and not db_hum.empty:
            csv_hum_max = float(csv_hum.max())
            db_hum_max = float(db_hum.max())
            if (csv_hum_max <= 1.5) != (db_hum_max <= 1.5):
                warnings.append(
                    f"Unités d'humidité potentiellement différentes "
                    f"(max CSV={csv_hum_max:.2f}, max DB={db_hum_max:.2f} — ratio 0-1 vs %)."
                )

    return warnings