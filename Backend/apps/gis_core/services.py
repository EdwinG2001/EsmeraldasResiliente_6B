import json
import math
from typing import Any, Dict, List, Optional, Tuple

from django.contrib.gis.geos import GEOSGeometry, Point, Polygon
from django.db import connection, transaction
from django.utils import timezone

from apps.authentication.models import Usuario
from apps.humanitarian_aid.models import FamiliaCenso
from apps.reports.models import ReporteIncidente

from .models import NotificacionEmergencia, ZonaEmergenciaActiva

METERS_PER_DEG_LAT = 111320.0
MIN_MARGEN_EXTERNO_METROS = 150.0

SEVERITY_RANK = {
    'NORMAL': 0,
    'ALERTA_AMARILLA': 1,
    'ALERTA_NARANJA': 2,
    'ALERTA_MAXIMA': 3,
}

GRAVITY_RANK = {
    'BAJO': 1,
    'MEDIO': 2,
    'ALTO': 3,
    'CRITICO': 4,
}

HAZARD_FAMILIES = {
    'HIDROLOGICO': {
        'tokens': {
            'INUNDACION', 'INUNDACION_URBANA', 'DESBORDE', 'DESBORDE_INMINENTE',
            'DESBORDE_RIO', 'CRECIDA', 'CRECIDA_FLUVIAL', 'LLUVIA_TORRENCIAL',
            'LLUVIA', 'FENOMENO_NINO', 'SIMULACION_TEAONE', 'ANEGAMIENTO',
        },
        'keywords': (
            'inund', 'desbord', 'crecid', 'rio', 'río', 'teaone',
            'agua', 'lluvia', 'estero', 'anegad', 'marea', 'alcantarill',
        ),
    },
    'GEOLOGICO': {
        'tokens': {
            'DESLIZAMIENTO', 'DESLIZAMIENTO_MASIVO', 'DESLAVE', 'DERRUMBE', 'TALUD',
        },
        'keywords': (
            'desliz', 'deslav', 'derrumb', 'talud', 'ladera', 'lodo', 'cerro',
        ),
    },
    'ESTRUCTURAL': {
        'tokens': {
            'COLAPSO_ESTRUCTURAL', 'COLAPSO', 'VIVIENDA_COLAPSADA',
        },
        'keywords': (
            'colaps', 'estructura', 'vivienda', 'muro', 'techo',
        ),
    },
}


def _clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, float(value)))


def _lon_meters_per_deg(lat: float) -> float:
    return METERS_PER_DEG_LAT * max(0.1, math.cos(math.radians(lat)))


def _haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def _normalize_to_polygon(geom: GEOSGeometry) -> Polygon:
    if geom.geom_type == 'Polygon':
        poly = geom
    elif geom.geom_type == 'MultiPolygon' and len(geom) > 0:
        poly = max(geom, key=lambda p: p.area)
    else:
        poly = geom.convex_hull
    if poly.srid != 4326:
        poly.srid = 4326
    return poly


def construir_poligono_afectacion(
    tipo_geometria: str,
    centro_lat: float,
    centro_lon: float,
    radio_m: float = 500.0,
    ancho_m: float = 800.0,
    alto_m: float = 800.0,
) -> Polygon:
    """Construye un polígono SRID 4326 a partir de un círculo o un cuadrado/rectángulo."""
    tipo = (tipo_geometria or 'CIRCULO').upper()
    lat = float(centro_lat)
    lon = float(centro_lon)
    lon_scale = _lon_meters_per_deg(lat)

    if tipo == 'CUADRADO':
        w = _clamp(ancho_m or 800.0, 50.0, 30000.0)
        h = _clamp(alto_m or 800.0, 50.0, 30000.0)
        half_dlat = (h / 2.0) / METERS_PER_DEG_LAT
        half_dlon = (w / 2.0) / lon_scale
        ring = [
            (lon - half_dlon, lat - half_dlat),
            (lon + half_dlon, lat - half_dlat),
            (lon + half_dlon, lat + half_dlat),
            (lon - half_dlon, lat + half_dlat),
            (lon - half_dlon, lat - half_dlat),
        ]
        return Polygon(ring, srid=4326)

    # CIRCULO (64 vértices)
    r = _clamp(radio_m or 500.0, 50.0, 20000.0)
    dlat = r / METERS_PER_DEG_LAT
    dlon = r / lon_scale
    steps = 64
    ring = []
    for i in range(steps):
        angle = (2.0 * math.pi * i) / steps
        ring.append((lon + dlon * math.cos(angle), lat + dlat * math.sin(angle)))
    ring.append(ring[0])
    return Polygon(ring, srid=4326)


