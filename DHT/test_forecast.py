import os
import tempfile
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

import joblib
import numpy as np
import pandas as pd
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .forecast import run_forecast
from .ml.features import load_csv, make_features_core, resample_df
from .models import Dht11, Forecast, Incident, Operateur


def frame(values, freq="20min"):
    idx = pd.date_range("2026-01-01", periods=len(values), freq=freq, tz="UTC")
    return pd.DataFrame({"temperature": values, "humidity": 60.0}, index=idx)


class FeaturesTests(SimpleTestCase):
    def test_echantillonnage_sans_moyenne(self):
        df, _ = resample_df(frame(np.arange(61.0), "1min"), step_min=20)
        self.assertEqual(df["temperature"].tolist()[-3:], [20.0, 40.0, 60.0])

    def test_seuls_les_trous_courts_sont_combles(self):
        df, _ = resample_df(frame([1, np.nan, 3, np.nan, np.nan, 6]), step_min=20)
        self.assertEqual(df["temperature"].iloc[1], 2.0)
        self.assertTrue(df["temperature"].iloc[3:5].isna().all())

    def test_variables_de_base_sans_information_future(self):
        values = list(np.linspace(3, 6, 40))
        full = make_features_core(frame(values))
        past = make_features_core(frame(values[:30]))
        pd.testing.assert_frame_equal(full.iloc[:30], past, check_freq=False)

    def test_dates_csv_en_heure_de_casablanca(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "synth.csv")
            with open(path, "w") as f:
                f.write("Timestamp,Temperature\n2026-01-01 12:00:00,4\n2026-10-01 12:00:00,4\n")
            # Maroc : UTC+1 en janvier 2026, UTC+0 depuis le 20/09/2026 (tzdata >= 2026c)
            self.assertEqual(list(load_csv(path).index.hour), [11, 12])


class TrainModelTests(TestCase):
    def test_entrainement_base_et_etendu_sur_csv_synthetique(self):
        n = 6000
        t = np.arange(n)
        data = pd.DataFrame(
            {
                "Timestamp": pd.date_range("2026-01-01", periods=n, freq="1min"),
                "Temperature": 5 + 4 * np.sin(t / 90),
                "Humidity": 60.0,
                "Ambient_Temp": 24.0,
                "Door_Status": (t % 200 < 10).astype(int),
                "Compressor": (t % 60 < 30).astype(int),
                "Power_Status": 1,
            }
        )
        with tempfile.TemporaryDirectory() as folder, override_settings(MODELS_DIR=folder):
            path = os.path.join(folder, "synth.csv")
            data.to_csv(path, index=False)
            out = StringIO()
            call_command("train_model", csv=path, device_id="test", extended=True, stdout=out)
            core = joblib.load(os.path.join(folder, "forecast_core_test.joblib"))
            extended = joblib.load(os.path.join(folder, "forecast_extended_test.joblib"))

        self.assertIn("MAE à +120 min", out.getvalue())
        self.assertEqual(sorted(core["models"]), [20, 40, 60, 80, 100, 120])
        self.assertEqual(core["columns"], list(make_features_core(frame([4.0] * 30)).columns))
        self.assertNotIn("compressor", core["columns"])
        self.assertIn("compressor", extended["columns"])


class FakeModel:
    def __init__(self, delta):
        self.delta = delta

    def predict(self, x):
        return np.array([self.delta])


