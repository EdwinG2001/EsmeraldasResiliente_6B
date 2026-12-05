from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

# Importación segura de Point compatible con entornos Windows y servidores en la nube
try:
    from django.contrib.gis.geos import Point
except Exception:
    Point = None

def _crear_punto_espacial(lon, lat):
    """
    Retorna una instancia válida de geometría Point tolerando
    entornos con limitaciones binarias de GEOS/GDAL.
    """
    try:
        if Point is not None:
            return Point(float(lon), float(lat), srid=4326)
    except Exception:
        pass
    try:
        from django.contrib.gis.geos import GEOSGeometry
        return GEOSGeometry(f'SRID=4326;POINT({float(lon)} {float(lat)})')
    except Exception:
        return f'SRID=4326;POINT({float(lon)} {float(lat)})'

from django.utils import timezone
from django.db.models import Q
from .models import (
    ZonaRiesgo,
    CapaHidricaVial,
    InfraestructuraEsencial,
    ZonaEmergenciaActiva,
    NotificacionEmergencia,
)
from .serializers import (
    ZonaRiesgoGeoSerializer,
    CapaHidricaVialGeoSerializer,
    InfraestructuraEsencialGeoSerializer,
    ZonaEmergenciaActivaSerializer,
    NotificacionEmergenciaSerializer,
)
from .services import (
    construir_poligono_afectacion,
    construir_poligono_aviso_externo,
    distancia_punto_a_poligono_metros,
    obtener_alertas_para_usuario,
    previsualizar_impacto_zona,
    recalcular_clasificacion_incidentes_activos,
    sincronizar_zona_y_notificaciones,
)

class ZonasRiesgoGeoJSONAPIView(generics.ListAPIView):
    """
    Retorna GeoJSON con los polígonos de zonas susceptibles a inundaciones o deslaves.
    Soporta filtro por query param: ?nivel_riesgo=ALTO
    Soporta filtro por query param: ?solo_alertadas=true (solo polígonos con alerta activa del COE)
    """
    serializer_class = ZonaRiesgoGeoSerializer
    permission_classes = [permissions.AllowAny]
    pagination_class = None

    def get_queryset(self):
        qs = ZonaRiesgo.objects.filter(activo=True)
        solo_alertadas = self.request.query_params.get('solo_alertadas')
        if solo_alertadas is not None and str(solo_alertadas).lower() == 'true':
            qs = qs.filter(alerta_activa=True)
        nivel = self.request.query_params.get('nivel_riesgo')
        if nivel:
            qs = qs.filter(nivel_riesgo=nivel.upper())
        return qs