def construir_poligono_aviso_externo(
    geom_afectacion: Polygon,
    tipo_geometria: str,
    centro_lat: float,
    centro_lon: float,
    radio_afectacion_m: float,
    ancho_m: float,
    alto_m: float,
    radio_externo_km: float,
) -> Polygon:
    """Construye el polígono exterior garantizando mínimo +150 m sobre el núcleo afectado."""
    ext_km = _clamp(radio_externo_km if radio_externo_km is not None else 0.15, 0.15, 25.0)
    ext_m = max(MIN_MARGEN_EXTERNO_METROS, ext_km * 1000.0)

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT ST_AsText(ST_Buffer(ST_GeogFromText(%s), %s)::geometry);",
                [geom_afectacion.wkt, ext_m],
            )
            row = cursor.fetchone()
            if row and row[0]:
                buffered = GEOSGeometry(row[0], srid=4326)
                return _normalize_to_polygon(buffered)
    except Exception:
        pass

    # Fallback geométrico determinista
    if (tipo_geometria or 'CIRCULO').upper() == 'CUADRADO':
        return construir_poligono_afectacion(
            'CUADRADO',
            centro_lat,
            centro_lon,
            ancho_m=(ancho_m or 800.0) + (2.0 * ext_m),
            alto_m=(alto_m or 800.0) + (2.0 * ext_m),
        )
    return construir_poligono_afectacion(
        'CIRCULO',
        centro_lat,
        centro_lon,
        radio_m=(radio_afectacion_m or 500.0) + ext_m,
    )


def _identificar_familia_evento(tipo_evento: str, descripcion: str = '') -> Optional[str]:
    tipo_norm = (tipo_evento or '').strip().upper().replace(' ', '_')
    desc_norm = (descripcion or '').strip().lower()

    for fam, cfg in HAZARD_FAMILIES.items():
        if tipo_norm in cfg['tokens'] or any(tok in tipo_norm for tok in cfg['tokens']):
            return fam
    for fam, cfg in HAZARD_FAMILIES.items():
        if any(kw in desc_norm for kw in cfg['keywords']):
            return fam
    return None


def es_evento_correlacionado(
    tipo_zona: str,
    tipo_incidente: str,
    descripcion_incidente: str = '',
) -> bool:
    """Determina si un incidente pertenece a la misma amenaza/inundación que la zona activa."""
    z_norm = (tipo_zona or '').strip().upper().replace(' ', '_')
    i_norm = (tipo_incidente or '').strip().upper().replace(' ', '_')
    if z_norm and i_norm and (z_norm == i_norm or z_norm in i_norm or i_norm in z_norm):
        return True

    fam_zona = _identificar_familia_evento(z_norm)
    fam_inc = _identificar_familia_evento(i_norm, descripcion_incidente)
    if fam_zona and fam_inc and fam_zona == fam_inc:
        return True

    if fam_zona and descripcion_incidente:
        desc_low = descripcion_incidente.lower()
        if any(kw in desc_low for kw in HAZARD_FAMILIES[fam_zona]['keywords']):
            return True

    return False


def distancia_punto_a_poligono_metros(punto: Point, poligono: Polygon) -> float:
    """Retorna 0.0 si el punto está dentro del polígono; si no, la distancia en metros vía GEOS."""
    if poligono.covers(punto):
        return 0.0
    try:
        # En latitudes ecuatoriales (~1°N Esmeraldas), distancia GEOS en grados * escala métrica local
        lat_scale = METERS_PER_DEG_LAT
        dist_deg = punto.distance(poligono)
        return round(float(dist_deg) * lat_scale, 1)
    except Exception:
        centroid = poligono.centroid
        return round(_haversine_meters(punto.y, punto.x, centroid.y, centroid.x), 1)


