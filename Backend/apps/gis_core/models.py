import uuid
from django.contrib.gis.db import models
from django.conf import settings

class ZonaRiesgo(models.Model):
    id = models.AutoField(primary_key=True)
    nombre = models.CharField(max_length=150)
    tipo_evento = models.CharField(max_length=80, default='INUNDACION')
    nivel_riesgo = models.CharField(
        max_length=20,
        choices=[('ALTO', 'Alto'), ('MEDIO', 'Medio'), ('BAJO', 'Bajo')],
        default='ALTO'
    )
    descripcion = models.TextField(null=True, blank=True)
    geometria = models.PolygonField(srid=4326)
    activo = models.BooleanField(default=True)
    fecha_levantamiento = models.DateField(null=True, blank=True)
    fuente_informacion = models.CharField(max_length=150, null=True, blank=True)

    # Gobernanza dinámica de alerta (Activada por Gestor / Operador / Admin)
    alerta_activa = models.BooleanField(default=False)
    nivel_alerta = models.CharField(max_length=20, default='ROJA', blank=True)
    mensaje_alerta = models.TextField(null=True, blank=True)
    instrucciones_alerta = models.TextField(null=True, blank=True)
    fecha_alerta = models.DateTimeField(null=True, blank=True)
    emitida_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='alertas_emitidas'
    )

    class Meta:
        db_table = 'zonas_riesgo'
        verbose_name = 'Zona de Riesgo'
        verbose_name_plural = 'Zonas de Riesgo'

    def __str__(self):
        return f"{self.nombre} ({self.nivel_riesgo})"

class CapaHidricaVial(models.Model):
    id = models.AutoField(primary_key=True)
    nombre = models.CharField(max_length=150)
    tipo = models.CharField(max_length=50) # 'RIO', 'ESTERO', 'PUENTE', 'CARRETERA_PRINCIPAL'
    geometria = models.LineStringField(srid=4326)
    caudal_referencia = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    observaciones = models.TextField(null=True, blank=True)

    class Meta:
        db_table = 'capas_hidricas_viales'
        verbose_name = 'Capa Hídrica o Vial'
        verbose_name_plural = 'Capas Hídricas y Viales'

    def __str__(self):
        return f"{self.nombre} [{self.tipo}]"

class InfraestructuraEsencial(models.Model):
    id = models.AutoField(primary_key=True)
    nombre = models.CharField(max_length=180)
    tipo = models.CharField(max_length=60) # 'HOSPITAL', 'BOMBEROS'
    direccion = models.TextField(null=True, blank=True)
    telefono_contacto = models.CharField(max_length=30, null=True, blank=True)
    contacto_responsable = models.CharField(max_length=120, null=True, blank=True)
    capacidad_atencion = models.IntegerField(null=True, blank=True)
    ubicacion = models.PointField(srid=4326)
    activo = models.BooleanField(default=True)

    class Meta:
        db_table = 'infraestructuras_esenciales'
        verbose_name = 'Infraestructura Esencial'
        verbose_name_plural = 'Infraestructuras Esenciales'

    def __str__(self):
        return f"{self.nombre} ({self.tipo})"


