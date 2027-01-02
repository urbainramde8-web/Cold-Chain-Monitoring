from django.urls import path
from . import views
from . import api
from . import forecast_api
from django.contrib.auth import views as auth_views

urlpatterns = [
    path("api", api.Dlist, name="api_list"),
    path("api/forecast/<str:device_id>/", forecast_api.forecast_json, name="forecast_json"),
    path("api/post", api.Dhtviews.as_view(), name="api_post"),
    path("", views.dashboard, name="dashboard"),
    path("latest/", views.latest_json, name="latest_json"),
    path("graph_temp/", views.graph_temp, name="graph_temp"),
    path("graph_hum/", views.graph_hum, name="graph_hum"),
    path("export_csv/", views.export_csv, name="export_csv"),
    path("login/", auth_views.LoginView.as_view(
        template_name="login.html"), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("incidents/", views.incidents, name="incidents"),
    path("incidents/<int:pk>/archivage/", views.archivage, name="archivage"),
    path("incidents/<int:pk>/pdf/", views.incident_pdf, name="incident_pdf"),
    path("incidents/<int:pk>/ack/", views.acquitter, name="ack"),
    path("incidents/ack/<str:token>/", views.ack_by_token, name="ack_by_token"),
    path("telegram/webhook/", views.telegram_webhook, name="telegram_webhook"),
    path("sw.js", views.service_worker, name="service_worker"),
    path("push/subscribe/", views.push_subscribe, name="push_subscribe"),
    path("push/unsubscribe/", views.push_unsubscribe, name="push_unsubscribe"),

    ]
