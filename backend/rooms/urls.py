from django.urls import path
from .views import RoomCreateView, RoomDetailByCodeView, RoomDetailView, RoomModResolveView

urlpatterns = [
    path("", RoomCreateView.as_view(), name="room-create"),
    path("mod-resolve/", RoomModResolveView.as_view(), name="room-mod-resolve"),
    path("<int:pk>/", RoomDetailView.as_view(), name="room-detail"),
    path("code/<code>/", RoomDetailByCodeView.as_view(), name="room-by-code"),
]