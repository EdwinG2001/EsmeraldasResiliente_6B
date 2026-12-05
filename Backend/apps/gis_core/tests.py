from django.contrib.gis.geos import Point
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.authentication.models import RolUsuario, Usuario
from apps.humanitarian_aid.models import FamiliaCenso
from apps.reports.models import ReporteIncidente

from .models import NotificacionEmergencia, ZonaEmergenciaActiva
from .services import (
    construir_poligono_afectacion,
    construir_poligono_aviso_externo,
    sincronizar_zona_y_notificaciones,
)


class ZonaEmergenciaPerimetroTestCase(TransactionTestCase):
    """
    Pruebas integrales de geometrías (círculo/cuadrado), escalamiento automático
    de alarmas (ALERTA_MAXIMA vs ALERTA_NARANJA), redimensionamiento y endpoints REST.
    """

    def setUp(self):
        self.client = APIClient()
        self.centro_lat = 0.9681
        self.centro_lon = -79.6582

        self.usuario_nucleo = Usuario.objects.create_user(
            telefono='0991111111',
            password='TestPassword123*',
            first_name='Usuario',
            last_name='Nucleo',
            rol=RolUsuario.CIUDADANO,
            ubicacion_domicilio=Point(-79.6582, 0.9681, srid=4326),
        )
        self.usuario_rango = Usuario.objects.create_user(
            telefono='0992222222',
            password='TestPassword123*',
            first_name='Usuario',
            last_name='Rango',
            rol=RolUsuario.CIUDADANO,
            # ~1.8 km al este del centro (dentro del anillo +3 km cuando radio núcleo = 500m)
            ubicacion_domicilio=Point(-79.6420, 0.9681, srid=4326),
        )
        self.usuario_lejano = Usuario.objects.create_user(
            telefono='0993333333',
            password='TestPassword123*',
            first_name='Usuario',
            last_name='Lejano',
            rol=RolUsuario.CIUDADANO,
            # ~8 km al sur (fuera de 3 km y 5 km)
            ubicacion_domicilio=Point(-79.6582, 0.8960, srid=4326),
        )

        self.fam_nucleo = FamiliaCenso.objects.create(
            codigo_censo='TEST-FAM-01',
            jefe_familia_nombre='Familia Nucleo',
            jefe_familia_cedula='0809990001',
            barrio_sector='Isla Piedad',
            ubicacion_vivienda=Point(-79.6582, 0.9681, srid=4326),
            numero_integrantes=5,
            ninos_menores_5=2,
        )
        self.fam_rango_4km = FamiliaCenso.objects.create(
            codigo_censo='TEST-FAM-02',
            jefe_familia_nombre='Familia 4km',
            jefe_familia_cedula='0809990002',
            barrio_sector='Sector 4km',
            # ~4.0 km al norte del borde de 500m (lat + 0.0405 deg ≈ 4.5 km del centro -> ~4.0 km del borde)
            ubicacion_vivienda=Point(-79.6582, 1.0086, srid=4326),
            numero_integrantes=4,
        )

        # Incidentes para probar clasificación:
        self.inc_nucleo = ReporteIncidente.objects.create(
            tipo_evento='VIA_CORTADA',
            nivel_gravedad='BAJO',
            descripcion='Corte vial en el centro del sector afectado',
            ubicacion=Point(-79.6582, 0.9681, srid=4326),
            fecha_incidente=timezone.now(),
        )
        self.inc_rango_inundacion = ReporteIncidente.objects.create(
            tipo_evento='INUNDACION',
            nivel_gravedad='MEDIO',
            descripcion='Agua ingresando a viviendas en sector cercano',
            ubicacion=Point(-79.6420, 0.9681, srid=4326),
            fecha_incidente=timezone.now(),
        )
        self.inc_rango_otro = ReporteIncidente.objects.create(
            tipo_evento='VIA_CORTADA',
            nivel_gravedad='BAJO',
            descripcion='Poste caído sin relación fluvial',
            ubicacion=Point(-79.6420, 0.9685, srid=4326),
            fecha_incidente=timezone.now(),
        )
        self.inc_fuera = ReporteIncidente.objects.create(
            tipo_evento='INUNDACION',
            nivel_gravedad='MEDIO',
            descripcion='Incidente lejano fuera del rango',
            ubicacion=Point(-79.6582, 0.8960, srid=4326),
            fecha_incidente=timezone.now(),
        )

    def test_circulo_escalamiento_redimensionamiento_y_restauracion(self):
        # 1. Crear zona circular (radio 500m, rango externo 3km, alcance_global=True)
        resp = self.client.post(
            '/api/v1/gis/emergencias/',
            data={
                'titulo': 'Inundación Prueba Isla Piedad',
                'sector': 'Isla Piedad',
                'tipo_evento': 'INUNDACION',
                'nivel_alerta': 'ROJA',
                'mensaje_alerta': 'Inundación severa en curso.',
                'instrucciones_evacuacion': 'Evacuar a zona alta.',
                'tipo_geometria': 'CIRCULO',
                'centro_lat': self.centro_lat,
                'centro_lon': self.centro_lon,
                'radio_afectacion_metros': 500,
                'radio_aviso_externo_km': 3.0,
                'alcance_global': True,
            },
            format='json',
        )
        self.assertEqual(resp.status_code, 201)
        zona_id = resp.data['zona']['id']
        zona = ZonaEmergenciaActiva.objects.get(id=zona_id)

        # Refrescar incidentes
        self.inc_nucleo.refresh_from_db()
        self.inc_rango_inundacion.refresh_from_db()
        self.inc_rango_otro.refresh_from_db()
        self.inc_fuera.refresh_from_db()

        # Regla 1: Dentro del núcleo -> ALERTA_MAXIMA + CRITICO
        self.assertEqual(self.inc_nucleo.clasificacion_emergencia, 'ALERTA_MAXIMA')
        self.assertEqual(self.inc_nucleo.nivel_gravedad, 'CRITICO')
        self.assertEqual(self.inc_nucleo.nivel_gravedad_original, 'BAJO')

        # Regla 2: En rango +3km y correlacionado con inundación -> ALERTA_MAXIMA + CRITICO
        self.assertEqual(self.inc_rango_inundacion.clasificacion_emergencia, 'ALERTA_MAXIMA')
        self.assertEqual(self.inc_rango_inundacion.nivel_gravedad, 'CRITICO')
        self.assertEqual(self.inc_rango_inundacion.nivel_gravedad_original, 'MEDIO')

        # Regla 3: En rango +3km y NO correlacionado -> ALERTA_NARANJA + ALTO
        self.assertEqual(self.inc_rango_otro.clasificacion_emergencia, 'ALERTA_NARANJA')
        self.assertEqual(self.inc_rango_otro.nivel_gravedad, 'ALTO')
        self.assertEqual(self.inc_rango_otro.nivel_gravedad_original, 'BAJO')

        # Regla 4: Fuera de rango -> NORMAL
        self.assertEqual(self.inc_fuera.clasificacion_emergencia, 'NORMAL')
        self.assertEqual(self.inc_fuera.nivel_gravedad, 'MEDIO')

        # Verificar que familia a 4km aún NO estaba en rango 3km
        self.assertEqual(zona.familias_zona_directa, 1)
        self.assertEqual(zona.familias_rango_externo, 0)

        # Notificaciones generadas incluyendo usuario_lejano por alcance_global=True
        self.assertTrue(
            NotificacionEmergencia.objects.filter(
                zona_emergencia=zona,
                usuario=self.usuario_lejano,
                categoria_alcance='ALERTA_GENERAL',
            ).exists()
        )

        # 2. Redimensionar rango externo a 5 km -> ahora captura a fam_rango_4km
        patch_resp = self.client.patch(
            f'/api/v1/gis/emergencias/{zona_id}/',
            data={'radio_aviso_externo_km': 5.0},
            format='json',
        )
        self.assertEqual(patch_resp.status_code, 200)
        zona.refresh_from_db()
        self.assertEqual(zona.familias_rango_externo, 1)

        # 3. Endpoints de consulta en vivo
        prev_resp = self.client.post(
            '/api/v1/gis/emergencias/previsualizar/',
            data={
                'tipo_geometria': 'CUADRADO',
                'centro_lat': self.centro_lat,
                'centro_lon': self.centro_lon,
                'ancho_metros': 800,
                'alto_metros': 800,
                'radio_aviso_externo_km': 3.0,
                'tipo_evento': 'INUNDACION',
            },
            format='json',
        )
        self.assertEqual(prev_resp.status_code, 200)
        self.assertEqual(prev_resp.data['familias_zona_directa'], 1)
        self.assertIn('geometria_afectacion', prev_resp.data)

        # Regla de negocio +150 m: si núcleo=300m y externo=300m -> sube automáticamente a 450m
        rule_resp = self.client.post(
            '/api/v1/gis/emergencias/previsualizar/',
            data={
                'tipo_geometria': 'CIRCULO',
                'centro_lat': self.centro_lat,
                'centro_lon': self.centro_lon,
                'radio_afectacion_metros': 300,
                'radio_aviso_externo_metros': 300,
                'tipo_evento': 'INUNDACION',
            },
            format='json',
        )
        self.assertEqual(rule_resp.status_code, 200)
        self.assertEqual(rule_resp.data['radio_aviso_externo_metros'], 450)
        self.assertEqual(rule_resp.data['margen_externo_metros'], 150)

        mis_resp = self.client.get(
            f'/api/v1/gis/emergencias/mis-alertas/?lat={self.centro_lat}&lon={self.centro_lon}'
        )
        self.assertEqual(mis_resp.status_code, 200)
        self.assertGreaterEqual(mis_resp.data['total_alertas'], 1)
        self.assertEqual(mis_resp.data['resumen_maximo'], 'ALERTA_MAXIMA')

        pts_resp = self.client.get('/api/v1/gis/puntos-afectados/')
        self.assertEqual(pts_resp.status_code, 200)
        self.assertEqual(pts_resp.data['resumen_censo']['en_alerta_maxima'], 1)

        # 4. Cerrar / eliminar la zona -> restaura gravedades originales
        del_resp = self.client.delete(f'/api/v1/gis/emergencias/{zona_id}/')
        self.assertEqual(del_resp.status_code, 200)

        self.inc_nucleo.refresh_from_db()
        self.inc_rango_inundacion.refresh_from_db()
        self.inc_rango_otro.refresh_from_db()
        self.assertEqual(self.inc_nucleo.clasificacion_emergencia, 'NORMAL')
        self.assertEqual(self.inc_nucleo.nivel_gravedad, 'BAJO')
        self.assertIsNone(self.inc_nucleo.nivel_gravedad_original)
        self.assertEqual(self.inc_rango_inundacion.nivel_gravedad, 'MEDIO')
        self.assertEqual(self.inc_rango_otro.nivel_gravedad, 'BAJO')

    def test_cuadrado_y_nuevo_incidente_automatico(self):
        geom_nuc = construir_poligono_afectacion(
            'CUADRADO', self.centro_lat, self.centro_lon, ancho_m=1000, alto_m=1000
        )
        geom_ext = construir_poligono_aviso_externo(
            geom_nuc, 'CUADRADO', self.centro_lat, self.centro_lon, 500, 1000, 1000, 3.0
        )
        zona = ZonaEmergenciaActiva.objects.create(
            titulo='Cuadrado Centro',
            sector='Centro',
            tipo_evento='INUNDACION',
            nivel_alerta='ROJA',
            mensaje_alerta='Sector cubierto',
            tipo_geometria='CUADRADO',
            centro=Point(self.centro_lon, self.centro_lat, srid=4326),
            ancho_metros=1000,
            alto_metros=1000,
            geometria_afectacion=geom_nuc,
            radio_aviso_externo_km=3.0,
            geometria_aviso_externo=geom_ext,
        )
        sincronizar_zona_y_notificaciones(zona)

        # Crear un incidente nuevo vía API dentro del cuadrado -> debe escalar al instante
        create_resp = self.client.post(
            '/api/v1/reportes/crear/',
            data={
                'tipo_evento': 'OTRO',
                'nivel_gravedad': 'MEDIO',
                'descripcion': 'Nuevo reporte ciudadano dentro del cuadrado',
                'lat': self.centro_lat,
                'lon': self.centro_lon,
                'fecha_incidente': timezone.now().isoformat(),
            },
            format='json',
        )
        self.assertEqual(create_resp.status_code, 201)
        nuevo_id = create_resp.data['id']
        nuevo = ReporteIncidente.objects.get(id=nuevo_id)
        self.assertEqual(nuevo.clasificacion_emergencia, 'ALERTA_MAXIMA')
        self.assertEqual(nuevo.nivel_gravedad, 'CRITICO')