class EmitirAlertaSectorialAPIView(APIView):
    """
    Permite al Gestor, Operador o Administrador del COE emitir o desactivar
    alertas sectoriales tempranas que dinamizan el pintado de polígonos de riesgo en el mapa GIS.
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        """Retorna las alertas sectoriales actualmente activas"""
        activas = ZonaRiesgo.objects.filter(activo=True, alerta_activa=True)
        serializer = ZonaRiesgoGeoSerializer(activas, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request):
        data = request.data
        sector_nombre = data.get('sector', '').strip()
        zona_id = data.get('zona_id')
        nivel = data.get('nivel', 'ROJA').upper()
        tipo = data.get('tipo', 'DESBORDE_INMINENTE')
        mensaje = data.get('mensaje', 'Alerta sectorial emitida.')
        instrucciones = data.get('instrucciones', 'Evacuación preventiva.')
        activar = data.get('activar', True)
        if isinstance(activar, str):
            activar = activar.lower() in ['true', '1', 'yes']

        user = request.user if request.user.is_authenticated else None

        # Buscar zona correspondiente
        zonas = []
        if zona_id:
            zonas = list(ZonaRiesgo.objects.filter(id=zona_id))
        elif sector_nombre:
            partes = [p.strip() for p in sector_nombre.split('/') if len(p.strip()) > 2]
            query = Q(nombre__icontains=sector_nombre)
            for p in partes:
                query |= Q(nombre__icontains=p) | Q(descripcion__icontains=p)
            zonas = list(ZonaRiesgo.objects.filter(query))

        if not zonas and activar:
            # Crear polígono representativo si no existe la zona
            try:
                from django.contrib.gis.geos import Polygon
                poly = Polygon([
                    (-79.6640, 0.9750),
                    (-79.6580, 0.9820),
                    (-79.6490, 0.9780),
                    (-79.6510, 0.9690),
                    (-79.6600, 0.9660),
                    (-79.6640, 0.9750)
                ], srid=4326)
                nueva_zona = ZonaRiesgo.objects.create(
                    nombre=sector_nombre or '50 Casas / Ribera del Río Teaone',
                    tipo_evento=tipo,
                    nivel_riesgo='ALTO',
                    descripcion=mensaje,
                    geometria=poly,
                    activo=True,
                    alerta_activa=True,
                    nivel_alerta=nivel,
                    mensaje_alerta=mensaje,
                    instrucciones_alerta=instrucciones,
                    fecha_alerta=timezone.now(),
                    emitida_por=user
                )
                zonas = [nueva_zona]
            except Exception:
                pass

        # Actualizar zonas encontradas
        for z in zonas:
            z.alerta_activa = activar
            if activar:
                z.nivel_alerta = nivel
                z.mensaje_alerta = mensaje
                z.instrucciones_alerta = instrucciones
                z.fecha_alerta = timezone.now()
                if user:
                    z.emitida_por = user
            z.save()

        return Response({
            'success': True,
            'activada': activar,
            'sector': sector_nombre,
            'zonas_actualizadas': len(zonas),
            'mensaje': f"Alerta sectorial {'emitida y activa en mapa GIS' if activar else 'desactivada'}."
        }, status=status.HTTP_200_OK)

class CapasHidricasVialesGeoJSONAPIView(generics.ListAPIView):
    """
    Retorna GeoJSON con ríos, esteros y carreteras para el visor del mapa.
    Soporta filtro por query param: ?tipo=RIO
    """
    serializer_class = CapaHidricaVialGeoSerializer
    permission_classes = [permissions.AllowAny]
    pagination_class = None

    def get_queryset(self):
        qs = CapaHidricaVial.objects.all()
        tipo = self.request.query_params.get('tipo')
        if tipo:
            qs = qs.filter(tipo=tipo.upper())
        return qs

class InfraestructurasGeoJSONAPIView(generics.ListCreateAPIView):
    """
    Retorna GeoJSON con hospitales, bomberos y centros de ayuda, o permite registrarlos.
    Soporta filtro: ?tipo=HOSPITAL
    """
    serializer_class = InfraestructuraEsencialGeoSerializer
    permission_classes = [permissions.AllowAny]
    pagination_class = None

    def get_queryset(self):
        qs = InfraestructuraEsencial.objects.filter(activo=True).order_by('id')
        tipo = self.request.query_params.get('tipo')
        if tipo:
            qs = qs.filter(tipo=tipo.upper())
        return qs

    def create(self, request, *args, **kwargs):
        data = request.data
        lat = data.get('lat')
        lon = data.get('lon') or data.get('lng')

        nombre = (data.get('nombre') or 'Nueva Infraestructura').strip()
        tipo = (data.get('tipo') or 'HOSPITAL').upper()
        direccion = data.get('direccion', 'Esmeraldas')
        telefono = data.get('telefono_contacto', '')
        contacto = data.get('contacto_responsable', '')
        capacidad = data.get('capacidad_atencion', 100)

        try:
            if lat is not None and lon is not None and str(lat).strip() != '' and str(lon).strip() != '':
                ubicacion = _crear_punto_espacial(lon, lat)
            else:
                ubicacion = _crear_punto_espacial(-79.6582, 0.9681)
        except (ValueError, TypeError):
            ubicacion = _crear_punto_espacial(-79.6582, 0.9681)

        try:
            cap_val = int(capacidad) if (capacidad is not None and str(capacidad).strip() != '') else 100
        except (ValueError, TypeError):
            cap_val = 100

        infra = InfraestructuraEsencial.objects.create(
            nombre=nombre,
            tipo=tipo,
            direccion=direccion,
            telefono_contacto=telefono,
            contacto_responsable=contacto,
            capacidad_atencion=cap_val,
            ubicacion=ubicacion,
            activo=True
        )
        serializer = self.get_serializer(infra)
        return Response({
            'mensaje': f'Infraestructura "{infra.nombre}" registrada exitosamente en Aiven.',
            'infraestructura': serializer.data,
            'id': infra.id
        }, status=status.HTTP_201_CREATED)

class InfraestructuraDetailUpdateDeleteAPIView(generics.RetrieveUpdateDestroyAPIView):
    """
    Permite consultar, editar y reubicar (drag-and-drop de coordenadas) o eliminar hospitales/bomberos.
    """
    queryset = InfraestructuraEsencial.objects.all()
    serializer_class = InfraestructuraEsencialGeoSerializer
    permission_classes = [permissions.AllowAny]

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop('partial', True)
        instance = self.get_object()
        data = request.data

        # Actualización de coordenadas por arrastre interactivo en el mapa Leaflet
        lat = data.get('lat')
        lon = data.get('lon') or data.get('lng')
        if lat is not None and lon is not None:
            instance.ubicacion = _crear_punto_espacial(lon, lat)

        if 'nombre' in data:
            instance.nombre = data['nombre']
        if 'tipo' in data:
            instance.tipo = data['tipo'].upper()
        if 'direccion' in data:
            instance.direccion = data['direccion']
        if 'telefono_contacto' in data:
            instance.telefono_contacto = data['telefono_contacto']
        if 'contacto_responsable' in data:
            instance.contacto_responsable = data['contacto_responsable']
        if 'capacidad_atencion' in data and data['capacidad_atencion']:
            instance.capacidad_atencion = int(data['capacidad_atencion'])
        if 'activo' in data:
            instance.activo = bool(data['activo'])

        instance.save()
        serializer = self.get_serializer(instance)
        return Response({
            'mensaje': f'Infraestructura "{instance.nombre}" actualizada exitosamente en base de datos.',
            'infraestructura': serializer.data
        }, status=status.HTTP_200_OK)

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        nombre = instance.nombre
        instance.delete()
        return Response({
            'mensaje': f'Infraestructura "{nombre}" eliminada correctamente.'
        }, status=status.HTTP_200_OK)


def _parse_bool(val, default=False):
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    return str(val).strip().lower() in ('true', '1', 'yes', 'si', 'sí')


def _parse_float(val, default):
    try:
        if val is None or str(val).strip() == '':
            return float(default)
        return float(val)
    except (ValueError, TypeError):
        return float(default)


def _extract_zone_geometry_params(data, existing=None):
    tipo_geom = (data.get('tipo_geometria') or (existing.tipo_geometria if existing else 'CIRCULO')).upper()
    if tipo_geom not in ('CIRCULO', 'CUADRADO'):
        tipo_geom = 'CIRCULO'

    default_lat = existing.centro.y if existing and existing.centro else 0.9681
    default_lon = existing.centro.x if existing and existing.centro else -79.6582
    lat = _parse_float(data.get('centro_lat', data.get('lat')), default_lat)
    lon = _parse_float(data.get('centro_lon', data.get('lon', data.get('lng'))), default_lon)

    radio_m = max(50.0, min(20000.0, _parse_float(
        data.get('radio_afectacion_metros'),
        existing.radio_afectacion_metros if existing else 300.0,
    )))
    ancho_m = max(50.0, min(30000.0, _parse_float(
        data.get('ancho_metros'),
        existing.ancho_metros if existing else 600.0,
    )))
    alto_m = max(50.0, min(30000.0, _parse_float(
        data.get('alto_metros'),
        existing.alto_metros if existing else 600.0,
    )))

    nucleo_ref_m = radio_m if tipo_geom == 'CIRCULO' else max(ancho_m, alto_m) / 2.0

    # Regla de negocio: el rango externo siempre es al menos +150 m mayor que el núcleo afectado
    if 'radio_aviso_externo_metros' in data and data.get('radio_aviso_externo_metros') not in (None, ''):
        total_ext_m = _parse_float(data.get('radio_aviso_externo_metros'), nucleo_ref_m + 150.0)
        total_ext_m = max(nucleo_ref_m + 150.0, min(25000.0 + nucleo_ref_m, total_ext_m))
        margen_extra_m = max(150.0, total_ext_m - nucleo_ref_m)
        radio_ext_km = round(margen_extra_m / 1000.0, 4)
    else:
        raw_km = _parse_float(
            data.get('radio_aviso_externo_km'),
            existing.radio_aviso_externo_km if existing else 0.15,
        )
        margen_extra_m = max(150.0, min(25000.0, raw_km * 1000.0))
        radio_ext_km = round(margen_extra_m / 1000.0, 4)
        total_ext_m = nucleo_ref_m + margen_extra_m

    return {
        'tipo_geometria': tipo_geom,
        'centro_lat': lat,
        'centro_lon': lon,
        'radio_afectacion_metros': radio_m,
        'ancho_metros': ancho_m,
        'alto_metros': alto_m,
        'radio_aviso_externo_km': radio_ext_km,
        'margen_externo_metros': round(margen_extra_m),
        'radio_aviso_externo_metros': round(total_ext_m),
    }


class PrevisualizarZonaEmergenciaAPIView(APIView):
    """
    Calcula en vivo (sin guardar) el impacto PostGIS de un círculo o cuadrado
    sobre familias censadas, usuarios y alarmas/incidentes activos dentro del núcleo
    y en el anillo perimetral externo (+150 m mínimo).
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        data = request.data or {}
        g = _extract_zone_geometry_params(data)
        tipo_evento = (data.get('tipo_evento') or 'INUNDACION').strip().upper()
        titulo = (data.get('titulo') or data.get('sector') or 'Zona de Emergencia').strip()
        nivel_alerta = (data.get('nivel_alerta') or 'ROJA').strip().upper()
        alcance_global = _parse_bool(data.get('alcance_global'), default=False)

        resultado = previsualizar_impacto_zona(
            tipo_geometria=g['tipo_geometria'],
            centro_lat=g['centro_lat'],
            centro_lon=g['centro_lon'],
            radio_afectacion_metros=g['radio_afectacion_metros'],
            ancho_metros=g['ancho_metros'],
            alto_metros=g['alto_metros'],
            radio_aviso_externo_km=g['radio_aviso_externo_km'],
            tipo_evento=tipo_evento,
            titulo=titulo,
            nivel_alerta=nivel_alerta,
            alcance_global=alcance_global,
        )
        resultado['margen_externo_metros'] = g['margen_externo_metros']
        resultado['radio_aviso_externo_metros'] = g['radio_aviso_externo_metros']
        return Response(resultado, status=status.HTTP_200_OK)