@patch("DHT.services.envoyer_push", return_value=0)
@patch("DHT.services.envoyer_telegram", return_value=False)
@patch("DHT.services.envoyer_email", return_value=True)
class ForecastServiceTests(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        override = override_settings(MODELS_DIR=folder.name)
        override.enable()
        self.addCleanup(override.disable)
        joblib.dump(
            {
                "step_min": 20,
                "columns": list(make_features_core(frame([4.0] * 30)).columns),
                "models": {m: FakeModel(m / 20) for m in range(20, 121, 20)},
            },
            os.path.join(folder.name, "forecast_core_test.joblib"),
        )
        for role, name in ((Operateur.Role.TECH, "tech"), (Operateur.Role.CEO, "ceo")):
            user = get_user_model().objects.create_user(name, f"{name}@example.com")
            Operateur.objects.create(user=user, role=role, telephone="0")

    def measure(self, temp=5.0, age=1):
        row = Dht11.objects.create(device_id="test", temp=temp, hum=60)
        Dht11.objects.filter(pk=row.pk).update(dt=timezone.now() - timedelta(minutes=age))

    def test_depassement_duree_et_alerte_unique_au_technicien(self, email, telegram, push):
        self.measure()
        call_command("run_forecast", once=True)
        call_command("run_forecast", once=True)

        first = Forecast.objects.order_by("created_at").first()
        # 5 °C + 1 °C par pas : hors seuil (> 8) de +80 à +120 min
        self.assertEqual((first.breach_start_min, first.breach_duration_min), (80, 60))
        self.assertEqual(first.breach_extreme, 11.0)
        email.assert_called_once()
        self.assertEqual(email.call_args.args[0].username, "tech")
        self.assertIn("au moins 60 min", email.call_args.args[1])
        self.assertIn("non confirmée", email.call_args.args[1])
        self.assertFalse(Incident.objects.exists())

    def test_pas_de_prevision_si_mesure_ancienne_ou_modele_absent(self, email, telegram, push):
        self.measure(age=45)
        self.assertIsNone(run_forecast("test", 2, 8))
        self.assertIsNone(run_forecast("inconnu", 2, 8))
        email.assert_not_called()

    def test_sans_device_id_puis_nouvel_appareil(self, email, telegram, push):
        folder = settings.MODELS_DIR
        os.rename(
            os.path.join(folder, "forecast_core_test.joblib"),
            os.path.join(folder, "forecast_core_default.joblib"),
        )
        self.measure()
        Dht11.objects.update(device_id="")
        call_command("run_forecast", once=True)
        self.assertEqual(Forecast.objects.get().device_id, "default")

        self.measure()  # appareil "test", sans modèle propre
        self.assertIsNotNone(run_forecast("test", 2, 8))


class ForecastApiTests(TestCase):
    url = "/api/forecast/default/"

    def login(self, operator=True):
        user = get_user_model().objects.create_user("u", "u@example.com")
        if operator:
            Operateur.objects.create(user=user, role=Operateur.Role.TECH, telephone="0")
        self.client.force_login(user)

    def test_acces_reserve_aux_operateurs(self):
        self.assertIn(self.client.get(self.url).status_code, (401, 403))
        self.login(operator=False)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_absence_puis_prevision(self):
        self.login()
        self.assertFalse(self.client.get(self.url).json()["available"])
        Forecast.objects.create(
            device_id="default", measured_at=timezone.now(), temp_plus_2h=9,
            curve={"20": 6, "40": 9}, breach_expected=True, breach_start_min=40,
        )
        data = self.client.get(self.url).json()
        self.assertEqual([p["y"] for p in data["points"]], [6, 9])
        self.assertEqual(data["breach_start_min"], 40)
        self.assertEqual(self.client.get("/graph_temp/").status_code, 200)
        self.assertContains(self.client.get("/"), "forecast-box")


@patch("DHT.services.envoyer_push", return_value=0)
@patch("DHT.services.envoyer_telegram", return_value=False)
@patch("DHT.services.envoyer_email", return_value=True)
class PostForecastIntegrationTests(TestCase):
    url = reverse("api_post")

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        override = override_settings(MODELS_DIR=folder.name)
        override.enable()
        self.addCleanup(override.disable)
        joblib.dump(
            {
                "step_min": 20,
                "columns": list(make_features_core(frame([4.0] * 30)).columns),
                "models": {m: FakeModel(m / 20) for m in range(20, 121, 20)},
            },
            os.path.join(folder.name, "forecast_core_default.joblib"),
        )
        user = get_user_model().objects.create_user("tech", "tech@example.com")
        Operateur.objects.create(user=user, role=Operateur.Role.TECH, telephone="0")

    def test_prevision_creee_apres_post_et_aucune_alerte_par_defaut(self, email, telegram, push):
        response = self.client.post(
            self.url,
            data={"temp": 5.0, "hum": 60.0},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(Dht11.objects.count(), 1)
        self.assertEqual(Forecast.objects.count(), 1)

        forecast = Forecast.objects.get()
        self.assertEqual(forecast.device_id, "default")
        self.assertTrue(forecast.breach_expected)
        self.assertFalse(forecast.alert_sent)
        email.assert_not_called()
        telegram.assert_not_called()
        push.assert_not_called()

    def test_post_reussit_si_prevision_echoue(self, email, telegram, push):
        with patch("DHT.api.run_forecast", side_effect=RuntimeError("erreur prévision")):
            with self.assertLogs("DHT.api", level="ERROR") as logs:
                response = self.client.post(
                    self.url,
                    data={"temp": 5.0, "hum": 60.0},
                    content_type="application/json",
                )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(Dht11.objects.count(), 1)
        self.assertEqual(Forecast.objects.count(), 0)
        self.assertTrue(any("erreur prévision" in msg for msg in logs.output))
        email.assert_not_called()

    @override_settings(PREVENTIVE_ALERT_ENABLED=True)
    def test_alerte_preventive_envoyee_si_activee_et_post_survit_si_alerte_echoue(self, email, telegram, push):
        response = self.client.post(
            self.url,
            data={"temp": 5.0, "hum": 60.0},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertTrue(Forecast.objects.get().alert_sent)
        email.assert_called_once()

        with patch("DHT.api.send_preventive_alert", side_effect=RuntimeError("erreur alerte")):
            with self.assertLogs("DHT.api", level="ERROR") as logs:
                response2 = self.client.post(
                    self.url,
                    data={"temp": 5.0, "hum": 60.0},
                    content_type="application/json",
                )
        self.assertEqual(response2.status_code, 201)
        self.assertEqual(Dht11.objects.count(), 2)
        self.assertTrue(any("erreur alerte" in msg for msg in logs.output))

    @override_settings(FORECAST_ON_MEASURE=False)
    def test_pas_de_prevision_si_desactivee(self, email, telegram, push):
        response = self.client.post(
            self.url,
            data={"temp": 5.0, "hum": 60.0},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(Dht11.objects.count(), 1)
        self.assertEqual(Forecast.objects.count(), 0)
        email.assert_not_called()