def clasificar_alarma_contra_geometria(
    incidente: ReporteIncidente,
    geom_afectacion: Polygon,
    geom_externo: Polygon,
    tipo_evento_zona: str,
    titulo_zona: str,
) -> Dict[str, Any]:
    """
    Reglas de negocio:
    - Dentro del núcleo afectado -> ALERTA_MAXIMA (CRITICO)
    - En rango perimetral externo (+3/+5 km) y correlacionado con la inundación -> ALERTA_MAXIMA (CRITICO)
    - En rango perimetral externo (+3/+5 km) y NO correlacionado -> ALERTA_NARANJA (mínimo ALTO)
    - Fuera de ambos -> NORMAL
    """
    punto = incidente.ubicacion
    if not punto:
        return {
            'clasificacion': 'NORMAL',
            'alcance': 'FUERA',
            'distancia_metros': None,
            'correlacionado': False,
            'motivo': None,
        }

    if geom_afectacion.covers(punto):
        return {
            'clasificacion': 'ALERTA_MAXIMA',
            'alcance': 'ZONA_DIRECTA',
            'distancia_metros': 0.0,
            'correlacionado': True,
            'motivo': f'Dentro del núcleo afectado "{titulo_zona}" → Clasificado automáticamente como ALERTA MÁXIMA.',
        }

    if geom_externo.covers(punto):
        dist_m = distancia_punto_a_poligono_metros(punto, geom_afectacion)
        dist_km = dist_m / 1000.0
        correlacionado = es_evento_correlacionado(
            tipo_evento_zona,
            incidente.tipo_evento,
            incidente.descripcion or '',
        )
        if correlacionado:
            return {
                'clasificacion': 'ALERTA_MAXIMA',
                'alcance': 'PERIMETRO_EXTERNO',
                'distancia_metros': dist_m,
                'correlacionado': True,
                'motivo': (
                    f'En rango perimetral (+{dist_km:.2f} km de "{titulo_zona}") y asociado a {tipo_evento_zona} '
                    f'→ Escalado automáticamente a ALERTA MÁXIMA.'
                ),
            }
        return {
            'clasificacion': 'ALERTA_NARANJA',
            'alcance': 'PERIMETRO_EXTERNO',
            'distancia_metros': dist_m,
            'correlacionado': False,
            'motivo': (
                f'En rango perimetral (+{dist_km:.2f} km de "{titulo_zona}"), evento distinto a {tipo_evento_zona} '
                f'→ Clasificado como ALERTA NARANJA.'
            ),
        }

    return {
        'clasificacion': 'NORMAL',
        'alcance': 'FUERA',
        'distancia_metros': None,
        'correlacionado': False,
        'motivo': None,
    }


def _resolver_punto_usuario(usuario: Usuario) -> Optional[Point]:
    if usuario.ubicacion_domicilio:
        return usuario.ubicacion_domicilio
    if usuario.cedula:
        fam = FamiliaCenso.objects.filter(
            jefe_familia_cedula=usuario.cedula,
            ubicacion_vivienda__isnull=False,
        ).first()
        if fam:
            return fam.ubicacion_vivienda
    if usuario.telefono:
        fam = FamiliaCenso.objects.filter(
            telefono_contacto=usuario.telefono,
            ubicacion_vivienda__isnull=False,
        ).first()
        if fam:
            return fam.ubicacion_vivienda
    return None


