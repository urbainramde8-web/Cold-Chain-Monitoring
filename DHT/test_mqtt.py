from datetime import datetime, timezone as dt_timezone
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.test import TestCase
from django.urls import reverse

from DHT.management.commands.mqtt_listener import (
    build_mqtt_client,
    extract_device_id,
    process_mqtt_message,
)
from DHT.models import Device, Dht11

LOGGER_NAME = "DHT.management.commands.mqtt_listener"


class MqttListenerTests(TestCase):
    def test_extract_device_id_valide_et_invalide(self):
        self.assertEqual(extract_device_id("sensors/esp8266-001/dht11"), "esp8266-001")
        self.assertIsNone(extract_device_id("sensors//dht11"))
        self.assertIsNone(extract_device_id("sensors/esp8266-001"))
        self.assertIsNone(extract_device_id("sensors/+/dht11"))
        self.assertIsNone(extract_device_id("sensors/#/dht11"))
        self.assertIsNone(extract_device_id(""))

    @patch("DHT.management.commands.mqtt_listener.close_old_connections")
    @patch("DHT.management.commands.mqtt_listener.traiter_mesure")
    def test_topic_et_payload_valides_appellent_traiter_mesure(
        self, mock_traiter, mock_close_conn
    ):
        Device.objects.create(device_id="esp8266-001", nom="Chambre froide 1")
        payload = json.dumps({"temperature": 24.5, "humidity": 60.0}).encode("utf-8")

        before = datetime.now(dt_timezone.utc)
        mesure = process_mqtt_message("sensors/esp8266-001/dht11", payload)
        after = datetime.now(dt_timezone.utc)

        mock_close_conn.assert_called_once()
        mock_traiter.assert_called_once()
        called_mesure = mock_traiter.call_args.args[0]
        self.assertEqual(called_mesure.pk, mesure.pk)
        self.assertEqual(called_mesure.device_id, "esp8266-001")
        self.assertAlmostEqual(called_mesure.temp, 24.5)
        self.assertAlmostEqual(called_mesure.hum, 60.0)
        # Timestamp de réception serveur en UTC
        self.assertEqual(called_mesure.dt.utcoffset().total_seconds(), 0)
        self.assertTrue(before <= called_mesure.dt <= after)

        device = Device.objects.get(device_id="esp8266-001")
        self.assertEqual(device.derniere_reception, called_mesure.dt)

    @patch("DHT.management.commands.mqtt_listener.traiter_mesure")
    def test_json_invalide_ignore_sans_exception(self, mock_traiter):
        with self.assertLogs(LOGGER_NAME, level="WARNING") as logs:
            result = process_mqtt_message("sensors/esp8266-001/dht11", b"{pas du json")

        self.assertIsNone(result)
        mock_traiter.assert_not_called()
        self.assertEqual(Dht11.objects.count(), 0)
        self.assertIn("JSON invalide", "\n".join(logs.output))

        # Octets non UTF-8
        with self.assertLogs(LOGGER_NAME, level="WARNING"):
            result_bin = process_mqtt_message("sensors/esp8266-001/dht11", b"\xff\xfe")
        self.assertIsNone(result_bin)
        mock_traiter.assert_not_called()

    @patch("DHT.management.commands.mqtt_listener.traiter_mesure")
    def test_champ_manquant_ou_non_numerique_ignore_et_logge(self, mock_traiter):
        cas_invalides = [
            {"temperature": 5.0},
            {"humidity": 50.0},
            {},
            {"temperature": "5.0", "humidity": 50.0},
            {"temperature": 5.0, "humidity": "chaud"},
            {"temperature": None, "humidity": 50.0},
            {"temperature": True, "humidity": 50.0},
            {"temperature": 5.0, "humidity": False},
        ]
        for payload_dict in cas_invalides:
            with self.subTest(payload=payload_dict):
                raw = json.dumps(payload_dict).encode("utf-8")
                with self.assertLogs(LOGGER_NAME, level="WARNING"):
                    result = process_mqtt_message("sensors/esp8266-001/dht11", raw)
                self.assertIsNone(result)

        mock_traiter.assert_not_called()
        self.assertEqual(Dht11.objects.count(), 0)

    @patch("DHT.management.commands.mqtt_listener.traiter_mesure")
    def test_temperature_ou_humidite_hors_plage_ignoree(self, mock_traiter):
        cas_hors_plage = [
            {"temperature": -40.1, "humidity": 50.0},
            {"temperature": 80.1, "humidity": 50.0},
            {"temperature": 5.0, "humidity": -0.1},
            {"temperature": 5.0, "humidity": 100.1},
        ]
        for payload_dict in cas_hors_plage:
            with self.subTest(payload=payload_dict):
                raw = json.dumps(payload_dict).encode("utf-8")
                with self.assertLogs(LOGGER_NAME, level="WARNING"):
                    result = process_mqtt_message("sensors/esp8266-001/dht11", raw)
                self.assertIsNone(result)

        mock_traiter.assert_not_called()
        self.assertEqual(Dht11.objects.count(), 0)

        # Les bornes exactes du DHT11 restent acceptées
        for payload_dict in (
            {"temperature": -40.0, "humidity": 0.0},
            {"temperature": 80.0, "humidity": 100.0},
        ):
            raw = json.dumps(payload_dict).encode("utf-8")
            self.assertIsNotNone(process_mqtt_message("sensors/esp8266-001/dht11", raw))
        self.assertEqual(mock_traiter.call_count, 2)

    @patch("DHT.management.commands.mqtt_listener.traiter_mesure")
    def test_appareil_inconnu_cree_automatiquement_avec_warning(self, mock_traiter):
        self.assertFalse(Device.objects.filter(device_id="esp8266-nouveau").exists())
        payload = json.dumps({"temperature": 5.4, "humidity": 62.1}).encode("utf-8")

        with self.assertLogs(LOGGER_NAME, level="WARNING") as logs:
            mesure = process_mqtt_message("sensors/esp8266-nouveau/dht11", payload)

        self.assertIsNotNone(mesure)
        self.assertEqual(mesure.device_id, "esp8266-nouveau")
        mock_traiter.assert_called_once()
        self.assertIn("Appareil inconnu 'esp8266-nouveau'", "\n".join(logs.output))

        device = Device.objects.get(device_id="esp8266-nouveau")
        self.assertEqual(device.derniere_reception, mesure.dt)

        # Un second message met à jour `derniere_reception` sans recréer l'appareil
        payload2 = json.dumps({"temperature": 6.1, "humidity": 61.0}).encode("utf-8")
        mesure2 = process_mqtt_message("sensors/esp8266-nouveau/dht11", payload2)
        self.assertEqual(Device.objects.filter(device_id="esp8266-nouveau").count(), 1)
        device.refresh_from_db()
        self.assertEqual(device.derniere_reception, mesure2.dt)

    @patch("DHT.management.commands.mqtt_listener.mqtt.Client")
    def test_build_mqtt_client_version2_reconnect_et_subscribe_on_connect(
        self, mock_client_cls
    ):
        import paho.mqtt.client as mqtt

        mock_client = MagicMock()
        mock_client_cls.return_value = mock_client

        client = build_mqtt_client("sensors/+/dht11")
        self.assertIs(client, mock_client)
        mock_client_cls.assert_called_once_with(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2
        )
        mock_client.reconnect_delay_set.assert_called_once_with(min_delay=1, max_delay=60)

        # Simuler une connexion réussie (et une reconnexion)
        client.on_connect(mock_client, None, {}, 0, None)
        mock_client.subscribe.assert_called_once_with("sensors/+/dht11", qos=0)

    @patch("DHT.management.commands.mqtt_listener.close_old_connections")
    @patch("DHT.management.commands.mqtt_listener.process_mqtt_message")
    @patch("DHT.management.commands.mqtt_listener.mqtt.Client")
    def test_on_message_capture_erreur_sans_arreter_listener(
        self, mock_client_cls, mock_process, mock_close_conn
    ):
        mock_client = MagicMock()
        mock_client_cls.return_value = mock_client
        mock_process.side_effect = RuntimeError("panne temporaire")

        client = build_mqtt_client("sensors/+/dht11")
        fake_msg = SimpleNamespace(topic="sensors/esp8266-001/dht11", payload=b"{}")

        with self.assertLogs(LOGGER_NAME, level="ERROR") as logs:
            client.on_message(mock_client, None, fake_msg)

        mock_close_conn.assert_called_once()
        self.assertIn("Erreur inattendue", "\n".join(logs.output))

    @patch("DHT.api.traiter_mesure")
    def test_endpoint_http_existant_inchange(self, mock_traiter):
        resp = self.client.post(
            "/api/post",
            data=json.dumps({"temp": 5.4, "hum": 62.1}),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 201)
        mock_traiter.assert_called_once()
        mesure = mock_traiter.call_args.args[0]
        self.assertAlmostEqual(mesure.temp, 5.4)
        self.assertAlmostEqual(mesure.hum, 62.1)
        self.assertEqual(mesure.device_id, "")
