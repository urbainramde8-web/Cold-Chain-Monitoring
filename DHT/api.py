from .models import Dht11
from .serializers import DHT11serialize
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework import status, generics
from rest_framework.response import Response
from django.db import transaction
from .services import traiter_mesure, filter_mesures_by_dates

from django.core.mail import send_mail
from django.conf import settings
import rest_framework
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
