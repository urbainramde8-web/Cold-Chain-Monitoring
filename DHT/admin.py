from django.contrib import admin
from .models import Dht11, Incident, Operateur
admin.site.register([Dht11, Incident, Operateur])
from django.contrib import admin
from .models import Seuils


@admin.register(Seuils)
class SeuilsAdmin(admin.ModelAdmin):
    list_display = ("low_limit", "high_limit")

    def has_add_permission(self, request):
        return not Seuils.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


from django.contrib import admin

# Register your models here.
