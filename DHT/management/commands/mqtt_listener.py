"""Commande Django d'écoute MQTT (paho-mqtt 2.x) pour les nœuds ESP8266 + DHT11.

Lancement dans un processus séparé du serveur web :
    python manage.py mqtt_listener

Note d'architecture :
- Ce dépôt utilise l'application Django ``DHT`` et le service ``DHT.services.traiter_mesure``
  (l'endpoint HTTP existant ``DHT.api.Dhtviews`` reste inchangé et partage la même logique métier).
- Les appareils inconnus sont créés automatiquement en base avec un avertissement dans les logs
  afin de permettre l'enregistrement immédiat des nouveaux nœuds et le suivi de ``derniere_reception``.
"""

from datetime import datetime, timezone as dt_timezone
import json
import logging
import math
import signal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections, transaction
import paho.mqtt.client as mqtt

from DHT.models import Device, Dht11
from DHT.services import traiter_mesure

logger = logging.getLogger(__name__)

# Plages plausibles du capteur DHT11
TEMP_MIN = -40.0
TEMP_MAX = 80.0
HUM_MIN = 0.0
HUM_MAX = 100.0

DEVICE_ID_MAX_LENGTH = Device._meta.get_field("device_id").max_length


def _is_valid_number(value):
    """Vérifie qu'une valeur est un nombre réel fini (int/float, hors bool)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(value)


def extract_device_id(topic):
    """Extrait ``device_id`` du 2e segment d'un topic MQTT (``sensors/<device_id>/dht11``).

    Retourne ``None`` si le topic est mal formé ou ne contient pas de ``device_id`` valide.
    """
    if not isinstance(topic, str) or not topic.strip():
        return None
    parts = topic.strip().split("/")
    if len(parts) < 3:
        return None
    device_id = parts[1].strip()
    if (
        not device_id
        or "+" in device_id
        or "#" in device_id
        or len(device_id) > DEVICE_ID_MAX_LENGTH
    ):
        return None
    return device_id


def parse_and_validate_payload(raw_payload):
    """Décode et valide le payload JSON d'une mesure DHT11.

    Attendu : ``{"temperature": <num>, "humidity": <num>}``
    avec ``-40 <= temperature <= 80`` et ``0 <= humidity <= 100``.

    Retourne un tuple ``(temperature, humidity)`` en ``float``, ou ``None`` si invalide.
    """
    try:
        text = raw_payload.decode("utf-8") if isinstance(raw_payload, (bytes, bytearray)) else str(raw_payload)
        data = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        logger.warning("Payload MQTT ignoré (JSON invalide) : %s", exc)
        return None

    if not isinstance(data, dict):
        logger.warning("Payload MQTT ignoré (objet JSON attendu, reçu %s).", type(data).__name__)
        return None

    if "temperature" not in data or "humidity" not in data:
        logger.warning(
            "Payload MQTT ignoré (champs 'temperature' et 'humidity' requis, reçus : %s).",
            sorted(data.keys()),
        )
        return None

    raw_temp = data["temperature"]
    raw_hum = data["humidity"]

    if not _is_valid_number(raw_temp) or not _is_valid_number(raw_hum):
        logger.warning(
            "Payload MQTT ignoré (valeurs non numériques : temperature=%r, humidity=%r).",
            raw_temp,
            raw_hum,
        )
        return None

    temperature = float(raw_temp)
    humidity = float(raw_hum)

    if not (TEMP_MIN <= temperature <= TEMP_MAX):
        logger.warning(
            "Payload MQTT ignoré (température hors plage [%s, %s] °C : %s).",
            TEMP_MIN,
            TEMP_MAX,
            temperature,
        )
        return None

    if not (HUM_MIN <= humidity <= HUM_MAX):
        logger.warning(
            "Payload MQTT ignoré (humidité hors plage [%s, %s] %% : %s).",
            HUM_MIN,
            HUM_MAX,
            humidity,
        )
        return None

    return temperature, humidity


def process_mqtt_message(topic, raw_payload):
    """Traite un message MQTT reçu : validation, enregistrement et appel à ``traiter_mesure``.

    Utilise systématiquement l'heure de réception du serveur en UTC (le payload ESP8266
    ne contient ni ``device_id`` ni ``timestamp``).
    Retourne l'instance ``Dht11`` créée, ou ``None`` si le message a été ignoré.
    """
    # Garantit une connexion DB saine dans un worker longue durée.
    close_old_connections()

    device_id = extract_device_id(topic)
    if device_id is None:
        logger.warning("Message MQTT ignoré (topic invalide pour extraction device_id : %r).", topic)
        return None

    parsed = parse_and_validate_payload(raw_payload)
    if parsed is None:
        logger.warning("Message MQTT ignoré pour device_id='%s' (topic='%s').", device_id, topic)
        return None

    temperature, humidity = parsed
    received_at = datetime.now(dt_timezone.utc)

    with transaction.atomic():
        # Stratégie documentée : un device_id inconnu déclenche un avertissement et est
        # créé automatiquement pour enregistrer la mesure et suivre `derniere_reception`.
        device, created = Device.objects.get_or_create(
            device_id=device_id,
            defaults={"derniere_reception": received_at},
        )
        if created:
            logger.warning(
                "Appareil inconnu '%s' détecté (topic='%s') : création automatique en base.",
                device_id,
                topic,
            )
        else:
            device.derniere_reception = received_at
            device.save(update_fields=["derniere_reception"])

        mesure = Dht11.objects.create(
            device_id=device_id,
            temp=temperature,
            hum=humidity,
        )
        # `Dht11.dt` utilise auto_now_add=True : on applique l'heure exacte de réception UTC.
        Dht11.objects.filter(pk=mesure.pk).update(dt=received_at)
        mesure.dt = received_at

        # Même point d'entrée métier que l'endpoint HTTP (`DHT.api.Dhtviews.perform_create`).
        traiter_mesure(mesure)

    logger.info(
        "Mesure MQTT traitée : device_id='%s', temp=%.2f °C, hum=%.2f %%, dt=%s.",
        device_id,
        temperature,
        humidity,
        received_at.isoformat(),
    )
    return mesure


def build_mqtt_client(topic):
    """Instancie et configure le client paho-mqtt 2.x (CallbackAPIVersion.VERSION2)."""
    client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
    client.reconnect_delay_set(min_delay=1, max_delay=60)

    mqtt_user = getattr(settings, "MQTT_USER", "") or ""
    mqtt_password = getattr(settings, "MQTT_PASSWORD", "") or ""
    if mqtt_user:
        client.username_pw_set(mqtt_user, mqtt_password or None)

    if getattr(settings, "MQTT_USE_TLS", False):
        client.tls_set()

    def on_connect(mqtt_client, userdata, flags, reason_code, properties):
        is_failure = getattr(reason_code, "is_failure", reason_code != 0)
        if is_failure:
            logger.error("Échec de connexion au broker MQTT (reason_code=%s).", reason_code)
            return
        logger.info("Connecté au broker MQTT (reason_code=%s). Souscription à '%s'.", reason_code, topic)
        # Souscription dans on_connect pour rétablir automatiquement l'abonnement après reconnexion.
        mqtt_client.subscribe(topic, qos=0)

    def on_disconnect(mqtt_client, userdata, disconnect_flags, reason_code, properties):
        is_failure = getattr(reason_code, "is_failure", reason_code != 0)
        if is_failure:
            logger.warning("Déconnexion inattendue du broker MQTT (reason_code=%s).", reason_code)
        else:
            logger.info("Déconnecté proprement du broker MQTT.")

    def on_message(mqtt_client, userdata, msg):
        close_old_connections()
        try:
            process_mqtt_message(msg.topic, msg.payload)
        except Exception:
            logger.exception(
                "Erreur inattendue lors du traitement du message MQTT sur '%s'.",
                getattr(msg, "topic", "<inconnu>"),
            )

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    return client


class Command(BaseCommand):
    help = "Écoute les mesures MQTT (ESP8266 + DHT11) et les traite via traiter_mesure."

    def handle(self, *args, **options):
        host = (getattr(settings, "MQTT_HOST", "") or "").strip()
        if not host:
            raise CommandError(
                "MQTT_HOST n'est pas configuré. Définissez-le dans votre fichier .env ou vos variables d'environnement."
            )

        port = int(getattr(settings, "MQTT_PORT", 1883))
        topic = (getattr(settings, "MQTT_TOPIC", "sensors/+/dht11") or "sensors/+/dht11").strip()
        use_tls = bool(getattr(settings, "MQTT_USE_TLS", False))

        client = build_mqtt_client(topic)

        def _handle_stop(signum, frame):
            logger.info("Signal %s reçu : arrêt du listener MQTT.", signum)
            client.disconnect()

        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                signal.signal(sig, _handle_stop)
            except (ValueError, OSError):
                # Peut échouer si exécuté hors du thread principal.
                pass

        logger.info(
            "Démarrage du listener MQTT sur %s:%s (topic='%s', TLS=%s).",
            host,
            port,
            topic,
            use_tls,
        )

        try:
            # connect_async laisse loop_forever(retry_first_connection=True) gérer les retries
            # si Mosquitto démarre légèrement après ce conteneur.
            client.connect_async(host, port, keepalive=60)
            client.loop_forever(retry_first_connection=True)
        except KeyboardInterrupt:
            logger.info("Interruption clavier : arrêt du listener MQTT.")
            client.disconnect()
        except Exception as exc:
            logger.exception("Erreur fatale du listener MQTT : %s", exc)
            raise CommandError(f"Erreur du listener MQTT : {exc}") from exc