class ZonaEmergenciaListCreateAPIView(APIView):
    """
    Lista las zonas de emergencia (activas o históricas) y permite emitir una nueva zona
    (círculo o cuadrado) con disparo automático de notificaciones y escalamiento de alarmas.
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        qs = ZonaEmergenciaActiva.objects.select_related('emitida_por').all()
        solo_activas = request.query_params.get('solo_activas')
        if solo_activas is not None and str(solo_activas).lower() == 'true':
            qs = qs.filter(activa=True)
        serializer = ZonaEmergenciaActivaSerializer(qs, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request):
        data = request.data or {}
        g = _extract_zone_geometry_params(data)

        sector = (data.get('sector') or 'Sector Afectado Esmeraldas').strip()
        titulo = (data.get('titulo') or f"Emergencia en {sector}").strip()
        tipo_evento = (data.get('tipo_evento') or 'INUNDACION').strip().upper()
        nivel_alerta = (data.get('nivel_alerta') or 'ROJA').strip().upper()
        if nivel_alerta not in ('ROJA', 'NARANJA', 'AMARILLA'):
            nivel_alerta = 'ROJA'
        mensaje_alerta = (
            data.get('mensaje_alerta')
            or data.get('mensaje')
            or f'Emergencia activa por {tipo_evento.replace("_", " ").lower()} en {sector}.'
        ).strip()
        instrucciones = (
            data.get('instrucciones_evacuacion')
            or data.get('instrucciones')
            or 'Dirigirse a zona segura o albergue temporal más cercano.'
        ).strip()
        alcance_global = _parse_bool(data.get('alcance_global'), default=False)

        geom_afectacion = construir_poligono_afectacion(
            tipo_geometria=g['tipo_geometria'],
            centro_lat=g['centro_lat'],
            centro_lon=g['centro_lon'],
            radio_m=g['radio_afectacion_metros'],
            ancho_m=g['ancho_metros'],
            alto_m=g['alto_metros'],
        )
        geom_externo = construir_poligono_aviso_externo(
            geom_afectacion=geom_afectacion,
            tipo_geometria=g['tipo_geometria'],
            centro_lat=g['centro_lat'],
            centro_lon=g['centro_lon'],
            radio_afectacion_m=g['radio_afectacion_metros'],
            ancho_m=g['ancho_metros'],
            alto_m=g['alto_metros'],
            radio_externo_km=g['radio_aviso_externo_km'],
        )

        user = request.user if request.user.is_authenticated else None
        zona = ZonaEmergenciaActiva.objects.create(
            titulo=titulo,
            sector=sector,
            tipo_evento=tipo_evento,
            nivel_alerta=nivel_alerta,
            mensaje_alerta=mensaje_alerta,
            instrucciones_evacuacion=instrucciones,
            tipo_geometria=g['tipo_geometria'],
            centro=_crear_punto_espacial(g['centro_lon'], g['centro_lat']),
            radio_afectacion_metros=g['radio_afectacion_metros'],
            ancho_metros=g['ancho_metros'],
            alto_metros=g['alto_metros'],
            geometria_afectacion=geom_afectacion,
            radio_aviso_externo_km=g['radio_aviso_externo_km'],
            geometria_aviso_externo=geom_externo,
            alcance_global=alcance_global,
            activa=True,
            emitida_por=user,
        )
        sincronizar_zona_y_notificaciones(zona)
        zona.refresh_from_db()

        serializer = ZonaEmergenciaActivaSerializer(zona)
        return Response({
            'mensaje': f'Zona de emergencia "{zona.titulo}" activada y alarmas/notificaciones sincronizadas.',
            'zona': serializer.data,
        }, status=status.HTTP_201_CREATED)


class ZonaEmergenciaDetailAPIView(APIView):
    """
    Consulta, redimensiona/mueve/actualiza o desactiva/elimina una ZonaEmergenciaActiva,
    recalculando automáticamente métricas, notificaciones y escalamiento de incidentes.
    """
    permission_classes = [permissions.AllowAny]

    def _get_object(self, pk):
        try:
            return ZonaEmergenciaActiva.objects.get(pk=pk)
        except ZonaEmergenciaActiva.DoesNotExist:
            return None

    def get(self, request, pk):
        zona = self._get_object(pk)
        if not zona:
            return Response({'detail': 'Zona de emergencia no encontrada.'}, status=status.HTTP_404_NOT_FOUND)
        return Response(ZonaEmergenciaActivaSerializer(zona).data, status=status.HTTP_200_OK)

    def patch(self, request, pk):
        return self._update(request, pk)

    def put(self, request, pk):
        return self._update(request, pk)

    def _update(self, request, pk):
        zona = self._get_object(pk)
        if not zona:
            return Response({'detail': 'Zona de emergencia no encontrada.'}, status=status.HTTP_404_NOT_FOUND)

        data = request.data or {}
        g = _extract_zone_geometry_params(data, existing=zona)

        if 'titulo' in data and str(data['titulo']).strip():
            zona.titulo = str(data['titulo']).strip()
        if 'sector' in data and str(data['sector']).strip():
            zona.sector = str(data['sector']).strip()
        if 'tipo_evento' in data and str(data['tipo_evento']).strip():
            zona.tipo_evento = str(data['tipo_evento']).strip().upper()
        if 'nivel_alerta' in data and str(data['nivel_alerta']).strip():
            nv = str(data['nivel_alerta']).strip().upper()
            if nv in ('ROJA', 'NARANJA', 'AMARILLA'):
                zona.nivel_alerta = nv
        if 'mensaje_alerta' in data or 'mensaje' in data:
            msg = data.get('mensaje_alerta', data.get('mensaje'))
            if msg is not None:
                zona.mensaje_alerta = str(msg).strip()
        if 'instrucciones_evacuacion' in data or 'instrucciones' in data:
            inst = data.get('instrucciones_evacuacion', data.get('instrucciones'))
            if inst is not None:
                zona.instrucciones_evacuacion = str(inst).strip()
        if 'alcance_global' in data:
            zona.alcance_global = _parse_bool(data.get('alcance_global'), default=zona.alcance_global)
        if 'activa' in data:
            nueva_activa = _parse_bool(data.get('activa'), default=zona.activa)
            zona.activa = nueva_activa
            zona.fecha_cierre = None if nueva_activa else timezone.now()

        zona.tipo_geometria = g['tipo_geometria']
        zona.centro = _crear_punto_espacial(g['centro_lon'], g['centro_lat'])
        zona.radio_afectacion_metros = g['radio_afectacion_metros']
        zona.ancho_metros = g['ancho_metros']
        zona.alto_metros = g['alto_metros']
        zona.radio_aviso_externo_km = g['radio_aviso_externo_km']

        geom_afectacion = construir_poligono_afectacion(
            tipo_geometria=g['tipo_geometria'],
            centro_lat=g['centro_lat'],
            centro_lon=g['centro_lon'],
            radio_m=g['radio_afectacion_metros'],
            ancho_m=g['ancho_metros'],
            alto_m=g['alto_metros'],
        )
        geom_externo = construir_poligono_aviso_externo(
            geom_afectacion=geom_afectacion,
            tipo_geometria=g['tipo_geometria'],
            centro_lat=g['centro_lat'],
            centro_lon=g['centro_lon'],
            radio_afectacion_m=g['radio_afectacion_metros'],
            ancho_m=g['ancho_metros'],
            alto_m=g['alto_metros'],
            radio_externo_km=g['radio_aviso_externo_km'],
        )
        zona.geometria_afectacion = geom_afectacion
        zona.geometria_aviso_externo = geom_externo
        zona.save()

        sincronizar_zona_y_notificaciones(zona)
        zona.refresh_from_db()

        return Response({
            'mensaje': f'Zona "{zona.titulo}" actualizada y perimetral re-evaluado.',
            'zona': ZonaEmergenciaActivaSerializer(zona).data,
        }, status=status.HTTP_200_OK)

    def delete(self, request, pk):
        zona = self._get_object(pk)
        if not zona:
            return Response({'detail': 'Zona de emergencia no encontrada.'}, status=status.HTTP_404_NOT_FOUND)
        titulo = zona.titulo
        zona.delete()
        recalcular_clasificacion_incidentes_activos()
        return Response({
            'mensaje': f'Zona "{titulo}" eliminada y alarmas escaladas restauradas.',
        }, status=status.HTTP_200_OK)


class MisAlertasEmergenciaAPIView(APIView):
    """
    Retorna las alertas de emergencia aplicables al usuario (GPS actual y/o domicilio),
    priorizando: dentro de zona afectada (ALERTA_MAXIMA) > rango perimetral 3-5 km > aviso general.
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        lat = request.query_params.get('lat')
        lon = request.query_params.get('lon') or request.query_params.get('lng')
        user = request.user if request.user.is_authenticated else None
        payload = obtener_alertas_para_usuario(usuario=user, lat=lat, lon=lon)
        return Response(payload, status=status.HTTP_200_OK)