def _evaluar_destinatarios_geometria(
    geom_afectacion: Polygon,
    geom_externo: Polygon,
    tipo_evento: str,
    titulo: str,
    nivel_alerta: str,
    alcance_global: bool,
) -> Dict[str, Any]:
    """Evalúa sin escritura en BD el impacto de una geometría sobre censo, usuarios e incidentes activos."""
    familias = list(FamiliaCenso.objects.filter(ubicacion_vivienda__isnull=False))
    fam_directas: List[Dict[str, Any]] = []
    fam_externas: List[Dict[str, Any]] = []
    fam_by_cedula: Dict[str, Point] = {}
    fam_by_tel: Dict[str, Point] = {}

    personas_dir = ninos_dir = adultos_dir = disc_dir = 0
    personas_ext = 0

    for fam in familias:
        pt = fam.ubicacion_vivienda
        if fam.jefe_familia_cedula and fam.jefe_familia_cedula not in fam_by_cedula:
            fam_by_cedula[fam.jefe_familia_cedula] = pt
        if fam.telefono_contacto and fam.telefono_contacto not in fam_by_tel:
            fam_by_tel[fam.telefono_contacto] = pt

        if geom_afectacion.covers(pt):
            personas_dir += fam.numero_integrantes or 0
            ninos_dir += fam.ninos_menores_5 or 0
            adultos_dir += fam.adultos_mayores or 0
            disc_dir += fam.personas_discapacidad or 0
            fam_directas.append({
                'id': str(fam.id),
                'codigo_censo': fam.codigo_censo,
                'jefe_familia_nombre': fam.jefe_familia_nombre,
                'barrio_sector': fam.barrio_sector,
                'numero_integrantes': fam.numero_integrantes,
                'distancia_metros': 0.0,
                'nivel': 'ALERTA_MAXIMA',
            })
        elif geom_externo.covers(pt):
            dist_m = distancia_punto_a_poligono_metros(pt, geom_afectacion)
            personas_ext += fam.numero_integrantes or 0
            fam_externas.append({
                'id': str(fam.id),
                'codigo_censo': fam.codigo_censo,
                'jefe_familia_nombre': fam.jefe_familia_nombre,
                'barrio_sector': fam.barrio_sector,
                'numero_integrantes': fam.numero_integrantes,
                'distancia_metros': dist_m,
                'nivel': 'ALERTA_NARANJA',
            })

    usuarios_activos = list(Usuario.objects.filter(is_active=True))
    usr_directos: List[Tuple[Usuario, float]] = []
    usr_externos: List[Tuple[Usuario, float]] = []
    usr_globales: List[Usuario] = []

    for usr in usuarios_activos:
        pt = (
            usr.ubicacion_domicilio
            or (fam_by_cedula.get(usr.cedula) if usr.cedula else None)
            or (fam_by_tel.get(usr.telefono) if usr.telefono else None)
        )
        if pt and geom_afectacion.covers(pt):
            usr_directos.append((usr, 0.0))
        elif pt and geom_externo.covers(pt):
            dist_m = distancia_punto_a_poligono_metros(pt, geom_afectacion)
            usr_externos.append((usr, dist_m))
        elif alcance_global:
            usr_globales.append(usr)

    incidentes_activos = ReporteIncidente.objects.exclude(
        estado__in=['ATENDIDO', 'DESCARTADO']
    ).order_by('-fecha_incidente')

    inc_maxima_nucleo: List[Dict[str, Any]] = []
    inc_maxima_rango: List[Dict[str, Any]] = []
    inc_naranja_rango: List[Dict[str, Any]] = []

    for inc in incidentes_activos:
        res = clasificar_alarma_contra_geometria(
            incidente=inc,
            geom_afectacion=geom_afectacion,
            geom_externo=geom_externo,
            tipo_evento_zona=tipo_evento,
            titulo_zona=titulo,
        )
        if res['clasificacion'] == 'NORMAL':
            continue
        item = {
            'id': str(inc.id),
            'tipo_evento': inc.tipo_evento,
            'nivel_gravedad_actual': inc.nivel_gravedad,
            'clasificacion_resultante': res['clasificacion'],
            'alcance': res['alcance'],
            'distancia_metros': res['distancia_metros'],
            'correlacionado': res['correlacionado'],
            'motivo': res['motivo'],
            'latitud': inc.ubicacion.y if inc.ubicacion else None,
            'longitud': inc.ubicacion.x if inc.ubicacion else None,
        }
        if res['alcance'] == 'ZONA_DIRECTA':
            inc_maxima_nucleo.append(item)
        elif res['clasificacion'] == 'ALERTA_MAXIMA':
            inc_maxima_rango.append(item)
        else:
            inc_naranja_rango.append(item)

    total_notificados = len(usr_directos) + len(usr_externos) + len(usr_globales)
    if total_notificados == 0 and (fam_directas or fam_externas):
        total_notificados = len(fam_directas) + len(fam_externas)

    return {
        'familias_zona_directa': len(fam_directas),
        'personas_zona_directa': personas_dir,
        'ninos_zona_directa': ninos_dir,
        'adultos_mayores_zona_directa': adultos_dir,
        'discapacitados_zona_directa': disc_dir,
        'familias_rango_externo': len(fam_externas),
        'personas_rango_externo': personas_ext,
        'usuarios_zona_directa': len(usr_directos),
        'usuarios_rango_externo': len(usr_externos),
        'usuarios_aviso_global': len(usr_globales),
        'usuarios_notificados': len(usr_directos) + len(usr_externos) + len(usr_globales),
        'incidentes_alerta_maxima': len(inc_maxima_nucleo) + len(inc_maxima_rango),
        'incidentes_alerta_maxima_nucleo': len(inc_maxima_nucleo),
        'incidentes_alerta_maxima_correlacionados': len(inc_maxima_rango),
        'incidentes_alerta_naranja': len(inc_naranja_rango),
        'detalle_incidentes': inc_maxima_nucleo + inc_maxima_rango + inc_naranja_rango,
        'detalle_familias_directas': fam_directas[:50],
        'detalle_familias_externas': fam_externas[:50],
        '_usr_directos': usr_directos,
        '_usr_externos': usr_externos,
        '_usr_globales': usr_globales,
        '_fam_directas': fam_directas,
        '_fam_externas': fam_externas,
    }