class ZonaEmergenciaActiva(models.Model):
    NIVEL_ALERTA_CHOICES = [
        ('ROJA', 'Alerta Roja (Evacuación)'),
        ('NARANJA', 'Alerta Naranja (Preparación)'),
        ('AMARILLA', 'Alerta Amarilla (Monitoreo)'),
    ]
    TIPO_GEOMETRIA_CHOICES = [
        ('CIRCULO', 'Círculo'),
        ('CUADRADO', 'Cuadrado / Rectángulo'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    titulo = models.CharField(max_length=180)
    sector = models.CharField(max_length=180)
    tipo_evento = models.CharField(max_length=80, default='INUNDACION')
    nivel_alerta = models.CharField(
        max_length=20,
        choices=NIVEL_ALERTA_CHOICES,
        default='ROJA'
    )
    mensaje_alerta = models.TextField()
    instrucciones_evacuacion = models.TextField(blank=True, default='')

    tipo_geometria = models.CharField(
        max_length=20,
        choices=TIPO_GEOMETRIA_CHOICES,
        default='CIRCULO'
    )
    centro = models.PointField(srid=4326)
    radio_afectacion_metros = models.FloatField(default=500.0)
    ancho_metros = models.FloatField(default=800.0)
    alto_metros = models.FloatField(default=800.0)
    geometria_afectacion = models.PolygonField(srid=4326)

    radio_aviso_externo_km = models.FloatField(default=3.0)
    geometria_aviso_externo = models.PolygonField(srid=4326)
    alcance_global = models.BooleanField(default=False)

    # Métricas snapshot calculadas en PostGIS
    familias_zona_directa = models.IntegerField(default=0)
    personas_zona_directa = models.IntegerField(default=0)
    ninos_zona_directa = models.IntegerField(default=0)
    adultos_mayores_zona_directa = models.IntegerField(default=0)
    discapacitados_zona_directa = models.IntegerField(default=0)
    familias_rango_externo = models.IntegerField(default=0)
    personas_rango_externo = models.IntegerField(default=0)
    incidentes_alerta_maxima = models.IntegerField(default=0)
    incidentes_alerta_naranja = models.IntegerField(default=0)
    usuarios_notificados = models.IntegerField(default=0)

    activa = models.BooleanField(default=True)
    emitida_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='zonas_emergencia_emitidas'
    )
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)
    fecha_cierre = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'zonas_emergencia_activas'
        verbose_name = 'Zona de Emergencia Activa'
        verbose_name_plural = 'Zonas de Emergencia Activas'
        ordering = ['-fecha_creacion']

    def __str__(self):
        return f"{self.titulo} ({self.nivel_alerta} • {'ACTIVA' if self.activa else 'CERRADA'})"


class NotificacionEmergencia(models.Model):
    CATEGORIA_ALCANCE_CHOICES = [
        ('ZONA_DIRECTA', 'Dentro de Zona Afectada'),
        ('PERIMETRO_EXTERNO', 'En Rango Perimetral'),
        ('ALERTA_GENERAL', 'Aviso General a Todos los Usuarios'),
    ]
    NIVEL_ASIGNADO_CHOICES = [
        ('ALERTA_MAXIMA', 'Alerta Máxima'),
        ('ALERTA_NARANJA', 'Alerta Naranja'),
        ('ALERTA_AMARILLA', 'Alerta Amarilla'),
    ]
    ESTADO_CIUDADANO_CHOICES = [
        ('PENDIENTE', 'Pendiente'),
        ('A_SALVO', 'Estoy a Salvo'),
        ('NECESITA_AYUDA', 'Necesita Ayuda'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    zona_emergencia = models.ForeignKey(
        ZonaEmergenciaActiva,
        on_delete=models.CASCADE,
        related_name='notificaciones'
    )
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='notificaciones_emergencia'
    )
    familia_censo = models.ForeignKey(
        'humanitarian_aid.FamiliaCenso',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='notificaciones_emergencia'
    )
    categoria_alcance = models.CharField(
        max_length=25,
        choices=CATEGORIA_ALCANCE_CHOICES,
        default='ZONA_DIRECTA'
    )
    nivel_asignado = models.CharField(
        max_length=25,
        choices=NIVEL_ASIGNADO_CHOICES,
        default='ALERTA_MAXIMA'
    )
    distancia_metros = models.FloatField(default=0.0)
    titulo = models.CharField(max_length=200)
    mensaje = models.TextField()
    instrucciones = models.TextField(blank=True, default='')
    leida = models.BooleanField(default=False)
    estado_ciudadano = models.CharField(
        max_length=20,
        choices=ESTADO_CIUDADANO_CHOICES,
        default='PENDIENTE'
    )
    fecha_envio = models.DateTimeField(auto_now_add=True)
    fecha_lectura = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'notificaciones_emergencia'
        verbose_name = 'Notificación de Emergencia'
        verbose_name_plural = 'Notificaciones de Emergencia'
        ordering = ['-fecha_envio']

    def __str__(self):
        return f"{self.nivel_asignado} ({self.categoria_alcance}) - {self.titulo}"

