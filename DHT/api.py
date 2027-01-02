import logging

from django.conf import settings
from django.db import transaction
from rest_framework import generics, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .forecast import run_forecast, send_preventive_alert
from .ml.features import DEFAULT_DEVICE_ID
from .models import Dht11, Seuils
from .serializers import DHT11serialize
from .services import filter_mesures_by_dates, traiter_mesure

logger = logging.getLogger(__name__)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def Dlist(request):
    start_str = request.GET.get("start")
    end_str = request.GET.get("end")
    try:
        qs, _, _ = filter_mesures_by_dates(Dht11.objects.order_by('dt'), start_str, end_str)
    except ValueError as exc:
        return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    data = DHT11serialize(qs, many=True).data
    return Response({'data': data})


class Dhtviews(generics.CreateAPIView):

    queryset = Dht11.objects.all()
    serializer_class = DHT11serialize

    @transaction.atomic
    def perform_create(self, serializer):
        mesure = serializer.save()
        traiter_mesure(mesure)
        if getattr(settings, "FORECAST_ON_MEASURE", True):
            device_id = (mesure.device_id or "").strip() or DEFAULT_DEVICE_ID
            try:
                with transaction.atomic():
                    tmin, tmax = Seuils.get_limits()
                    forecast = run_forecast(device_id, tmin, tmax)
                    if forecast and getattr(settings, "PREVENTIVE_ALERT_ENABLED", False):
                        send_preventive_alert(forecast, tmin, tmax)
            except Exception:
                logger.exception(
                    "Échec de la prévision ou de l'alerte préventive pour '%s'.",
                    device_id,
                )
