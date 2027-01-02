"""Prévision à +2 h et alerte préventive (indépendantes des incidents)."""

import logging
from datetime import timedelta
from pathlib import Path

import joblib
from django.conf import settings
from django.urls import reverse
from django.utils import timezone

from . import services
from .ml.features import (
    DEFAULT_DEVICE_ID,
    detect_breach_in_curve,
    load_df,
    make_features_core,
    resample_df,
)
from .models import Forecast, Operateur

logger = logging.getLogger(__name__)

MAX_AGE_MIN = 30  # au-delà, la dernière mesure est trop ancienne
ALERT_PAUSE = timedelta(minutes=60)
HORIZON_MIN = 120


def run_forecast(device_id, tmin, tmax):
    """Enregistre et retourne une Forecast, ou None si la prévision est impossible."""
    try:
        folder = Path(getattr(settings, "MODELS_DIR", settings.BASE_DIR / "models"))
        path = folder / f"forecast_core_{device_id}.joblib"
        if not path.is_file():
            # Nouvel appareil sans modèle propre : modèle par défaut
            path = folder / f"forecast_core_{DEFAULT_DEVICE_ID}.joblib"
        if not path.is_file():
            logger.info("Pas de modèle pour '%s' : pas de prévision.", device_id)
            return None
        bundle = joblib.load(path)
        step = bundle["step_min"]
        now = timezone.now()
        df = load_df(device_id, since=now - timedelta(minutes=30 * step))
        df = df[df["temperature"].notna()]
        if df.empty or now - df.index[-1] > timedelta(minutes=MAX_AGE_MIN):
            logger.info("Dernière mesure de '%s' absente ou trop ancienne.", device_id)
            return None

        grid, _ = resample_df(df, step)  # grille calée sur la dernière mesure
        features = make_features_core(grid).iloc[[-1]][bundle["columns"]]
        temp = float(grid["temperature"].iloc[-1])
        curve = {
            minutes: round(temp + float(model.predict(features)[0]), 2)
            for minutes, model in sorted(bundle["models"].items())
        }
        measured_at = df.index[-1].to_pydatetime()
        age = (now - measured_at).total_seconds() / 60
        # Les points déjà passés ne sont plus une prévision
        future = {m: v for m, v in curve.items() if m > age}
        return Forecast.objects.create(
            device_id=device_id,
            measured_at=measured_at,
            temp_plus_2h=curve[max(curve)],
            curve=curve,
            **detect_breach_in_curve(future, tmin, tmax, step),
        )
    except Exception:
        logger.exception("Échec de la prévision pour '%s'.", device_id)
        return None


def send_preventive_alert(forecast, tmin, tmax):
    """Alerte le Technical Fridge Manager, au plus une fois par heure et par appareil."""
    if not forecast.breach_expected:
        return False
    last = load_df(forecast.device_id, since=forecast.measured_at)["temperature"].iloc[-1]
    if not tmin <= last <= tmax:
        return False  # déjà hors seuil : c'est le rôle des incidents réels
    if Forecast.objects.filter(
        device_id=forecast.device_id,
        alert_sent=True,
        created_at__gte=timezone.now() - ALERT_PAUSE,
    ).exists():
        return False
    operateur = services.get_operateur_par_role(Operateur.Role.TECH)
    if operateur is None:
        logger.warning("Alerte préventive : aucun Technical Fridge Manager.")
        return False

    age = (timezone.now() - forecast.measured_at).total_seconds() / 60
    start = max(0, round(forecast.breach_start_min - age))
    at_least = "au moins " if not tmin <= forecast.temp_plus_2h <= tmax else ""
    title = f"[Alerte préventive] {forecast.device_id}"
    message = (
        f"Alerte préventive, prévision non confirmée — capteur {forecast.device_id}\n"
        f"Dépassement prévu dans environ {start} min\n"
        f"Durée estimée : {at_least}{forecast.breach_duration_min} min\n"
        f"Température extrême prévue : {forecast.breach_extreme} °C (seuils : {tmin} à {tmax} °C)"
    )
    url = services._get_site_base_url() + reverse("graph_temp")
    results = [
        services.envoyer_email(operateur.user, message, subject=title),
        services.envoyer_telegram(operateur.user, message),
        services.envoyer_push(operateur.user, title=title, body=message, url=url,
                              tag=f"preventive-{forecast.device_id}"),
    ]
    forecast.alert_sent = any(results)
    forecast.save(update_fields=["alert_sent"])
    return forecast.alert_sent
