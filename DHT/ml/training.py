"""Entraînement et évaluation des modèles de prévision (un modèle par horizon)."""

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

from .features import (
    compute_horizons,
    infer_step_min,
    make_features_core,
    make_features_extended,
    resample_df,
)

TEST_FRACTION = 0.2


def build_dataset(df, step_min, extended=False):
    """Construit (X, cibles, métadonnées) avec un découpage chronologique sans fuite.

    Les cibles sont des écarts T(t+h) - T(t). La grille est décalée pour
    exploiter toutes les lignes d'un CSV plus fréquent que ``step_min``.
    """
    horizons = compute_horizons(step_min)
    cutoff = df.index[int(len(df) * (1 - TEST_FRACTION))]
    purge = pd.Timedelta(minutes=horizons[-1] * step_min)
    xs, ys, metas = [], [], []
    for offset in range(0, step_min, min(infer_step_min(df), step_min)):
        grid, _ = resample_df(df, step_min, offset_min=offset)
        if extended:
            x = make_features_extended(grid, step_min=step_min)
        else:
            x = make_features_core(grid)
        temp = grid["temperature"]
        y = pd.DataFrame({h * step_min: temp.shift(-h) - temp for h in horizons})
        meta = pd.DataFrame(
            {
                "temp": temp,
                "train": grid.index <= cutoff - purge,
                # Évaluation sur une seule grille, comme en production
                "test": (grid.index > cutoff) & (offset == 0),
            }
        )
        keep = temp.notna()
        xs.append(x[keep])
        ys.append(y[keep])
        metas.append(meta[keep])
    return (pd.concat(part, ignore_index=True) for part in (xs, ys, metas))


def fit_models(x, y, mask):
    """Un modèle par horizon ; pas d'arrêt anticipé (il tirerait un jeu aléatoire)."""
    models = {}
    for minutes in y.columns:
        rows = mask & y[minutes].notna()
        if rows.sum() < 50:
            raise ValueError(f"Pas assez de données pour l'horizon +{minutes} min.")
        model = HistGradientBoostingRegressor(early_stopping=False, random_state=0)
        models[int(minutes)] = model.fit(x[rows], y.loc[rows, minutes])
    return models


def predict_deltas(models, x):
    return pd.DataFrame({m: model.predict(x) for m, model in models.items()}, index=x.index)


def mae(pred, true):
    """MAE par horizon (les cibles manquantes sont ignorées)."""
    return (pred - true).abs().mean()


def breach_scores(pred, true, temp, low, high):
    """Détection d'un dépassement à venir, pour les mesures encore dans les seuils."""
    usable = true.notna().all(axis=1) & temp.between(low, high)

    def breaches(deltas):
        values = deltas[usable].add(temp[usable], axis=0)
        return ((values < low) | (values > high)).any(axis=1)

    p, t = breaches(pred), breaches(true)
    tp, fp, fn = int((p & t).sum()), int((p & ~t).sum()), int((~p & t).sum())
    return {
        "points": int(usable.sum()),
        "reels": tp + fn,
        "precision": tp / (tp + fp) if tp + fp else np.nan,
        "rappel": tp / (tp + fn) if tp + fn else np.nan,
        "fausses_alertes": fp,
    }
