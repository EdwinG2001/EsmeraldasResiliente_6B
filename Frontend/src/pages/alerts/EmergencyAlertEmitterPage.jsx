import React, { useState, useEffect, useRef, useCallback, useMemo } from 'react';
import { useSearchParams, useNavigate } from 'react-router-dom';
import {
  MapContainer,
  TileLayer,
  GeoJSON,
  Marker,
  Popup,
  Circle,
  CircleMarker,
  Rectangle,
  useMap,
  useMapEvents,
} from 'react-leaflet';
import L from 'leaflet';
import {
  ArrowLeft,
  BellRing,
  Circle as CircleIcon,
  Square,
  Plus,
  Radio,
  Search,
  Send,
  Trash2,
  Edit3,
  RefreshCw,
  CheckCircle2,
  ShieldAlert,
  Sliders,
  Eye,
  XCircle,
  Crosshair,
} from 'lucide-react';
import { gisApi } from '../../api/gisApi';
import { reportsApi } from '../../api/reportsApi';
import { evacuationApi } from '../../api/evacuationApi';
import { useAuth } from '../../context/AuthContext';
import { ErrorBoundary } from '../../components/common/ErrorBoundary';

const ESMERALDAS_CENTER = [0.9681, -79.6582];
const METERS_PER_DEG_LAT = 111320.0;
const MIN_EXTRA_METROS = 150;

const SECTOR_PRESETS = [
  { nombre: 'Las 50 Casas / Ribera Río Teaone', lat: 0.9285, lon: -79.6675, radio: 300 },
  { nombre: 'Isla Piedad / Ribera Río Esmeraldas', lat: 0.9681, lon: -79.6582, radio: 400 },
  { nombre: 'El Cabezón / Acceso Sur', lat: 0.9299, lon: -79.6757, radio: 350 },
  { nombre: 'Las Palmas / Malecón', lat: 0.9930, lon: -79.6465, radio: 500 },
  { nombre: 'Centro de Esmeraldas / 5 de Agosto', lat: 0.9669, lon: -79.6531, radio: 450 },
];

const INITIAL_DRAFT_FORM = {
  titulo: 'Inundación en Las 50 Casas / Ribera Río Teaone',
  sector: '50 Casas / Ribera del Río Teaone',
  tipo_evento: 'INUNDACION',
  nivel_alerta: 'ROJA',
  mensaje_alerta:
    'Alerta máxima por inundación urbana y crecida del río. Evacuar zonas bajas hacia albergues oficiales.',
  instrucciones_evacuacion:
    'Dirigirse a pie hacia el Coliseo Nubia Villacís Díaz o Unidad Educativa Luis Vargas Torres.',
  tipo_geometria: 'CIRCULO',
  centro_lat: 0.9285,
  centro_lon: -79.6675,
  radio_afectacion_metros: 300,
  ancho_metros: 600,
  alto_metros: 600,
  cuadrado_perfecto: true,
  radio_aviso_externo_metros: 450,
  alcance_global: true,
};

const getLonMetersPerDeg = (lat) => METERS_PER_DEG_LAT * Math.max(0.1, Math.cos((lat * Math.PI) / 180));

const haversineMeters = (lat1, lon1, lat2, lon2) => {
  const R = 6371000;
  const toRad = (d) => (d * Math.PI) / 180;
  const dLat = toRad(lat2 - lat1);
  const dLon = toRad(lon2 - lon1);
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.atan2(Math.sqrt(a), Math.sqrt(Math.max(0, 1 - a)));
};

const getNucleoRefMeters = (f) =>
  f.tipo_geometria === 'CUADRADO'
    ? Math.max(Number(f.ancho_metros || 600), Number(f.alto_metros || 600)) / 2
    : Number(f.radio_afectacion_metros || 300);

const enforceOuterRadius = (nextForm) => {
  const nucleoRef = getNucleoRefMeters(nextForm);
  const minOuter = Math.round(nucleoRef + MIN_EXTRA_METROS);
  const currentOuter = Number(nextForm.radio_aviso_externo_metros || minOuter);
  return {
    ...nextForm,
    radio_aviso_externo_metros: Math.max(minOuter, Math.round(currentOuter)),
  };
};

const createCenterDragIcon = () =>
  L.divIcon({
    html: `
      <div style="width:28px;height:28px;border-radius:50%;background:#dc2626;border:3px solid #ffffff;box-shadow:0 0 14px rgba(220,38,38,0.85);display:flex;align-items:center;justify-content:center;cursor:move;">
        <div style="width:8px;height:8px;border-radius:50%;background:#ffffff;"></div>
      </div>
    `,
    className: 'emergency-center-handle',
    iconSize: [28, 28],
    iconAnchor: [14, 14],
  });

const createResizeHandleIcon = (label = '↔ Redimensionar') =>
  L.divIcon({
    html: `
      <div style="display:flex;align-items:center;gap:4px;cursor:ew-resize;">
        <div style="width:18px;height:18px;border-radius:4px;background:#ffffff;border:3px solid #dc2626;box-shadow:0 2px 8px rgba(0,0,0,0.5);"></div>
        <span style="background:rgba(15,23,42,0.92);color:#fff;font-size:10px;font-weight:800;padding:2px 6px;border-radius:6px;white-space:nowrap;border:1px solid #f87171;">${label}</span>
      </div>
    `,
    className: 'emergency-resize-handle',
    iconSize: [120, 22],
    iconAnchor: [9, 11],
  });

function MapInteractionHandler({ onMapClick, targetFly }) {
  const map = useMap();

  useEffect(() => {
    if (targetFly) {
      map.flyTo([targetFly.lat, targetFly.lon], targetFly.zoom || 14, { duration: 0.9 });
    }
  }, [targetFly, map]);

  useMapEvents({
    click: (e) => {
      if (onMapClick) {
        onMapClick(e.latlng.lat, e.latlng.lng);
      }
    },
  });

  return null;
}