def previsualizar_impacto_zona(
    tipo_geometria: str,
    centro_lat: float,
    centro_lon: float,
    radio_afectacion_metros: float = 500.0,
    ancho_metros: float = 800.0,
    alto_metros: float = 800.0,
    radio_aviso_externo_km: float = 3.0,
    tipo_evento: str = 'INUNDACION',
    titulo: str = 'Zona de Emergencia',
    nivel_alerta: str = 'ROJA',
    alcance_global: bool = False,
) -> Dict[str, Any]:
    """Calcula la geometría y el impacto esperado en tiempo real antes de guardar o emitir."""
    geom_afectacion = construir_poligono_afectacion(
        tipo_geometria=tipo_geometria,
        centro_lat=centro_lat,
        centro_lon=centro_lon,
        radio_m=radio_afectacion_metros,
        ancho_m=ancho_metros,
        alto_m=alto_metros,
    )
    geom_externo = construir_poligono_aviso_externo(
        geom_afectacion=geom_afectacion,
        tipo_geometria=tipo_geometria,
        centro_lat=centro_lat,
        centro_lon=centro_lon,
        radio_afectacion_m=radio_afectacion_metros,
        ancho_m=ancho_metros,
        alto_m=alto_metros,
        radio_externo_km=radio_aviso_externo_km,
    )

    eval_data = _evaluar_destinatarios_geometria(
        geom_afectacion=geom_afectacion,
        geom_externo=geom_externo,
        tipo_evento=tipo_evento,
        titulo=titulo,
        nivel_alerta=nivel_alerta,
        alcance_global=alcance_global,
    )
    # Remover listas internas con objetos Django
    for internal_key in ('_usr_directos', '_usr_externos', '_usr_globales', '_fam_directas', '_fam_externas'):
        eval_data.pop(internal_key, None)

    eval_data['geometria_afectacion'] = json.loads(geom_afectacion.geojson)
    eval_data['geometria_aviso_externo'] = json.loads(geom_externo.geojson)
    return eval_data


def _aplicar_resultado_a_incidente(
    inc: ReporteIncidente,
    mejor_clasificacion: str,
    mejor_zona: Optional[ZonaEmergenciaActiva],
    mejor_motivo: Optional[str],
    mejor_distancia: Optional[float],
) -> None:
    campos_actualizar = []

    if mejor_clasificacion == 'NORMAL':
        if inc.nivel_gravedad_original:
            inc.nivel_gravedad = inc.nivel_gravedad_original
            inc.nivel_gravedad_original = None
            campos_actualizar.extend(['nivel_gravedad', 'nivel_gravedad_original'])
        if inc.clasificacion_emergencia != 'NORMAL':
            inc.clasificacion_emergencia = 'NORMAL'
            campos_actualizar.append('clasificacion_emergencia')
        if inc.zona_emergencia_vinculada_id is not None:
            inc.zona_emergencia_vinculada = None
            campos_actualizar.append('zona_emergencia_vinculada')
        if inc.motivo_escalamiento is not None:
            inc.motivo_escalamiento = None
            campos_actualizar.append('motivo_escalamiento')
        if inc.distancia_a_zona_metros is not None:
            inc.distancia_a_zona_metros = None
            campos_actualizar.append('distancia_a_zona_metros')
        if campos_actualizar:
            inc.save(update_fields=campos_actualizar)
        return

    # Hay escalamiento (ALERTA_MAXIMA o ALERTA_NARANJA)
    if not inc.nivel_gravedad_original:
        inc.nivel_gravedad_original = inc.nivel_gravedad
        campos_actualizar.append('nivel_gravedad_original')

    gravedad_base = inc.nivel_gravedad_original or inc.nivel_gravedad
    if mejor_clasificacion == 'ALERTA_MAXIMA':
        nueva_gravedad = 'CRITICO'
    elif mejor_clasificacion == 'ALERTA_NARANJA':
        nueva_gravedad = gravedad_base if GRAVITY_RANK.get(gravedad_base, 0) >= GRAVITY_RANK['ALTO'] else 'ALTO'
    else:
        nueva_gravedad = gravedad_base

    if inc.nivel_gravedad != nueva_gravedad:
        inc.nivel_gravedad = nueva_gravedad
        campos_actualizar.append('nivel_gravedad')
    if inc.clasificacion_emergencia != mejor_clasificacion:
        inc.clasificacion_emergencia = mejor_clasificacion
        campos_actualizar.append('clasificacion_emergencia')
    zona_id = mejor_zona.id if mejor_zona else None
    if inc.zona_emergencia_vinculada_id != zona_id:
        inc.zona_emergencia_vinculada = mejor_zona
        campos_actualizar.append('zona_emergencia_vinculada')
    if inc.motivo_escalamiento != mejor_motivo:
        inc.motivo_escalamiento = mejor_motivo
        campos_actualizar.append('motivo_escalamiento')
    if inc.distancia_a_zona_metros != mejor_distancia:
        inc.distancia_a_zona_metros = mejor_distancia
        campos_actualizar.append('distancia_a_zona_metros')

    if campos_actualizar:
        inc.save(update_fields=campos_actualizar)


