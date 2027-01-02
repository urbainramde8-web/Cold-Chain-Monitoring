"""GET /api/forecast/<device_id>/ : dernière prévision et mesures récentes."""

from datetime import timedelta

from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response

from .forecast import MAX_AGE_MIN
from .ml.features import DEFAULT_DEVICE_ID
from .models import Dht11, Forecast, Operateur, Seuils


class HasRole(BasePermission):
    """Les rôles ne sont liés à aucun appareil : tout opérateur les voit tous."""

    def has_permission(self, request, view):
        return request.user.is_superuser or Operateur.objects.filter(user=request.user).exists()


def known_devices():
    """Appareils ayant des mesures, le plus récent en premier."""
    ids = Dht11.objects.order_by("-dt").values_list("device_id", flat=True)[:5000]
    return list(dict.fromkeys(d or DEFAULT_DEVICE_ID for d in ids))


def _ms(moment):
    return int(moment.timestamp() * 1000)


@never_cache
@api_view(["GET"])
@permission_classes([IsAuthenticated, HasRole])
def forecast_json(request, device_id):
    now = timezone.now()
    low, high = Seuils.get_limits()
    ids = ["", device_id] if device_id == DEFAULT_DEVICE_ID else [device_id]
    rows = Dht11.objects.filter(
        device_id__in=ids, temp__isnull=False, dt__gte=now - timedelta(hours=24)
    ).order_by("dt").values_list("dt", "temp")
    data = {
        "available": False,
        "limits": [low, high],
        "measures": [{"x": _ms(dt), "y": temp} for dt, temp in rows],
    }
    fc = Forecast.objects.filter(
        device_id=device_id, measured_at__gte=now - timedelta(minutes=MAX_AGE_MIN)
    ).order_by("-created_at").first()
    if fc is None:
        return Response(data)

    start = None
    if fc.breach_expected:
        age = (now - fc.measured_at).total_seconds() / 60
        start = max(0, round(fc.breach_start_min - age))
    data.update(
        available=True,
        computed_at=_ms(fc.created_at),
        measured_at=_ms(fc.measured_at),
        temp_plus_2h=fc.temp_plus_2h,
        breach_expected=fc.breach_expected,
        breach_start_min=start,
        breach_duration_min=fc.breach_duration_min,
        breach_extreme=fc.breach_extreme,
        points=[
            {"x": _ms(fc.measured_at + timedelta(minutes=int(m))), "y": temp}
            for m, temp in sorted(fc.curve.items(), key=lambda item: int(item[0]))
        ],
    )
    return Response(data)