class ResponderNotificacionEmergenciaAPIView(APIView):
    """Marca una notificación de emergencia como leída o registra estado ciudadano (A_SALVO / NECESITA_AYUDA)."""
    permission_classes = [permissions.AllowAny]

    def post(self, request, pk):
        try:
            notif = NotificacionEmergencia.objects.get(pk=pk)
        except NotificacionEmergencia.DoesNotExist:
            return Response({'detail': 'Notificación no encontrada.'}, status=status.HTTP_404_NOT_FOUND)

        notif.leida = True
        if not notif.fecha_lectura:
            notif.fecha_lectura = timezone.now()
        estado_c = (request.data.get('estado_ciudadano') or '').strip().upper()
        if estado_c in ('PENDIENTE', 'A_SALVO', 'NECESITA_AYUDA'):
            notif.estado_ciudadano = estado_c
        notif.save(update_fields=['leida', 'fecha_lectura', 'estado_ciudadano'])

        return Response(NotificacionEmergenciaSerializer(notif).data, status=status.HTTP_200_OK)


class PuntosAfectadosMapaAPIView(APIView):
    """
    Carga unificada de puntos territoriales para el mapa de Sala de Crisis y Emisor de Alertas:
    - Zonas de emergencia activas
    - Viviendas censadas (FamiliaCenso) clasificadas en tiempo real frente a las zonas activas
    - Conteo consolidado de afectación
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        from apps.humanitarian_aid.models import FamiliaCenso

        zonas_activas = list(ZonaEmergenciaActiva.objects.filter(activa=True).order_by('-fecha_creacion'))
        familias = FamiliaCenso.objects.filter(ubicacion_vivienda__isnull=False)

        familias_payload = []
        resumen = {
            'total_censadas': 0,
            'en_alerta_maxima': 0,
            'en_alerta_naranja': 0,
            'fuera_de_riesgo': 0,
        }

        for fam in familias:
            pt = fam.ubicacion_vivienda
            estado_riesgo = 'NORMAL'
            zona_nombre = None
            dist_min = None

            for z in zonas_activas:
                if z.geometria_afectacion.covers(pt):
                    estado_riesgo = 'ALERTA_MAXIMA'
                    zona_nombre = z.titulo
                    dist_min = 0.0
                    break
                if z.geometria_aviso_externo.covers(pt):
                    d = distancia_punto_a_poligono_metros(pt, z.geometria_afectacion)
                    if estado_riesgo != 'ALERTA_MAXIMA':
                        estado_riesgo = 'ALERTA_NARANJA'
                        zona_nombre = z.titulo
                        dist_min = d if dist_min is None else min(dist_min, d)

            resumen['total_censadas'] += 1
            if estado_riesgo == 'ALERTA_MAXIMA':
                resumen['en_alerta_maxima'] += 1
            elif estado_riesgo == 'ALERTA_NARANJA':
                resumen['en_alerta_naranja'] += 1
            else:
                resumen['fuera_de_riesgo'] += 1

            familias_payload.append({
                'id': str(fam.id),
                'codigo_censo': fam.codigo_censo,
                'jefe_familia_nombre': fam.jefe_familia_nombre,
                'barrio_sector': fam.barrio_sector,
                'direccion_referencia': fam.direccion_referencia,
                'numero_integrantes': fam.numero_integrantes,
                'ninos_menores_5': fam.ninos_menores_5,
                'adultos_mayores': fam.adultos_mayores,
                'personas_discapacidad': fam.personas_discapacidad,
                'requiere_evacuacion_inmediata': fam.requiere_evacuacion_inmediata,
                'latitud': pt.y,
                'longitud': pt.x,
                'estado_riesgo': estado_riesgo,
                'zona_emergencia': zona_nombre,
                'distancia_metros': dist_min,
            })

        return Response({
            'resumen_censo': resumen,
            'zonas_activas': ZonaEmergenciaActivaSerializer(zonas_activas, many=True).data,
            'familias_censadas': familias_payload,
        }, status=status.HTTP_200_OK)