def evaluar_y_aplicar_emergencias_en_incidente(
    incidente: ReporteIncidente,
    zonas_activas: Optional[List[ZonaEmergenciaActiva]] = None,
) -> None:
    """Evalúa un incidente individual contra todas las zonas activas y actualiza su clasificación."""
    if (incidente.estado or '').upper() in ('ATENDIDO', 'DESCARTADO'):
        return

    zonas = zonas_activas if zonas_activas is not None else list(
        ZonaEmergenciaActiva.objects.filter(activa=True)
    )
    mejor_clasificacion = 'NORMAL'
    mejor_zona = None
    mejor_motivo = None
    mejor_distancia = None
    mejor_rank = 0

    for z in zonas:
        res = clasificar_alarma_contra_geometria(
            incidente=incidente,
            geom_afectacion=z.geometria_afectacion,
            geom_externo=z.geometria_aviso_externo,
            tipo_evento_zona=z.tipo_evento,
            titulo_zona=z.titulo,
        )
        rank = SEVERITY_RANK.get(res['clasificacion'], 0)
        dist = res['distancia_metros'] if res['distancia_metros'] is not None else 1e9
        best_dist = mejor_distancia if mejor_distancia is not None else 1e9
        if rank > mejor_rank or (rank > 0 and rank == mejor_rank and dist < best_dist):
            mejor_rank = rank
            mejor_clasificacion = res['clasificacion']
            mejor_zona = z
            mejor_motivo = res['motivo']
            mejor_distancia = res['distancia_metros']

    _aplicar_resultado_a_incidente(
        inc=incidente,
        mejor_clasificacion=mejor_clasificacion,
        mejor_zona=mejor_zona,
        mejor_motivo=mejor_motivo,
        mejor_distancia=mejor_distancia,
    )


def recalcular_clasificacion_incidentes_activos() -> None:
    """Re-evalúa todos los incidentes activos contra las zonas de emergencia vigentes."""
    zonas = list(ZonaEmergenciaActiva.objects.filter(activa=True))
    incidentes = ReporteIncidente.objects.exclude(estado__in=['ATENDIDO', 'DESCARTADO'])
    for inc in incidentes:
        evaluar_y_aplicar_emergencias_en_incidente(inc, zonas_activas=zonas)