export const EmergencyAlertEmitterPage = () => {
  const { isAdmin, isGestor, isOperador } = useAuth();
  const canOperate = Boolean(isAdmin || isGestor || isOperador);
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();

  // Modo del editor: 'IDLE' (navegación libre, sin nada seleccionado) | 'CREATE' | 'EDIT'
  const [editorMode, setEditorMode] = useState(() => (searchParams.get('edit') ? 'EDIT' : 'IDLE'));
  const [editingId, setEditingId] = useState(() => searchParams.get('edit') || null);
  const [zoneSearch, setZoneSearch] = useState('');

  const [baseMap, setBaseMap] = useState('sat');
  const [targetFly, setTargetFly] = useState(() => ({ lat: 0.955, lon: -79.660, zoom: 13, ts: 1 }));
  const isDraggingRef = useRef(false);
  const [previewNonce, setPreviewNonce] = useState(0);

  const [form, setForm] = useState(INITIAL_DRAFT_FORM);

  // Capas territoriales reales desde Aiven PostGIS
  const [zonasActivas, setZonasActivas] = useState([]);
  const [familiasCensadas, setFamiliasCensadas] = useState([]);
  const [incidentesActivos, setIncidentesActivos] = useState([]);
  const [albergues, setAlbergues] = useState([]);
  const [showLayers, setShowLayers] = useState({
    censo: true,
    incidentes: true,
    zonasGuardadas: true,
    albergues: true,
  });

  // Previsualización PostGIS en vivo (solo activa en modo CREATE o EDIT)
  const [preview, setPreview] = useState(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [statusBanner, setStatusBanner] = useState(null);
  const [clickToPlace, setClickToPlace] = useState(true);

  const loadTerritorialData = useCallback(async () => {
    try {
      const [ptsRes, incRes, albRes] = await Promise.allSettled([
        gisApi.getPuntosAfectados(),
        reportsApi.getReportes(),
        evacuationApi.getAlbergues(),
      ]);

      if (ptsRes.status === 'fulfilled' && ptsRes.value) {
        setZonasActivas(ptsRes.value.zonas_activas || []);
        setFamiliasCensadas(ptsRes.value.familias_censadas || []);
      }

      if (incRes.status === 'fulfilled' && incRes.value) {
        const raw = incRes.value;
        const feats = Array.isArray(raw) ? raw : raw.features || raw.results?.features || [];
        const activos = feats.filter((f) => {
          const p = f.properties || f;
          const est = (p.estado || '').toUpperCase();
          return est !== 'ATENDIDO' && est !== 'DESCARTADO';
        });
        setIncidentesActivos(activos);
      }

      if (albRes.status === 'fulfilled' && albRes.value) {
        const rawA = albRes.value;
        const listA = Array.isArray(rawA) ? rawA : rawA.features || rawA.results?.features || [];
        setAlbergues(listA);
      }
    } catch (err) {
      console.error('Error cargando capa territorial:', err);
    }
  }, []);

  const cargarZonaEnEditor = useCallback((z) => {
    setEditorMode('EDIT');
    setEditingId(z.id);
    const tipoGeom = z.tipo_geometria || 'CIRCULO';
    const radioAf = Number(z.radio_afectacion_metros || 300);
    const ancho = Number(z.ancho_metros || 600);
    const alto = Number(z.alto_metros || 600);
    const nucleoRef = tipoGeom === 'CUADRADO' ? Math.max(ancho, alto) / 2 : radioAf;
    const margenM = Math.max(
      MIN_EXTRA_METROS,
      Math.round(Number(z.margen_externo_metros || (z.radio_aviso_externo_km || 0.15) * 1000))
    );
    const extMetros = Number(z.radio_aviso_externo_metros || nucleoRef + margenM);

    setForm(
      enforceOuterRadius({
        titulo: z.titulo || '',
        sector: z.sector || '',
        tipo_evento: z.tipo_evento || 'INUNDACION',
        nivel_alerta: z.nivel_alerta || 'ROJA',
        mensaje_alerta: z.mensaje_alerta || '',
        instrucciones_evacuacion: z.instrucciones_evacuacion || '',
        tipo_geometria: tipoGeom,
        centro_lat: Number(z.centro_lat || 0.9681),
        centro_lon: Number(z.centro_lon || -79.6582),
        radio_afectacion_metros: radioAf,
        ancho_metros: ancho,
        alto_metros: alto,
        cuadrado_perfecto: Math.abs(ancho - alto) < 5,
        radio_aviso_externo_metros: Math.max(Math.round(nucleoRef + MIN_EXTRA_METROS), Math.round(extMetros)),
        alcance_global: Boolean(z.alcance_global),
      })
    );
    setTargetFly({
      lat: Number(z.centro_lat || 0.9681),
      lon: Number(z.centro_lon || -79.6582),
      zoom: 14,
      ts: Date.now(),
    });
  }, []);

  useEffect(() => {
    loadTerritorialData();
  }, [loadTerritorialData]);

  // Cargar únicamente si el usuario llegó explícitamente con ?edit=<uuid> en la URL
  useEffect(() => {
    const editParam = searchParams.get('edit');
    if (!editParam || zonasActivas.length === 0) return;
    const found = zonasActivas.find((z) => String(z.id) === String(editParam));
    if (found) {
      cargarZonaEnEditor(found);
    }
  }, [searchParams, zonasActivas, cargarZonaEnEditor]);

  // Previsualización PostGIS en vivo (solo cuando editorMode !== 'IDLE' y sin arrastrar)
  useEffect(() => {
    if (editorMode === 'IDLE' || isDraggingRef.current) {
      if (editorMode === 'IDLE') setPreview(null);
      return;
    }
    let active = true;
    const timer = setTimeout(async () => {
      setPreviewLoading(true);
      try {
        const res = await gisApi.previsualizarEmergencia({
          titulo: form.titulo,
          sector: form.sector,
          tipo_evento: form.tipo_evento,
          nivel_alerta: form.nivel_alerta,
          tipo_geometria: form.tipo_geometria,
          centro_lat: form.centro_lat,
          centro_lon: form.centro_lon,
          radio_afectacion_metros: form.radio_afectacion_metros,
          ancho_metros: form.ancho_metros,
          alto_metros: form.alto_metros,
          radio_aviso_externo_metros: form.radio_aviso_externo_metros,
          alcance_global: form.alcance_global,
        });
        if (active) setPreview(res);
      } catch (err) {
        console.warn('Error previsualizando impacto PostGIS:', err);
      } finally {
        if (active) setPreviewLoading(false);
      }
    }, 400);

    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [
    editorMode,
    form.tipo_geometria,
    form.centro_lat,
    form.centro_lon,
    form.radio_afectacion_metros,
    form.ancho_metros,
    form.alto_metros,
    form.radio_aviso_externo_metros,
    form.tipo_evento,
    form.titulo,
    form.sector,
    form.nivel_alerta,
    form.alcance_global,
    previewNonce,
  ]);

  const nucleoRefMeters = useMemo(() => getNucleoRefMeters(form), [form]);
  const minOuterMeters = useMemo(() => Math.round(nucleoRefMeters + MIN_EXTRA_METROS), [nucleoRefMeters]);
  const margenExtraMeters = useMemo(
    () => Math.max(MIN_EXTRA_METROS, Math.round(form.radio_aviso_externo_metros - nucleoRefMeters)),
    [form.radio_aviso_externo_metros, nucleoRefMeters]
  );

  // Límites visuales nativos para Cuadrado/Rectángulo
  const squareBounds = useMemo(() => {
    const halfLat = (form.alto_metros / 2) / METERS_PER_DEG_LAT;
    const halfLon = (form.ancho_metros / 2) / getLonMetersPerDeg(form.centro_lat);
    return [
      [form.centro_lat - halfLat, form.centro_lon - halfLon],
      [form.centro_lat + halfLat, form.centro_lon + halfLon],
    ];
  }, [form.centro_lat, form.centro_lon, form.ancho_metros, form.alto_metros]);

  const outerSquareBounds = useMemo(() => {
    const halfLat = (form.alto_metros / 2 + margenExtraMeters) / METERS_PER_DEG_LAT;
    const halfLon = (form.ancho_metros / 2 + margenExtraMeters) / getLonMetersPerDeg(form.centro_lat);
    return [
      [form.centro_lat - halfLat, form.centro_lon - halfLon],
      [form.centro_lat + halfLat, form.centro_lon + halfLon],
    ];
  }, [form.centro_lat, form.centro_lon, form.ancho_metros, form.alto_metros, margenExtraMeters]);

  const resizeHandlePos = useMemo(() => {
    const lonScale = getLonMetersPerDeg(form.centro_lat);
    if (form.tipo_geometria === 'CUADRADO') {
      const halfLat = (form.alto_metros / 2) / METERS_PER_DEG_LAT;
      const halfLon = (form.ancho_metros / 2) / lonScale;
      return [form.centro_lat + halfLat, form.centro_lon + halfLon];
    }
    const dLon = form.radio_afectacion_metros / lonScale;
    return [form.centro_lat, form.centro_lon + dLon];
  }, [
    form.tipo_geometria,
    form.centro_lat,
    form.centro_lon,
    form.radio_afectacion_metros,
    form.ancho_metros,
    form.alto_metros,
  ]);

  const handleResizeDrag = useCallback(
    (e, isEnd = false) => {
      isDraggingRef.current = !isEnd;
      const pos = e.target.getLatLng();
      if (form.tipo_geometria === 'CIRCULO') {
        const dist = Math.round(
          Math.max(50, Math.min(20000, haversineMeters(form.centro_lat, form.centro_lon, pos.lat, pos.lng)))
        );
        setForm((prev) => enforceOuterRadius({ ...prev, radio_afectacion_metros: dist }));
      } else {
        const lonScale = getLonMetersPerDeg(form.centro_lat);
        const dxMeters = Math.abs(pos.lng - form.centro_lon) * lonScale;
        const dyMeters = Math.abs(pos.lat - form.centro_lat) * METERS_PER_DEG_LAT;
        let newAncho = Math.round(Math.max(100, Math.min(30000, dxMeters * 2)));
        let newAlto = Math.round(Math.max(100, Math.min(30000, dyMeters * 2)));
        if (form.cuadrado_perfecto) {
          const lado = Math.max(newAncho, newAlto);
          newAncho = lado;
          newAlto = lado;
        }
        setForm((prev) => enforceOuterRadius({ ...prev, ancho_metros: newAncho, alto_metros: newAlto }));
      }
      if (isEnd) {
        setPreviewNonce((n) => n + 1);
      }
    },
    [form.tipo_geometria, form.centro_lat, form.centro_lon, form.cuadrado_perfecto]
  );

  // Mapa rápido de clasificaciones previas cuando se está en CREATE/EDIT
  const previewIncidentMap = useMemo(() => {
    const map = {};
    (preview?.detalle_incidentes || []).forEach((item) => {
      map[String(item.id)] = item;
    });
    return map;
  }, [preview]);

  const previewFamilyMap = useMemo(() => {
    const map = {};
    (preview?.detalle_familias_directas || []).forEach((f) => {
      map[String(f.id)] = { nivel: 'ALERTA_MAXIMA', dist: 0 };
    });
    (preview?.detalle_familias_externas || []).forEach((f) => {
      map[String(f.id)] = { nivel: 'ALERTA_NARANJA', dist: f.distancia_metros };
    });
    return map;
  }, [preview]);

  const filteredZonasActivas = useMemo(() => {
    const q = zoneSearch.trim().toLowerCase();
    if (!q) return zonasActivas;
    return zonasActivas.filter((z) =>
      `${z.titulo || ''} ${z.sector || ''} ${z.tipo_evento || ''}`.toLowerCase().includes(q)
    );
  }, [zonasActivas, zoneSearch]);

  const handleVolverALista = () => {
    setEditorMode('IDLE');
    setEditingId(null);
    setPreview(null);
    if (searchParams.get('edit')) {
      setSearchParams({}, { replace: true });
    }
  };

  const handleIniciarNuevaAlerta = () => {
    setForm(INITIAL_DRAFT_FORM);
    setEditingId(null);
    setEditorMode('CREATE');
    setStatusBanner(null);
    if (searchParams.get('edit')) {
      setSearchParams({}, { replace: true });
    }
  };

  const handleSubmitZona = async (e) => {
    e.preventDefault();
    if (!canOperate) {
      alert('Se requiere rol de Administrador, Gestor u Operador COE para emitir zonas de emergencia.');
      return;
    }
    setSubmitting(true);
    setStatusBanner(null);

    const safeForm = enforceOuterRadius(form);
    const payload = {
      titulo: safeForm.titulo.trim() || `Emergencia en ${safeForm.sector}`,
      sector: safeForm.sector.trim(),
      tipo_evento: safeForm.tipo_evento,
      nivel_alerta: safeForm.nivel_alerta,
      mensaje_alerta: safeForm.mensaje_alerta.trim(),
      instrucciones_evacuacion: safeForm.instrucciones_evacuacion.trim(),
      tipo_geometria: safeForm.tipo_geometria,
      centro_lat: Number(safeForm.centro_lat),
      centro_lon: Number(safeForm.centro_lon),
      radio_afectacion_metros: Number(safeForm.radio_afectacion_metros),
      ancho_metros: Number(safeForm.ancho_metros),
      alto_metros: Number(safeForm.alto_metros),
      radio_aviso_externo_metros: Number(safeForm.radio_aviso_externo_metros),
      alcance_global: Boolean(safeForm.alcance_global),
      activa: true,
    };

    try {
      let res;
      if (editorMode === 'EDIT' && editingId) {
        res = await gisApi.actualizarZonaEmergencia(editingId, payload);
      } else {
        res = await gisApi.crearZonaEmergencia(payload);
      }
      await loadTerritorialData();
      window.dispatchEvent(new Event('coe:alerts-updated'));
      setStatusBanner({
        type: 'success',
        text: res?.mensaje || 'Zona de emergencia activada y notificaciones enviadas.',
      });
      // Volver a modo IDLE para que no quede ninguna alerta seleccionada moviéndose en el mapa
      setEditorMode('IDLE');
      setEditingId(null);
      setPreview(null);
      if (searchParams.get('edit')) {
        setSearchParams({}, { replace: true });
      }
    } catch (err) {
      setStatusBanner({
        type: 'error',
        text: 'Error guardando zona de emergencia: ' + (err.response?.data?.detail || err.message),
      });
    } finally {
      setSubmitting(false);
    }
  };

  const handleDesactivarZona = async (zona) => {
    if (!window.confirm(`¿Deseas cerrar y desactivar "${zona.titulo}"? Se restaurará el nivel original de las alarmas escaladas por esta zona.`)) {
      return;
    }
    try {
      await gisApi.actualizarZonaEmergencia(zona.id, { activa: false });
      if (String(editingId) === String(zona.id)) {
        handleVolverALista();
      }
      await loadTerritorialData();
      window.dispatchEvent(new Event('coe:alerts-updated'));
      setStatusBanner({
        type: 'success',
        text: `Zona "${zona.titulo}" cerrada. Alarmas perimetrales re-evaluadas.`,
      });
    } catch (err) {
      alert('Error cerrando zona: ' + (err.response?.data?.detail || err.message));
    }
  };

  const handleEliminarZona = async (zona) => {
    if (!window.confirm(`¿Eliminar permanentemente la zona "${zona.titulo}"?`)) {
      return;
    }
    try {
      await gisApi.eliminarZonaEmergencia(zona.id);
      if (String(editingId) === String(zona.id)) {
        handleVolverALista();
      }
      await loadTerritorialData();
      window.dispatchEvent(new Event('coe:alerts-updated'));
      setStatusBanner({
        type: 'success',
        text: `Zona "${zona.titulo}" eliminada y alarmas restauradas.`,
      });
    } catch (err) {
      alert('Error eliminando zona: ' + (err.response?.data?.detail || err.message));
    }
  };

  const formatZonaMetrosLabel = (z) => {
    const extM = Number(z.radio_aviso_externo_metros || 0);
    if (extM > 0) return `${extM} m`;
    const km = Number(z.radio_aviso_externo_km || 0.15);
    return `${Math.round(km * 1000)} m`;
  };

  const zonasVisiblesEnMapa = useMemo(() => {
    if (!showLayers.zonasGuardadas) return [];
    if (editorMode === 'EDIT' && editingId) {
      return zonasActivas.filter((z) => String(z.id) !== String(editingId));
    }
    return zonasActivas;
  }, [showLayers.zonasGuardadas, zonasActivas, editorMode, editingId]);

  return (
    <ErrorBoundary>
      <div className="h-full w-full flex flex-col lg:flex-row bg-slate-100 dark:bg-crisis-950 overflow-hidden">
        {/* =================================================================== */}
        {/* COLUMNA IZQUIERDA: LISTA DE ALERTAS (IDLE) O EDITOR (CREATE / EDIT) */}
        {/* =================================================================== */}
        <aside className="w-full lg:w-[440px] xl:w-[470px] bg-white dark:bg-crisis-900 border-b lg:border-b-0 lg:border-r border-slate-200 dark:border-crisis-700 flex flex-col h-[52vh] lg:h-full overflow-y-auto shrink-0 z-10 shadow-xl">
          {/* Cabecera */}
          <div className="p-4 border-b border-slate-200 dark:border-crisis-700 bg-gradient-to-r from-red-600/10 via-amber-500/10 to-transparent flex items-center justify-between gap-2">
            <div>
              <h2 className="text-sm sm:text-base font-black text-slate-900 dark:text-white flex items-center gap-2 uppercase tracking-wide">
                <BellRing className="w-5 h-5 text-red-600 dark:text-red-400 animate-pulse shrink-0" />
                <span>Emisor de Alertas y Perímetros</span>
              </h2>
              <p className="text-[11px] text-slate-600 dark:text-slate-400 mt-0.5">
                {editorMode === 'IDLE'
                  ? 'Explora el mapa libremente, crea una nueva alerta o selecciona una existente para editar.'
                  : editorMode === 'EDIT'
                  ? 'Editando perímetro seleccionado. Arrastra o ajusta los metros y guarda.'
                  : 'Creando nueva alerta. Ubica el área sobre barrios/casas y ajusta los metros.'}
              </p>
            </div>
            {editorMode !== 'IDLE' && (
              <button
                type="button"
                onClick={handleVolverALista}
                className="px-2.5 py-1.5 rounded-lg bg-slate-200 hover:bg-slate-300 dark:bg-crisis-800 dark:hover:bg-crisis-700 text-xs font-bold text-slate-800 dark:text-slate-200 flex items-center gap-1 shrink-0"
              >
                <ArrowLeft className="w-3.5 h-3.5" />
                <span>Volver</span>
              </button>
            )}
          </div>

          {statusBanner && (
            <div
              className={`mx-4 mt-3 p-3 rounded-xl border text-xs font-bold flex items-start gap-2 ${
                statusBanner.type === 'success'
                  ? 'bg-emerald-50 border-emerald-300 text-emerald-900 dark:bg-emerald-500/15 dark:border-emerald-500/40 dark:text-emerald-300'
                  : 'bg-red-50 border-red-300 text-red-900 dark:bg-red-500/15 dark:border-red-500/40 dark:text-red-300'
              }`}
            >
              <CheckCircle2 className="w-4 h-4 shrink-0 mt-0.5" />
              <span>{statusBanner.text}</span>
            </div>
          )}

          {/* MODO IDLE: BOTÓN CREAR ARRIBA + LISTA DE ALERTAS ACTIVAS */}
          {editorMode === 'IDLE' ? (
            <div className="p-4 space-y-4 text-xs flex-1">
              <button
                type="button"
                onClick={handleIniciarNuevaAlerta}
                disabled={!canOperate}
                className="w-full py-3 px-4 rounded-xl bg-gradient-to-r from-red-600 to-rose-600 hover:from-red-500 hover:to-rose-500 text-white font-black text-xs uppercase tracking-wider shadow-lg shadow-red-600/25 flex items-center justify-center gap-2 transition active:scale-95 disabled:opacity-50"
              >
                <Plus className="w-4 h-4" />
                <span>Crear Nueva Alerta / Perímetro</span>
              </button>

              <div className="bg-sky-50 dark:bg-sky-950/30 border border-sky-200 dark:border-sky-800/60 rounded-xl p-2.5 text-[11px] text-sky-900 dark:text-sky-200 font-medium">
                Ninguna alerta está seleccionada. Puedes moverte por el mapa sin alterar perímetros; para modificar una zona existente pulsa <strong>Editar</strong> en la lista o sobre su polígono en el mapa.
              </div>

              <div className="space-y-2.5">
                <div className="flex items-center justify-between border-t border-slate-200 dark:border-crisis-700 pt-3">
                  <span className="text-[11px] font-black uppercase tracking-wider text-slate-700 dark:text-slate-300">
                    Alertas / Zonas Activas ({zonasActivas.length})
                  </span>
                  <button
                    type="button"
                    onClick={loadTerritorialData}
                    className="text-[11px] font-bold text-sky-600 dark:text-sky-400 hover:underline flex items-center gap-1"
                  >
                    <RefreshCw className="w-3 h-3" /> Actualizar
                  </button>
                </div>

                {zonasActivas.length > 2 && (
                  <div className="relative">
                    <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-2.5" />
                    <input
                      type="text"
                      value={zoneSearch}
                      onChange={(e) => setZoneSearch(e.target.value)}
                      placeholder="Buscar alerta por sector, título o evento..."
                      className="w-full pl-8 pr-3 py-1.5 rounded-lg bg-slate-50 dark:bg-crisis-800 border border-slate-300 dark:border-crisis-700 text-xs text-slate-900 dark:text-white"
                    />
                  </div>
                )}

                {filteredZonasActivas.length === 0 ? (
                  <p className="text-xs text-slate-500 dark:text-slate-400 italic py-4 text-center">
                    {zonasActivas.length === 0
                      ? 'No hay perímetros de emergencia activos en este momento.'
                      : 'No se encontraron alertas con ese filtro.'}
                  </p>
                ) : (
                  <div className="space-y-2">
                    {filteredZonasActivas.map((z) => (
                      <div
                        key={z.id}
                        className="p-3 rounded-xl border bg-slate-50 dark:bg-crisis-800/80 border-slate-200 dark:border-crisis-700 space-y-2"
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div>
                            <span className="font-black text-slate-900 dark:text-white block">{z.titulo}</span>
                            <span className="text-[10px] text-slate-600 dark:text-slate-400">
                              {z.tipo_geometria} •{' '}
                              {z.tipo_geometria === 'CIRCULO'
                                ? `${Math.round(z.radio_afectacion_metros)} m`
                                : `${Math.round(z.ancho_metros)}x${Math.round(z.alto_metros)} m`}{' '}
                              • Externo {formatZonaMetrosLabel(z)}
                            </span>
                          </div>
                          <span className="px-1.5 py-0.5 rounded bg-red-600 text-white text-[9px] font-black shrink-0">
                            {z.nivel_alerta}
                          </span>
                        </div>

                        <div className="flex items-center gap-2 text-[10px] text-slate-600 dark:text-slate-300">
                          <span>👥 {z.personas_zona_directa} pers. núcleo</span>
                          <span>•</span>
                          <span>🚨 {z.incidentes_alerta_maxima} Máxima / {z.incidentes_alerta_naranja} Naranja</span>
                        </div>

                        <div className="flex items-center gap-1.5 pt-1">
                          <button
                            type="button"
                            onClick={() =>
                              setTargetFly({
                                lat: Number(z.centro_lat || 0.9681),
                                lon: Number(z.centro_lon || -79.6582),
                                zoom: 14,
                                ts: Date.now(),
                              })
                            }
                            className="py-1 px-2 rounded-lg bg-slate-200 hover:bg-slate-300 dark:bg-crisis-700 dark:hover:bg-crisis-600 text-slate-800 dark:text-white font-bold text-[10px] flex items-center gap-1"
                            title="Centrar en el mapa sin editar"
                          >
                            <Crosshair className="w-3 h-3" /> Enfocar
                          </button>
                          <button
                            type="button"
                            onClick={() => cargarZonaEnEditor(z)}
                            className="flex-1 py-1 px-2 rounded-lg bg-sky-600 hover:bg-sky-500 text-white font-bold text-[10px] flex items-center justify-center gap-1"
                          >
                            <Edit3 className="w-3 h-3" /> Editar Tamaño
                          </button>
                          <button
                            type="button"
                            onClick={() => handleDesactivarZona(z)}
                            className="py-1 px-2 rounded-lg bg-amber-500 hover:bg-amber-400 text-slate-950 font-bold text-[10px] flex items-center gap-1"
                            title="Cerrar emergencia y restaurar alarmas"
                          >
                            <XCircle className="w-3 h-3" /> Cerrar
                          </button>
                          <button
                            type="button"
                            onClick={() => handleEliminarZona(z)}
                            className="p-1 rounded-lg bg-red-100 hover:bg-red-200 dark:bg-red-500/20 dark:hover:bg-red-500/30 text-red-700 dark:text-red-300"
                            title="Eliminar permanentemente"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          ) : (
            /* MODO CREATE O EDIT: FORMULARIO COMPLETO DE DIBUJO Y EMISIÓN */
            <form onSubmit={handleSubmitZona} className="p-4 space-y-4 text-xs">
              {/* 1. Selector de Forma Geométrica + Presets rápidos */}
              <div className="bg-slate-50 dark:bg-crisis-800/70 p-3 rounded-xl border border-slate-200 dark:border-crisis-700 space-y-3">
                <div className="flex items-center justify-between">
                  <span className="font-extrabold uppercase tracking-wider text-[11px] text-slate-700 dark:text-slate-300 flex items-center gap-1.5">
                    <Sliders className="w-3.5 h-3.5 text-red-500" />
                    1. Geometría sobre el Mapa
                  </span>
                  <label className="flex items-center gap-1.5 text-[11px] font-semibold text-sky-700 dark:text-sky-300 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={clickToPlace}
                      onChange={(e) => setClickToPlace(e.target.checked)}
                      className="rounded text-sky-600"
                    />
                    <span>Clic en mapa mueve centro</span>
                  </label>
                </div>

                <div className="grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={() => setForm((p) => enforceOuterRadius({ ...p, tipo_geometria: 'CIRCULO' }))}
                    className={`py-2 px-3 rounded-xl border font-bold flex items-center justify-center gap-2 transition ${
                      form.tipo_geometria === 'CIRCULO'
                        ? 'bg-red-600 text-white border-red-600 shadow-md ring-2 ring-red-400/40'
                        : 'bg-white dark:bg-crisis-900 text-slate-700 dark:text-slate-300 border-slate-300 dark:border-crisis-600'
                    }`}
                  >
                    <CircleIcon className="w-4 h-4" />
                    <span>Círculo</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setForm((p) => enforceOuterRadius({ ...p, tipo_geometria: 'CUADRADO' }))}
                    className={`py-2 px-3 rounded-xl border font-bold flex items-center justify-center gap-2 transition ${
                      form.tipo_geometria === 'CUADRADO'
                        ? 'bg-red-600 text-white border-red-600 shadow-md ring-2 ring-red-400/40'
                        : 'bg-white dark:bg-crisis-900 text-slate-700 dark:text-slate-300 border-slate-300 dark:border-crisis-600'
                    }`}
                  >
                    <Square className="w-4 h-4" />
                    <span>Cuadrado / Área</span>
                  </button>
                </div>

                {/* Sectores rápidos */}
                <div>
                  <span className="block text-[10px] font-bold uppercase text-slate-500 dark:text-slate-400 mb-1">
                    Centrar rápido en sector de Esmeraldas:
                  </span>
                  <div className="flex flex-wrap gap-1">
                    {SECTOR_PRESETS.map((s) => (
                      <button
                        key={s.nombre}
                        type="button"
                        onClick={() => {
                          setForm((p) =>
                            enforceOuterRadius({
                              ...p,
                              sector: s.nombre,
                              titulo: editorMode === 'EDIT' ? p.titulo : `Inundación en ${s.nombre}`,
                              centro_lat: s.lat,
                              centro_lon: s.lon,
                              radio_afectacion_metros: s.radio,
                            })
                          );
                          setTargetFly({ lat: s.lat, lon: s.lon, zoom: 14, ts: Date.now() });
                        }}
                        className="px-2 py-1 rounded-lg bg-white dark:bg-crisis-900 border border-slate-300 dark:border-crisis-600 hover:border-sky-500 text-[10px] font-bold text-slate-700 dark:text-slate-300 transition"
                      >
                        {s.nombre.split('/')[0].trim()}
                      </button>
                    ))}
                  </div>
                </div>

                {/* Controles de tamaño exacto */}
                {form.tipo_geometria === 'CIRCULO' ? (
                  <div className="space-y-1">
                    <div className="flex justify-between items-center font-bold text-slate-800 dark:text-slate-200">
                      <span>Radio del Núcleo Afectado:</span>
                      <span className="text-red-600 dark:text-red-400 font-mono">
                        {form.radio_afectacion_metros} m ({(form.radio_afectacion_metros / 1000).toFixed(2)} km)
                      </span>
                    </div>
                    <input
                      type="range"
                      min="100"
                      max="5000"
                      step="50"
                      value={form.radio_afectacion_metros}
                      onChange={(e) => {
                        const val = Number(e.target.value);
                        setForm((p) => enforceOuterRadius({ ...p, radio_afectacion_metros: val }));
                      }}
                      className="w-full accent-red-600 cursor-pointer"
                    />
                  </div>
                ) : (
                  <div className="space-y-2">
                    <label className="flex items-center gap-1.5 text-[11px] font-semibold text-slate-700 dark:text-slate-300">
                      <input
                        type="checkbox"
                        checked={form.cuadrado_perfecto}
                        onChange={(e) => {
                          const checked = e.target.checked;
                          setForm((p) =>
                            enforceOuterRadius({
                              ...p,
                              cuadrado_perfecto: checked,
                              alto_metros: checked ? p.ancho_metros : p.alto_metros,
                            })
                          );
                        }}
                        className="rounded text-red-600"
                      />
                      <span>Mantener cuadrado perfecto (Ancho = Alto)</span>
                    </label>
                    <div>
                      <div className="flex justify-between font-bold text-slate-800 dark:text-slate-200">
                        <span>Ancho (Este-Oeste):</span>
                        <span className="text-red-600 dark:text-red-400 font-mono">{form.ancho_metros} m</span>
                      </div>
                      <input
                        type="range"
                        min="100"
                        max="6000"
                        step="50"
                        value={form.ancho_metros}
                        onChange={(e) => {
                          const val = Number(e.target.value);
                          setForm((p) =>
                            enforceOuterRadius({
                              ...p,
                              ancho_metros: val,
                              alto_metros: p.cuadrado_perfecto ? val : p.alto_metros,
                            })
                          );
                        }}
                        className="w-full accent-red-600 cursor-pointer"
                      />
                    </div>
                    {!form.cuadrado_perfecto && (
                      <div>
                        <div className="flex justify-between font-bold text-slate-800 dark:text-slate-200">
                          <span>Alto (Norte-Sur):</span>
                          <span className="text-red-600 dark:text-red-400 font-mono">{form.alto_metros} m</span>
                        </div>
                        <input
                          type="range"
                          min="100"
                          max="6000"
                          step="50"
                          value={form.alto_metros}
                          onChange={(e) => {
                            const val = Number(e.target.value);
                            setForm((p) => enforceOuterRadius({ ...p, alto_metros: val }));
                          }}
                          className="w-full accent-red-600 cursor-pointer"
                        />
                      </div>
                    )}
                  </div>
                )}

                {/* Rango perimetral externo EN METROS (siempre mínimo +150 m del núcleo) */}
                <div className="pt-2 border-t border-slate-200 dark:border-crisis-700 space-y-1.5">
                  <div className="flex justify-between items-center font-bold text-slate-800 dark:text-slate-200">
                    <span>Radio Aviso Externo (Naranja):</span>
                    <span className="text-orange-600 dark:text-orange-400 font-mono">
                      {form.radio_aviso_externo_metros} m (+{margenExtraMeters} m)
                    </span>
                  </div>
                  <div className="grid grid-cols-4 gap-1.5">
                    {[
                      { label: `Mín (${minOuterMeters}m)`, val: minOuterMeters },
                      { label: '1000 m', val: 1000 },
                      { label: '3000 m', val: 3000 },
                      { label: '5000 m', val: 5000 },
                    ].map((opt) => {
                      const targetVal = Math.max(minOuterMeters, opt.val);
                      const isSelected = Number(form.radio_aviso_externo_metros) === targetVal;
                      return (
                        <button
                          key={opt.label}
                          type="button"
                          onClick={() =>
                            setForm((p) => enforceOuterRadius({ ...p, radio_aviso_externo_metros: targetVal }))
                          }
                          className={`py-1 px-1 rounded-lg border font-bold text-[10px] transition ${
                            isSelected
                              ? 'bg-orange-500 text-white border-orange-600 shadow'
                              : 'bg-white dark:bg-crisis-900 text-slate-700 dark:text-slate-300 border-slate-300 dark:border-crisis-600'
                          }`}
                        >
                          {opt.label}
                        </button>
                      );
                    })}
                  </div>
                  <input
                    type="range"
                    min={minOuterMeters}
                    max={Math.max(6000, minOuterMeters + 5000)}
                    step="50"
                    value={form.radio_aviso_externo_metros}
                    onChange={(e) => {
                      const val = Number(e.target.value);
                      setForm((p) => enforceOuterRadius({ ...p, radio_aviso_externo_metros: val }));
                    }}
                    className="w-full accent-orange-500 cursor-pointer"
                  />
                  <p className="text-[10px] text-orange-700 dark:text-orange-300 font-semibold">
                    Regla COE: el radio naranja siempre es al menos +150 m mayor que el núcleo ({Math.round(nucleoRefMeters)} m → mín. {minOuterMeters} m).
                  </p>
                </div>

                <div className="text-[10px] font-mono text-slate-500 dark:text-slate-400 flex items-center justify-between">
                  <span>
                    Centro: {Number(form.centro_lat).toFixed(5)}, {Number(form.centro_lon).toFixed(5)}
                  </span>
                  <span className="text-sky-600 dark:text-sky-400 font-bold">Arrastra ● o ↔ en el mapa</span>
                </div>
              </div>

              {/* 2. Panel de Impacto PostGIS en Tiempo Real */}
              <div className="bg-slate-900 text-white rounded-xl p-3 border border-slate-700 space-y-2.5 shadow-lg">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-black uppercase tracking-wider text-sky-400 flex items-center gap-1.5">
                    <Radio className="w-3.5 h-3.5 animate-pulse" />
                    <span>2. Análisis Espacial PostGIS en Vivo</span>
                  </span>
                  {previewLoading && <RefreshCw className="w-3.5 h-3.5 animate-spin text-sky-400" />}
                </div>

                <div className="grid grid-cols-2 gap-2 text-[11px]">
                  <div className="bg-red-950/60 border border-red-500/40 rounded-lg p-2">
                    <span className="block text-[10px] text-red-300 font-bold uppercase">
                      🔴 Núcleo (Alerta Máxima)
                    </span>
                    <div className="mt-1 font-black text-sm">
                      {preview?.personas_zona_directa ?? 0} pers.{' '}
                      <span className="text-xs font-semibold text-red-200">
                        ({preview?.familias_zona_directa ?? 0} fam.)
                      </span>
                    </div>
                    {(preview?.ninos_zona_directa > 0 ||
                      preview?.adultos_mayores_zona_directa > 0 ||
                      preview?.discapacitados_zona_directa > 0) && (
                      <span className="block text-[10px] text-red-200 mt-0.5">
                        {preview.ninos_zona_directa} niños • {preview.adultos_mayores_zona_directa} adultos M. •{' '}
                        {preview.discapacitados_zona_directa} disc.
                      </span>
                    )}
                  </div>

                  <div className="bg-orange-950/50 border border-orange-500/40 rounded-lg p-2">
                    <span className="block text-[10px] text-orange-300 font-bold uppercase">
                      🟠 Rango ({form.radio_aviso_externo_metros} m)
                    </span>
                    <div className="mt-1 font-black text-sm">
                      {preview?.personas_rango_externo ?? 0} pers.{' '}
                      <span className="text-xs font-semibold text-orange-200">
                        ({preview?.familias_rango_externo ?? 0} fam.)
                      </span>
                    </div>
                    <span className="block text-[10px] text-orange-200 mt-0.5">
                      +{margenExtraMeters} m fuera del núcleo
                    </span>
                  </div>
                </div>

                {/* Clasificación de Alarmas / Incidentes */}
                <div className="bg-slate-800/80 border border-slate-700 rounded-lg p-2 space-y-1.5">
                  <span className="block text-[10px] font-bold uppercase text-slate-300">
                    Escalamiento Automático de Alarmas Activas:
                  </span>
                  <div className="grid grid-cols-3 gap-1.5 text-center text-[10px]">
                    <div className="bg-red-500/20 border border-red-500/40 rounded p-1">
                      <strong className="block text-sm font-black text-red-300">
                        {preview?.incidentes_alerta_maxima_nucleo ?? 0}
                      </strong>
                      <span className="text-red-200">Máxima (Núcleo)</span>
                    </div>
                    <div className="bg-rose-500/20 border border-rose-500/40 rounded p-1">
                      <strong className="block text-sm font-black text-rose-300">
                        {preview?.incidentes_alerta_maxima_correlacionados ?? 0}
                      </strong>
                      <span className="text-rose-200">Máxima (Rango+Inund.)</span>
                    </div>
                    <div className="bg-orange-500/20 border border-orange-500/40 rounded p-1">
                      <strong className="block text-sm font-black text-orange-300">
                        {preview?.incidentes_alerta_naranja ?? 0}
                      </strong>
                      <span className="text-orange-200">Naranja (Rango)</span>
                    </div>
                  </div>

                  {preview?.detalle_incidentes?.length > 0 && (
                    <div className="max-h-28 overflow-y-auto space-y-1 pt-1 border-t border-slate-700/70">
                      {preview.detalle_incidentes.map((inc) => (
                        <div
                          key={inc.id}
                          className="text-[10px] flex items-start justify-between gap-1.5 bg-slate-900/70 px-2 py-1 rounded"
                        >
                          <div className="min-w-0">
                            <span className="font-bold text-white">{inc.tipo_evento}</span>
                            <p className="text-slate-400 truncate">{inc.motivo}</p>
                          </div>
                          <span
                            className={`px-1.5 py-0.5 rounded font-black shrink-0 ${
                              inc.clasificacion_resultante === 'ALERTA_MAXIMA'
                                ? 'bg-red-600 text-white'
                                : 'bg-orange-500 text-white'
                            }`}
                          >
                            {inc.clasificacion_resultante === 'ALERTA_MAXIMA' ? 'MÁXIMA' : 'NARANJA'}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>

              {/* 3. Formulario del Emisor de Alerta Oficial */}
              <div className="bg-slate-50 dark:bg-crisis-800/70 p-3 rounded-xl border border-slate-200 dark:border-crisis-700 space-y-2.5">
                <span className="font-extrabold uppercase tracking-wider text-[11px] text-slate-700 dark:text-slate-300 flex items-center gap-1.5">
                  <ShieldAlert className="w-3.5 h-3.5 text-red-500" />
                  3. Datos del Aviso Oficial de Emergencia
                </span>

                <div>
                  <label className="font-bold text-slate-700 dark:text-slate-300">Sector / Barrio Afectado</label>
                  <input
                    type="text"
                    required
                    value={form.sector}
                    onChange={(e) =>
                      setForm((p) => ({
                        ...p,
                        sector: e.target.value,
                        titulo: editorMode === 'EDIT' ? p.titulo : `Emergencia en ${e.target.value}`,
                      }))
                    }
                    className="w-full mt-1 bg-white dark:bg-crisis-900 border border-slate-300 dark:border-crisis-600 rounded-lg px-2.5 py-1.5 text-slate-900 dark:text-white"
                  />
                </div>

                <div>
                  <label className="font-bold text-slate-700 dark:text-slate-300">Título de la Alerta</label>
                  <input
                    type="text"
                    required
                    value={form.titulo}
                    onChange={(e) => setForm((p) => ({ ...p, titulo: e.target.value }))}
                    className="w-full mt-1 bg-white dark:bg-crisis-900 border border-slate-300 dark:border-crisis-600 rounded-lg px-2.5 py-1.5 text-slate-900 dark:text-white"
                  />
                </div>

                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="font-bold text-slate-700 dark:text-slate-300">Nivel de Alerta</label>
                    <select
                      value={form.nivel_alerta}
                      onChange={(e) => setForm((p) => ({ ...p, nivel_alerta: e.target.value }))}
                      className="w-full mt-1 bg-white dark:bg-crisis-900 border border-slate-300 dark:border-crisis-600 rounded-lg px-2 py-1.5 text-slate-900 dark:text-white"
                    >
                      <option value="ROJA">🔴 ALERTA ROJA (Evacuación)</option>
                      <option value="NARANJA">🟠 ALERTA NARANJA (Preparación)</option>
                      <option value="AMARILLA">🟡 ALERTA AMARILLA (Monitoreo)</option>
                    </select>
                  </div>
                  <div>
                    <label className="font-bold text-slate-700 dark:text-slate-300">Tipo de Amenaza</label>
                    <select
                      value={form.tipo_evento}
                      onChange={(e) => setForm((p) => ({ ...p, tipo_evento: e.target.value }))}
                      className="w-full mt-1 bg-white dark:bg-crisis-900 border border-slate-300 dark:border-crisis-600 rounded-lg px-2 py-1.5 text-slate-900 dark:text-white"
                    >
                      <option value="INUNDACION">Inundación / Aniegos</option>
                      <option value="DESBORDE_INMINENTE">Desborde Fluvial Río Teaone</option>
                      <option value="LLUVIA_TORRENCIAL">Precipitación Crítica &gt;100mm</option>
                      <option value="DESLIZAMIENTO_MASIVO">Deslizamiento de Talud</option>
                      <option value="COLAPSO_ESTRUCTURAL">Colapso Estructural</option>
                    </select>
                  </div>
                </div>

                <div>
                  <label className="font-bold text-slate-700 dark:text-slate-300">Mensaje Oficial a la Población</label>
                  <textarea
                    rows="2"
                    required
                    value={form.mensaje_alerta}
                    onChange={(e) => setForm((p) => ({ ...p, mensaje_alerta: e.target.value }))}
                    className="w-full mt-1 bg-white dark:bg-crisis-900 border border-slate-300 dark:border-crisis-600 rounded-lg px-2.5 py-1.5 text-slate-900 dark:text-white"
                  />
                </div>

                <div>
                  <label className="font-bold text-slate-700 dark:text-slate-300">
                    Instrucciones de Evacuación / Albergue Asignado
                  </label>
                  <textarea
                    rows="2"
                    value={form.instrucciones_evacuacion}
                    onChange={(e) => setForm((p) => ({ ...p, instrucciones_evacuacion: e.target.value }))}
                    className="w-full mt-1 bg-white dark:bg-crisis-900 border border-slate-300 dark:border-crisis-600 rounded-lg px-2.5 py-1.5 text-slate-900 dark:text-white"
                  />
                </div>

                <label className="flex items-start gap-2 p-2.5 rounded-lg bg-red-50 dark:bg-red-950/30 border border-red-200 dark:border-red-800/60 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={form.alcance_global}
                    onChange={(e) => setForm((p) => ({ ...p, alcance_global: e.target.checked }))}
                    className="mt-0.5 rounded text-red-600"
                  />
                  <span className="text-[11px] font-bold text-red-900 dark:text-red-200">
                    📢 Enviar aviso de emergencia general a TODOS los usuarios conectados en Esmeraldas (además de la alerta perimetral).
                  </span>
                </label>

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={handleVolverALista}
                    className="px-3 py-2.5 rounded-xl bg-slate-200 hover:bg-slate-300 dark:bg-crisis-700 dark:hover:bg-crisis-600 text-slate-800 dark:text-slate-200 font-bold text-xs"
                  >
                    Cancelar
                  </button>
                  <button
                    type="submit"
                    disabled={submitting || !canOperate}
                    className="flex-1 py-2.5 px-4 rounded-xl bg-gradient-to-r from-red-600 to-rose-600 hover:from-red-500 hover:to-rose-500 text-white font-black text-xs uppercase tracking-wider shadow-lg shadow-red-600/30 flex items-center justify-center gap-2 transition active:scale-95 disabled:opacity-50"
                  >
                    <Send className="w-4 h-4" />
                    <span>
                      {submitting
                        ? 'Procesando en PostGIS...'
                        : editorMode === 'EDIT'
                        ? 'Guardar Cambios y Volver'
                        : 'Transmitir Alerta y Activar'}
                    </span>
                  </button>
                </div>
              </div>
            </form>
          )}
        </aside>

        {/* =================================================================== */}
        {/* COLUMNA DERECHA: MAPA LEAFLET INTERACTIVO PARA DIBUJAR Y VER PUNTOS */}
        {/* =================================================================== */}
        <div className="flex-1 relative h-[48vh] lg:h-full">
          {/* Barra flotante de controles de mapa y capas */}
          <div className="absolute top-3 left-14 right-3 z-[1000] flex flex-wrap items-center justify-between gap-2 pointer-events-none">
            <div className="pointer-events-auto flex flex-wrap items-center gap-1.5 bg-white/95 dark:bg-crisis-900/95 backdrop-blur-md px-2.5 py-1.5 rounded-xl border border-slate-300 dark:border-crisis-700 shadow-lg text-[11px]">
              <label className="flex items-center gap-1 font-bold text-slate-800 dark:text-slate-200 cursor-pointer px-1.5">
                <input
                  type="checkbox"
                  checked={showLayers.censo}
                  onChange={(e) => setShowLayers((p) => ({ ...p, censo: e.target.checked }))}
                  className="rounded text-sky-600"
                />
                <span>Viviendas Censadas ({familiasCensadas.length})</span>
              </label>
              <label className="flex items-center gap-1 font-bold text-slate-800 dark:text-slate-200 cursor-pointer px-1.5">
                <input
                  type="checkbox"
                  checked={showLayers.incidentes}
                  onChange={(e) => setShowLayers((p) => ({ ...p, incidentes: e.target.checked }))}
                  className="rounded text-red-600"
                />
                <span>Alarmas / Incidentes ({incidentesActivos.length})</span>
              </label>
              <label className="flex items-center gap-1 font-bold text-slate-800 dark:text-slate-200 cursor-pointer px-1.5">
                <input
                  type="checkbox"
                  checked={showLayers.zonasGuardadas}
                  onChange={(e) => setShowLayers((p) => ({ ...p, zonasGuardadas: e.target.checked }))}
                  className="rounded text-orange-600"
                />
                <span>Zonas Activas ({zonasActivas.length})</span>
              </label>
              <label className="flex items-center gap-1 font-bold text-slate-800 dark:text-slate-200 cursor-pointer px-1.5">
                <input
                  type="checkbox"
                  checked={showLayers.albergues}
                  onChange={(e) => setShowLayers((p) => ({ ...p, albergues: e.target.checked }))}
                  className="rounded text-emerald-600"
                />
                <span>Albergues</span>
              </label>
            </div>

            <div className="pointer-events-auto flex items-center gap-1.5 bg-white/95 dark:bg-crisis-900/95 backdrop-blur-md p-1 rounded-xl border border-slate-300 dark:border-crisis-700 shadow-lg text-[11px]">
              {[
                { id: 'sat', label: 'Satelital' },
                { id: 'calles', label: 'Calles' },
                { id: 'osm', label: 'OSM' },
              ].map((m) => (
                <button
                  key={m.id}
                  type="button"
                  onClick={() => setBaseMap(m.id)}
                  className={`px-2.5 py-1 rounded-lg font-bold transition ${
                    baseMap === m.id
                      ? 'bg-sky-600 text-white'
                      : 'text-slate-700 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-crisis-800'
                  }`}
                >
                  {m.label}
                </button>
              ))}
              <button
                type="button"
                onClick={() => navigate('/sala-crisis')}
                className="px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-bold flex items-center gap-1"
              >
                <Eye className="w-3.5 h-3.5" />
                <span>Ver Sala de Crisis</span>
              </button>
            </div>
          </div>

          <MapContainer
            center={ESMERALDAS_CENTER}
            zoom={13}
            minZoom={5}
            maxZoom={19}
            className="w-full h-full"
          >
            <MapInteractionHandler
              targetFly={targetFly}
              onMapClick={(lat, lon) => {
                if (editorMode !== 'IDLE' && clickToPlace) {
                  setForm((p) => ({
                    ...p,
                    centro_lat: Number(lat.toFixed(5)),
                    centro_lon: Number(lon.toFixed(5)),
                  }));
                }
              }}
            />

            {baseMap === 'sat' && (
              <TileLayer
                attribution="&copy; Esri, Maxar"
                url="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
                maxZoom={19}
              />
            )}
            {baseMap === 'calles' && (
              <TileLayer
                attribution="&copy; Esri, TomTom"
                url="https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}"
                maxZoom={19}
              />
            )}
            {baseMap === 'osm' && (
              <TileLayer
                attribution="&copy; OpenStreetMap"
                url="https://{s}.tile.openstreetmap.fr/osmfr/{z}/{x}/{y}.png"
                subdomains={['a', 'b', 'c']}
                maxZoom={19}
              />
            )}

            {/* Zonas activas guardadas en BD (clic en popup permite editarla) */}
            {zonasVisiblesEnMapa.map((z) => (
              <React.Fragment key={`active-zone-${z.id}`}>
                {z.geometria_aviso_externo_geojson && (
                  <GeoJSON
                    key={`ext-${z.id}-${z.radio_aviso_externo_km}-${z.fecha_actualizacion}`}
                    data={{
                      type: 'Feature',
                      geometry: z.geometria_aviso_externo_geojson,
                      properties: z,
                    }}
                    style={{
                      color: '#f97316',
                      weight: 2,
                      dashArray: '6, 6',
                      fillColor: '#f97316',
                      fillOpacity: 0.1,
                    }}
                  />
                )}
                {z.geometria_afectacion_geojson && (
                  <GeoJSON
                    key={`nuc-${z.id}-${z.radio_afectacion_metros}-${z.ancho_metros}-${z.fecha_actualizacion}`}
                    data={{
                      type: 'Feature',
                      geometry: z.geometria_afectacion_geojson,
                      properties: z,
                    }}
                    style={{
                      color: '#dc2626',
                      weight: 2.5,
                      fillColor: '#dc2626',
                      fillOpacity: 0.3,
                    }}
                  >
                    <Popup>
                      <div className="text-xs space-y-1.5 min-w-[210px]">
                        <span className="font-black text-red-600 uppercase text-[10px]">
                          🚨 {z.nivel_alerta} • {z.tipo_geometria}
                        </span>
                        <p className="font-extrabold text-slate-900">{z.titulo}</p>
                        <p className="text-slate-600 text-[11px]">
                          Externo: {formatZonaMetrosLabel(z)} • {z.personas_zona_directa} pers. núcleo
                        </p>
                        <button
                          type="button"
                          onClick={() => cargarZonaEnEditor(z)}
                          className="w-full py-1.5 px-2 bg-sky-600 hover:bg-sky-500 text-white rounded-lg font-bold text-[11px]"
                        >
                          ✏️ Seleccionar para Editar
                        </button>
                      </div>
                    </Popup>
                  </GeoJSON>
                )}
              </React.Fragment>
            ))}

            {/* Overlays editables: SOLO cuando editorMode es CREATE o EDIT */}
            {editorMode !== 'IDLE' && (
              <>
                {form.tipo_geometria === 'CIRCULO' ? (
                  <Circle
                    center={[form.centro_lat, form.centro_lon]}
                    radius={form.radio_aviso_externo_metros}
                    pathOptions={{
                      color: '#f97316',
                      weight: 2.5,
                      dashArray: '8, 6',
                      fillColor: '#fb923c',
                      fillOpacity: 0.12,
                    }}
                  />
                ) : (
                  <Rectangle
                    bounds={outerSquareBounds}
                    pathOptions={{
                      color: '#f97316',
                      weight: 2.5,
                      dashArray: '8, 6',
                      fillColor: '#fb923c',
                      fillOpacity: 0.12,
                    }}
                  />
                )}

                {form.tipo_geometria === 'CIRCULO' ? (
                  <Circle
                    center={[form.centro_lat, form.centro_lon]}
                    radius={form.radio_afectacion_metros}
                    pathOptions={{
                      color: '#dc2626',
                      weight: 3,
                      fillColor: '#ef4444',
                      fillOpacity: 0.35,
                    }}
                  />
                ) : (
                  <Rectangle
                    bounds={squareBounds}
                    pathOptions={{
                      color: '#dc2626',
                      weight: 3,
                      fillColor: '#ef4444',
                      fillOpacity: 0.35,
                    }}
                  />
                )}

                <Marker
                  position={[form.centro_lat, form.centro_lon]}
                  icon={createCenterDragIcon()}
                  draggable={true}
                  eventHandlers={{
                    dragstart: () => {
                      isDraggingRef.current = true;
                    },
                    dragend: (e) => {
                      isDraggingRef.current = false;
                      const pos = e.target.getLatLng();
                      setForm((p) => ({
                        ...p,
                        centro_lat: Number(pos.lat.toFixed(5)),
                        centro_lon: Number(pos.lng.toFixed(5)),
                      }));
                      setPreviewNonce((n) => n + 1);
                    },
                  }}
                >
                  <Popup>
                    <div className="text-xs font-bold">
                      Centro de Emergencia ({form.centro_lat.toFixed(5)}, {form.centro_lon.toFixed(5)})
                      <br />
                      <span className="font-normal text-slate-600">Arrastra para mover sobre otro barrio</span>
                    </div>
                  </Popup>
                </Marker>

                <Marker
                  position={resizeHandlePos}
                  icon={createResizeHandleIcon(
                    form.tipo_geometria === 'CIRCULO'
                      ? `↔ ${form.radio_afectacion_metros}m`
                      : `↔ ${form.ancho_metros}x${form.alto_metros}m`
                  )}
                  draggable={true}
                  eventHandlers={{
                    dragstart: () => {
                      isDraggingRef.current = true;
                    },
                    drag: (e) => handleResizeDrag(e, false),
                    dragend: (e) => handleResizeDrag(e, true),
                  }}
                />
              </>
            )}

            {/* Viviendas / Familias Censadas en el mapa */}
            {showLayers.censo &&
              familiasCensadas.map((fam) => {
                const prevFam = editorMode !== 'IDLE' ? previewFamilyMap[String(fam.id)] : null;
                const estado = prevFam?.nivel || fam.estado_riesgo || 'NORMAL';
                const color =
                  estado === 'ALERTA_MAXIMA'
                    ? '#dc2626'
                    : estado === 'ALERTA_NARANJA'
                    ? '#f97316'
                    : '#0ea5e9';

                return (
                  <CircleMarker
                    key={`censo-${fam.id}`}
                    center={[fam.latitud, fam.longitud]}
                    radius={estado === 'NORMAL' ? 6 : 8}
                    pathOptions={{
                      color: '#ffffff',
                      weight: 2,
                      fillColor: color,
                      fillOpacity: 0.95,
                    }}
                  >
                    <Popup>
                      <div className="text-xs space-y-1 min-w-[190px]">
                        <div className="flex items-center justify-between gap-2">
                          <strong className="text-slate-900">{fam.jefe_familia_nombre}</strong>
                          <span
                            className={`px-1.5 py-0.5 rounded text-[9px] font-black text-white ${
                              estado === 'ALERTA_MAXIMA'
                                ? 'bg-red-600'
                                : estado === 'ALERTA_NARANJA'
                                ? 'bg-orange-500'
                                : 'bg-sky-600'
                            }`}
                          >
                            {estado}
                          </span>
                        </div>
                        <p className="text-slate-600">{fam.barrio_sector || 'Esmeraldas'}</p>
                        <p className="text-slate-700 font-semibold">
                          Integrantes: {fam.numero_integrantes} (Niños: {fam.ninos_menores_5}, Adultos M.:{' '}
                          {fam.adultos_mayores})
                        </p>
                      </div>
                    </Popup>
                  </CircleMarker>
                );
              })}

            {/* Incidentes / Alarmas activas en el mapa */}
            {showLayers.incidentes &&
              incidentesActivos.map((feat, idx) => {
                const p = feat.properties || feat;
                const lon = feat.geometry?.coordinates?.[0] ?? p.longitud;
                const lat = feat.geometry?.coordinates?.[1] ?? p.latitud;
                if (lat == null || lon == null) return null;

                const incId = String(feat.id || p.id || idx);
                const prevInfo = editorMode !== 'IDLE' ? previewIncidentMap[incId] : null;
                const clasif = prevInfo?.clasificacion_resultante || p.clasificacion_emergencia || 'NORMAL';
                const bg =
                  clasif === 'ALERTA_MAXIMA'
                    ? '#dc2626'
                    : clasif === 'ALERTA_NARANJA'
                    ? '#f97316'
                    : '#eab308';

                return (
                  <CircleMarker
                    key={`inc-${incId}`}
                    center={[Number(lat), Number(lon)]}
                    radius={10}
                    pathOptions={{
                      color: '#ffffff',
                      weight: 2.5,
                      fillColor: bg,
                      fillOpacity: 0.95,
                    }}
                  >
                    <Popup>
                      <div className="text-xs space-y-1 min-w-[210px]">
                        <div className="flex items-center justify-between gap-2">
                          <strong className="uppercase">{p.tipo_evento}</strong>
                          <span
                            className={`px-1.5 py-0.5 rounded text-[9px] font-black text-white ${
                              clasif === 'ALERTA_MAXIMA'
                                ? 'bg-red-600'
                                : clasif === 'ALERTA_NARANJA'
                                ? 'bg-orange-500'
                                : 'bg-slate-600'
                            }`}
                          >
                            {clasif}
                          </span>
                        </div>
                        <p className="text-slate-700">{p.descripcion}</p>
                        {(prevInfo?.motivo || p.motivo_escalamiento) && (
                          <p className="text-[11px] font-bold text-red-700 bg-red-50 p-1.5 rounded border border-red-200">
                            {prevInfo?.motivo || p.motivo_escalamiento}
                          </p>
                        )}
                      </div>
                    </Popup>
                  </CircleMarker>
                );
              })}

            {/* Albergues de referencia */}
            {showLayers.albergues &&
              albergues.map((alb, idx) => {
                const coords = alb.geometry?.coordinates;
                if (!coords) return null;
                const p = alb.properties || alb;
                return (
                  <CircleMarker
                    key={`alb-ref-${alb.id || p.id || idx}`}
                    center={[coords[1], coords[0]]}
                    radius={6}
                    pathOptions={{
                      color: '#ffffff',
                      weight: 2,
                      fillColor: '#10b981',
                      fillOpacity: 0.9,
                    }}
                  >
                    <Popup>
                      <div className="text-xs">
                        <strong className="text-emerald-700">Albergue: {p.nombre}</strong>
                        <p>{p.direccion}</p>
                      </div>
                    </Popup>
                  </CircleMarker>
                );
              })}
          </MapContainer>

          {/* Leyenda inferior izquierda */}
          <div className="absolute bottom-3 left-3 z-[1000] bg-slate-900/90 text-white px-3 py-2 rounded-xl border border-slate-700 text-[10px] space-y-1 shadow-xl">
            <div className="flex items-center gap-2">
              <span className="w-3 h-3 rounded-full bg-red-600 border border-white inline-block"></span>
              <span>
                {editorMode !== 'IDLE'
                  ? `Núcleo Afectado (${Math.round(nucleoRefMeters)} m) / ALERTA MÁXIMA`
                  : 'Núcleo Afectado / ALERTA MÁXIMA'}
              </span>
            </div>
            <div className="flex items-center gap-2">
              <span className="w-3 h-3 rounded-full bg-orange-500 border border-white inline-block"></span>
              <span>
                {editorMode !== 'IDLE'
                  ? `Rango Externo (${form.radio_aviso_externo_metros} m) / ALERTA NARANJA`
                  : 'Rango Externo (+150m mín.) / ALERTA NARANJA'}
              </span>
            </div>
            <div className="flex items-center gap-2">
              <span className="w-3 h-3 rounded-full bg-sky-500 border border-white inline-block"></span>
              <span>Vivienda Censada fuera de peligro</span>
            </div>
            <div className="flex items-center gap-2">
              <span className="w-3 h-3 rounded-full bg-emerald-500 border border-white inline-block"></span>
              <span>Albergue Temporal Seguro</span>
            </div>
          </div>
        </div>
      </div>
    </ErrorBoundary>
  );
};

export default EmergencyAlertEmitterPage;
