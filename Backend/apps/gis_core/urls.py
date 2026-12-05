from django.urls import path
from .views import (
    ZonasRiesgoGeoJSONAPIView,
    EmitirAlertaSectorialAPIView,
    CapasHidricasVialesGeoJSONAPIView,
    InfraestructurasGeoJSONAPIView,
    InfraestructuraDetailUpdateDeleteAPIView,
    PrevisualizarZonaEmergenciaAPIView,
    ZonaEmergenciaListCreateAPIView,
    ZonaEmergenciaDetailAPIView,
    MisAlertasEmergenciaAPIView,
    ResponderNotificacionEmergenciaAPIView,
    PuntosAfectadosMapaAPIView,
)

urlpatterns = [
    # GeoJSON de Polígonos de Riesgo (Semaforización)
    path('zonas-riesgo/', ZonasRiesgoGeoJSONAPIView.as_view(), name='gis-zonas-riesgo'),
    path('zonas-riesgo/alerta-sectorial/', EmitirAlertaSectorialAPIView.as_view(), name='gis-alerta-sectorial'),

    # Módulo Real de Zonas de Emergencia Editables (Círculo/Cuadrado + Rango 3-5 km + Notificaciones)
    path('emergencias/previsualizar/', PrevisualizarZonaEmergenciaAPIView.as_view(), name='gis-emergencias-previsualizar'),
    path('emergencias/mis-alertas/', MisAlertasEmergenciaAPIView.as_view(), name='gis-emergencias-mis-alertas'),
    path('emergencias/notificaciones/<uuid:pk>/responder/', ResponderNotificacionEmergenciaAPIView.as_view(), name='gis-emergencias-notif-responder'),
    path('emergencias/', ZonaEmergenciaListCreateAPIView.as_view(), name='gis-emergencias-list-create'),
    path('emergencias/<uuid:pk>/', ZonaEmergenciaDetailAPIView.as_view(), name='gis-emergencias-detail'),
    path('puntos-afectados/', PuntosAfectadosMapaAPIView.as_view(), name='gis-puntos-afectados'),

    # GeoJSON de Ríos, Esteros y Vías
    path('red-hidrica-vial/', CapasHidricasVialesGeoJSONAPIView.as_view(), name='gis-red-hidrica-vial'),
    # GeoJSON de Hospitales, Bomberos y Policía
    path('infraestructuras/', InfraestructurasGeoJSONAPIView.as_view(), name='gis-infraestructuras'),
    path('infraestructuras/<int:pk>/', InfraestructuraDetailUpdateDeleteAPIView.as_view(), name='gis-infraestructura-detail'),
]

