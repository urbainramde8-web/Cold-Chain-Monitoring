import time
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import close_old_connections
from django.utils import timezone

from DHT.forecast import MAX_AGE_MIN, run_forecast, send_preventive_alert
from DHT.ml.features import DEFAULT_DEVICE_ID
from DHT.models import Dht11, Seuils


class Command(BaseCommand):
    help = "Calcule les prévisions des appareils actifs toutes les 5 minutes."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, **options):
        while True:
            close_old_connections()
            try:
                self.run_once()
            except Exception as exc:
                if options["once"]:
                    raise
                self.stderr.write(f"Cycle de prévision en échec : {exc}")
            if options["once"]:
                return
            time.sleep(300)

    def run_once(self):
        tmin, tmax = Seuils.get_limits()
        since = timezone.now() - timedelta(minutes=MAX_AGE_MIN)
        devices = (
            Dht11.objects.filter(dt__gte=since)
            .values_list("device_id", flat=True).distinct()
        )
        for device_id in {d or DEFAULT_DEVICE_ID for d in devices}:
            forecast = run_forecast(device_id, tmin, tmax)
            if forecast:
                send_preventive_alert(forecast, tmin, tmax)
