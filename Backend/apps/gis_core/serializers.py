import json
from rest_framework import serializers
from rest_framework_gis.serializers import GeoFeatureModelSerializer
from .models import (
    ZonaRiesgo,
    CapaHidricaVial,
    InfraestructuraEsencial,
    ZonaEmergenciaActiva,
    NotificacionEmergencia,
)

class ZonaRiesgoGeoSerializer(GeoFeatureModelSerializer):
    """
    Serializa polígonos de riesgo a GeoJSON FeatureCollection para Leaflet.
    Incluye propiedades para la semaforización (ALTO=Rojo, MEDIO=Amarillo, BAJO=Verde).
    """
    class Meta:
        model = ZonaRiesgo
        geo_field = 'geometria'
        fields = [
            'id', 'nombre', 'tipo_evento', 'nivel_riesgo',
            'descripcion', 'activo', 'fecha_levantamiento', 'fuente_informacion',
            'alerta_activa', 'nivel_alerta', 'mensaje_alerta', 'instrucciones_alerta', 'fecha_alerta'
        ]

class CapaHidricaVialGeoSerializer(GeoFeatureModelSerializer):
    """
    Serializa ríos, esteros y carreteras a GeoJSON LineString.
    """
    class Meta:
        model = CapaHidricaVial
        geo_field = 'geometria'
        fields = ['id', 'nombre', 'tipo', 'caudal_referencia', 'observaciones']

class InfraestructuraEsencialGeoSerializer(GeoFeatureModelSerializer):
    """
    Serializa hospitales, bomberos y policía a GeoJSON Point.
    """
    class Meta:
        model = InfraestructuraEsencial
        geo_field = 'ubicacion'
        fields = [
            'id', 'nombre', 'tipo', 'direccion',
            'telefono_contacto', 'contacto_responsable', 'capacidad_atencion', 'activo'
        ]


class ZonaEmergenciaActivaSerializer(serializers.ModelSerializer):
    centro_lat = serializers.SerializerMethodField()
    centro_lon = serializers.SerializerMethodField()
    margen_externo_metros = serializers.SerializerMethodField()
    radio_aviso_externo_metros = serializers.SerializerMethodField()
    geometria_afectacion_geojson = serializers.SerializerMethodField()
    geometria_aviso_externo_geojson = serializers.SerializerMethodField()
    emitida_por_nombre = serializers.SerializerMethodField()

    class Meta:
        model = ZonaEmergenciaActiva
        fields = [
            'id', 'titulo', 'sector', 'tipo_evento', 'nivel_alerta',
            'mensaje_alerta', 'instrucciones_evacuacion',
            'tipo_geometria', 'centro_lat', 'centro_lon',
            'radio_afectacion_metros', 'ancho_metros', 'alto_metros',
            'radio_aviso_externo_km', 'margen_externo_metros', 'radio_aviso_externo_metros',
            'alcance_global',
            'geometria_afectacion_geojson', 'geometria_aviso_externo_geojson',
            'familias_zona_directa', 'personas_zona_directa',
            'ninos_zona_directa', 'adultos_mayores_zona_directa', 'discapacitados_zona_directa',
            'familias_rango_externo', 'personas_rango_externo',
            'incidentes_alerta_maxima', 'incidentes_alerta_naranja',
            'usuarios_notificados', 'activa',
            'emitida_por', 'emitida_por_nombre',
            'fecha_creacion', 'fecha_actualizacion', 'fecha_cierre',
        ]

    def get_centro_lat(self, obj):
        return obj.centro.y if obj.centro else None

    def get_centro_lon(self, obj):
        return obj.centro.x if obj.centro else None

    def get_margen_externo_metros(self, obj):
        return round(max(150.0, float(obj.radio_aviso_externo_km or 0.15) * 1000.0))

    def get_radio_aviso_externo_metros(self, obj):
        margen = self.get_margen_externo_metros(obj)
        if (obj.tipo_geometria or 'CIRCULO').upper() == 'CUADRADO':
            nucleo_ref = max(float(obj.ancho_metros or 800.0), float(obj.alto_metros or 800.0)) / 2.0
        else:
            nucleo_ref = float(obj.radio_afectacion_metros or 500.0)
        return round(nucleo_ref + margen)

    def get_geometria_afectacion_geojson(self, obj):
        return json.loads(obj.geometria_afectacion.geojson) if obj.geometria_afectacion else None

    def get_geometria_aviso_externo_geojson(self, obj):
        return json.loads(obj.geometria_aviso_externo.geojson) if obj.geometria_aviso_externo else None

    def get_emitida_por_nombre(self, obj):
        if obj.emitida_por:
            full = obj.emitida_por.get_full_name()
            return full.strip() if full and full.strip() else obj.emitida_por.username
        return 'COE Cantonal'


class NotificacionEmergenciaSerializer(serializers.ModelSerializer):
    zona_titulo = serializers.CharField(source='zona_emergencia.titulo', read_only=True)
    zona_sector = serializers.CharField(source='zona_emergencia.sector', read_only=True)
    zona_tipo_evento = serializers.CharField(source='zona_emergencia.tipo_evento', read_only=True)

    class Meta:
        model = NotificacionEmergencia
        fields = [
            'id', 'zona_emergencia', 'zona_titulo', 'zona_sector', 'zona_tipo_evento',
            'categoria_alcance', 'nivel_asignado', 'distancia_metros',
            'titulo', 'mensaje', 'instrucciones',
            'leida', 'estado_ciudadano', 'fecha_envio', 'fecha_lectura',
        ]

