from django.urls import path

from . import views

urlpatterns = [
    path("planning.webmanifest", views.planning_manifest, name="planning_manifest"),
    path("planning-sw.js", views.planning_worker, name="planning_worker"),
    path("team/notifications/config/", views.configuration, name="team_push_config"),
    path("team/notifications/device/", views.device, name="team_push_device"),
    path("backend/notifications/events/<int:event_id>/", views.send_event, name="team_push_event"),
]