@transaction.atomic
def sincronizar_zona_y_notificaciones(zona: ZonaEmergenciaActiva) -> ZonaEmergenciaActiva:
    """
    Calcula métricas PostGIS de la zona, sincroniza NotificacionEmergencia para familias
    censadas y usuarios, y re-clasifica los incidentes activos.
    """
    if not zona.activa:
        recalcular_clasificacion_incidentes_activos()
        return zona

    eval_data = _evaluar_destinatarios_geometria(
        geom_afectacion=zona.geometria_afectacion,
        geom_externo=zona.geometria_aviso_externo,
        tipo_evento=zona.tipo_evento,
        titulo=zona.titulo,
        nivel_alerta=zona.nivel_alerta,
        alcance_global=zona.alcance_global,
    )

    # Preservar estado de lectura/respuesta previo por destinatario
    prev_user_states = {}
    prev_fam_states = {}
    for n in NotificacionEmergencia.objects.filter(zona_emergencia=zona):
        state = (n.leida, n.estado_ciudadano, n.fecha_lectura)
        if n.usuario_id:
            prev_user_states[str(n.usuario_id)] = state
        elif n.familia_censo_id:
            prev_fam_states[str(n.familia_censo_id)] = state

    NotificacionEmergencia.objects.filter(zona_emergencia=zona).delete()

    nuevas_notifs: List[NotificacionEmergencia] = []
    nivel_general = 'ALERTA_NARANJA' if zona.nivel_alerta == 'ROJA' else 'ALERTA_AMARILLA'

    for usr, dist_m in eval_data['_usr_directos']:
        leida, estado_c, f_lec = prev_user_states.get(str(usr.id), (False, 'PENDIENTE', None))
        nuevas_notifs.append(NotificacionEmergencia(
            zona_emergencia=zona,
            usuario=usr,
            categoria_alcance='ZONA_DIRECTA',
            nivel_asignado='ALERTA_MAXIMA',
            distancia_metros=0.0,
            titulo=f'🚨 ALERTA MÁXIMA: {zona.titulo}',
            mensaje=zona.mensaje_alerta,
            instrucciones=zona.instrucciones_evacuacion,
            leida=leida,
            estado_ciudadano=estado_c,
            fecha_lectura=f_lec,
        ))

    for usr, dist_m in eval_data['_usr_externos']:
        leida, estado_c, f_lec = prev_user_states.get(str(usr.id), (False, 'PENDIENTE', None))
        nuevas_notifs.append(NotificacionEmergencia(
            zona_emergencia=zona,
            usuario=usr,
            categoria_alcance='PERIMETRO_EXTERNO',
            nivel_asignado='ALERTA_NARANJA',
            distancia_metros=dist_m,
            titulo=f'⚠️ ALERTA PERIMETRAL (+{dist_m/1000:.2f} km): {zona.titulo}',
            mensaje=f'Emergencia activa a {dist_m/1000:.2f} km de tu ubicación: {zona.mensaje_alerta}',
            instrucciones=zona.instrucciones_evacuacion,
            leida=leida,
            estado_ciudadano=estado_c,
            fecha_lectura=f_lec,
        ))

    for usr in eval_data['_usr_globales']:
        leida, estado_c, f_lec = prev_user_states.get(str(usr.id), (False, 'PENDIENTE', None))
        nuevas_notifs.append(NotificacionEmergencia(
            zona_emergencia=zona,
            usuario=usr,
            categoria_alcance='ALERTA_GENERAL',
            nivel_asignado=nivel_general,
            distancia_metros=0.0,
            titulo=f'📢 AVISO DE EMERGENCIA EN ESMERALDAS: {zona.titulo}',
            mensaje=zona.mensaje_alerta,
            instrucciones=zona.instrucciones_evacuacion,
            leida=leida,
            estado_ciudadano=estado_c,
            fecha_lectura=f_lec,
        ))

    # Notificaciones para viviendas del censo territorial
    for fam_item in eval_data['_fam_directas']:
        leida, estado_c, f_lec = prev_fam_states.get(fam_item['id'], (False, 'PENDIENTE', None))
        nuevas_notifs.append(NotificacionEmergencia(
            zona_emergencia=zona,
            familia_censo_id=fam_item['id'],
            categoria_alcance='ZONA_DIRECTA',
            nivel_asignado='ALERTA_MAXIMA',
            distancia_metros=0.0,
            titulo=f'🚨 ALERTA MÁXIMA (Vivienda Censada): {zona.titulo}',
            mensaje=zona.mensaje_alerta,
            instrucciones=zona.instrucciones_evacuacion,
            leida=leida,
            estado_ciudadano=estado_c,
            fecha_lectura=f_lec,
        ))

    for fam_item in eval_data['_fam_externas']:
        leida, estado_c, f_lec = prev_fam_states.get(fam_item['id'], (False, 'PENDIENTE', None))
        dist_m = fam_item['distancia_metros']
        nuevas_notifs.append(NotificacionEmergencia(
            zona_emergencia=zona,
            familia_censo_id=fam_item['id'],
            categoria_alcance='PERIMETRO_EXTERNO',
            nivel_asignado='ALERTA_NARANJA',
            distancia_metros=dist_m,
            titulo=f'⚠️ ALERTA PERIMETRAL (+{dist_m/1000:.2f} km): {zona.titulo}',
            mensaje=zona.mensaje_alerta,
            instrucciones=zona.instrucciones_evacuacion,
            leida=leida,
            estado_ciudadano=estado_c,
            fecha_lectura=f_lec,
        ))

    if nuevas_notifs:
        NotificacionEmergencia.objects.bulk_create(nuevas_notifs)

    zona.familias_zona_directa = eval_data['familias_zona_directa']
    zona.personas_zona_directa = eval_data['personas_zona_directa']
    zona.ninos_zona_directa = eval_data['ninos_zona_directa']
    zona.adultos_mayores_zona_directa = eval_data['adultos_mayores_zona_directa']
    zona.discapacitados_zona_directa = eval_data['discapacitados_zona_directa']
    zona.familias_rango_externo = eval_data['familias_rango_externo']
    zona.personas_rango_externo = eval_data['personas_rango_externo']
    zona.incidentes_alerta_maxima = eval_data['incidentes_alerta_maxima']
    zona.incidentes_alerta_naranja = eval_data['incidentes_alerta_naranja']
    zona.usuarios_notificados = eval_data['usuarios_notificados']
    zona.save(update_fields=[
        'familias_zona_directa', 'personas_zona_directa', 'ninos_zona_directa',
        'adultos_mayores_zona_directa', 'discapacitados_zona_directa',
        'familias_rango_externo', 'personas_rango_externo',
        'incidentes_alerta_maxima', 'incidentes_alerta_naranja',
        'usuarios_notificados', 'fecha_actualizacion',
    ])

    recalcular_clasificacion_incidentes_activos()
    return zona


