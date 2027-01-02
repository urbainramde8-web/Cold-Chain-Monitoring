from django.contrib import admin
from .models import Device, Dht11, Incident, Operateur, PushSubscription, Seuils

admin.site.register([Dht11, Incident, Operateur])


@admin.register(Device)
class DeviceAdmin(admin.ModelAdmin):
    list_display = ("device_id", "nom", "derniere_reception", "created_at")
    search_fields = ("device_id", "nom")
    readonly_fields = ("derniere_reception", "created_at")


@admin.register(Seuils)
class SeuilsAdmin(admin.ModelAdmin):
    list_display = ("low_limit", "high_limit")

    def has_add_permission(self, request):
        return not Seuils.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PushSubscription)
class PushSubscriptionAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "endpoint", "created_at")
    search_fields = ("user__username", "endpoint")
    readonly_fields = ("created_at",)
    exclude = ("p256dh", "auth")