def obtener_alertas_para_usuario(
    usuario: Optional[Usuario] = None,
    lat: Optional[float] = None,
    lon: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Calcula las alertas vigentes para un usuario (por GPS actual o domicilio registrado)
    y retorna lista priorizada por severidad + resumen máximo.
    """
    zonas_activas = list(ZonaEmergenciaActiva.objects.filter(activa=True).order_by('-fecha_creacion'))
    punto_usuario: Optional[Point] = None
    if lat is not None and lon is not None:
        try:
            punto_usuario = Point(float(lon), float(lat), srid=4326)
        except (ValueError, TypeError):
            punto_usuario = None
    if punto_usuario is None and usuario and getattr(usuario, 'is_authenticated', False):
        punto_usuario = _resolver_punto_usuario(usuario)

    notifs_by_zona: Dict[str, NotificacionEmergencia] = {}
    if usuario and getattr(usuario, 'is_authenticated', False):
        for n in NotificacionEmergencia.objects.filter(
            usuario=usuario,
            zona_emergencia__activa=True,
        ):
            notifs_by_zona[str(n.zona_emergencia_id)] = n

    alertas: List[Dict[str, Any]] = []
    for zona in zonas_activas:
        notif = notifs_by_zona.get(str(zona.id))
        categoria = None
        nivel_efectivo = None
        distancia_m = None

        if punto_usuario is not None:
            if zona.geometria_afectacion.covers(punto_usuario):
                categoria = 'ZONA_DIRECTA'
                nivel_efectivo = 'ALERTA_MAXIMA'
                distancia_m = 0.0
            elif zona.geometria_aviso_externo.covers(punto_usuario):
                categoria = 'PERIMETRO_EXTERNO'
                nivel_efectivo = 'ALERTA_NARANJA'
                distancia_m = distancia_punto_a_poligono_metros(punto_usuario, zona.geometria_afectacion)
            elif zona.alcance_global:
                categoria = 'ALERTA_GENERAL'
                nivel_efectivo = 'ALERTA_NARANJA' if zona.nivel_alerta == 'ROJA' else 'ALERTA_AMARILLA'
                distancia_m = distancia_punto_a_poligono_metros(punto_usuario, zona.geometria_afectacion)
        elif zona.alcance_global or notif is not None:
            if notif:
                categoria = notif.categoria_alcance
                nivel_efectivo = notif.nivel_asignado
                distancia_m = notif.distancia_metros
            else:
                categoria = 'ALERTA_GENERAL'
                nivel_efectivo = 'ALERTA_NARANJA' if zona.nivel_alerta == 'ROJA' else 'ALERTA_AMARILLA'
                distancia_m = None

        if not categoria:
            continue

        alertas.append({
            'zona_id': str(zona.id),
            'notificacion_id': str(notif.id) if notif else None,
            'titulo': zona.titulo,
            'sector': zona.sector,
            'tipo_evento': zona.tipo_evento,
            'nivel_alerta_zona': zona.nivel_alerta,
            'nivel_efectivo': nivel_efectivo,
            'categoria_alcance': categoria,
            'distancia_metros': distancia_m,
            'radio_aviso_externo_km': zona.radio_aviso_externo_km,
            'alcance_global': zona.alcance_global,
            'mensaje_alerta': zona.mensaje_alerta,
            'instrucciones_evacuacion': zona.instrucciones_evacuacion,
            'centro_lat': zona.centro.y if zona.centro else None,
            'centro_lon': zona.centro.x if zona.centro else None,
            'leida': notif.leida if notif else False,
            'estado_ciudadano': notif.estado_ciudadano if notif else 'PENDIENTE',
            'fecha_creacion': zona.fecha_creacion.isoformat() if zona.fecha_creacion else None,
        })

    alertas.sort(
        key=lambda a: (
            -SEVERITY_RANK.get(a['nivel_efectivo'], 0),
            a['distancia_metros'] if a['distancia_metros'] is not None else 1e9,
        )
    )

    resumen_maximo = alertas[0]['nivel_efectivo'] if alertas else 'NORMAL'
    return {
        'total_alertas': len(alertas),
        'resumen_maximo': resumen_maximo,
        'alertas': alertas,
    }
