import React, { useState, useEffect, useCallback, useMemo } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  AlertTriangle,
  BellRing,
  ChevronDown,
  ChevronUp,
  HeartHandshake,
  MapPin,
  ShieldCheck,
  X,
} from 'lucide-react';
import { gisApi } from '../../api/gisApi';

const DISMISSED_STORAGE_KEY = 'coe_dismissed_alerts_v1';

const readDismissedIds = () => {
  try {
    const raw = localStorage.getItem(DISMISSED_STORAGE_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.map(String) : [];
  } catch {
    return [];
  }
};

const saveDismissedIds = (ids) => {
  try {
    localStorage.setItem(DISMISSED_STORAGE_KEY, JSON.stringify(ids));
  } catch {
    // Ignorar si localStorage no está disponible
  }
};

export const GlobalAlertBanner = () => {
  const navigate = useNavigate();
  const [alertData, setAlertData] = useState(null);
  const [coords, setCoords] = useState(null);
  const [expanded, setExpanded] = useState(false);
  const [dismissedIds, setDismissedIds] = useState(readDismissedIds);
  const [showCloseConfirm, setShowCloseConfirm] = useState(false);

  // Capturar ubicación GPS si el navegador ya tiene permiso
  useEffect(() => {
    if (!navigator.geolocation) return;
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setCoords({
          lat: Number(pos.coords.latitude.toFixed(5)),
          lon: Number(pos.coords.longitude.toFixed(5)),
        });
      },
      () => {},
      { timeout: 6000, maximumAge: 60000 }
    );
  }, []);

  const fetchAlerts = useCallback(async () => {
    try {
      const params = coords ? { lat: coords.lat, lon: coords.lon } : {};
      const data = await gisApi.getMisAlertas(params);
      setAlertData(data);
    } catch {
      // Silenciar errores transitorios de red en polling
    }
  }, [coords]);

  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const params = coords ? { lat: coords.lat, lon: coords.lon } : {};
        const data = await gisApi.getMisAlertas(params);
        if (active) setAlertData(data);
      } catch {
        // Silenciar errores transitorios
      }
    };
    load();
    const timer = setInterval(fetchAlerts, 30000);
    const onCustomRefresh = () => fetchAlerts();
    window.addEventListener('coe:alerts-updated', onCustomRefresh);
    return () => {
      active = false;
      clearInterval(timer);
      window.removeEventListener('coe:alerts-updated', onCustomRefresh);
    };
  }, [coords, fetchAlerts]);

  const visibleAlerts = useMemo(() => {
    const list = alertData?.alertas || [];
    return list.filter(
      (al) =>
        al.estado_ciudadano !== 'A_SALVO' &&
        !dismissedIds.includes(String(al.zona_id))
    );
  }, [alertData, dismissedIds]);

  const dismissAlerts = useCallback(async (alertsToDismiss, estadoCiudadano = null) => {
    const newIds = alertsToDismiss.map((al) => String(al.zona_id));
    setDismissedIds((prev) => {
      const merged = Array.from(new Set([...prev, ...newIds]));
      saveDismissedIds(merged);
      return merged;
    });
    setShowCloseConfirm(false);
    setExpanded(false);

    if (estadoCiudadano === 'A_SALVO' || estadoCiudadano === 'NECESITA_AYUDA') {
      await Promise.allSettled(
        alertsToDismiss
          .filter((al) => Boolean(al.notificacion_id))
          .map((al) =>
            gisApi.responderNotificacion(al.notificacion_id, {
              estado_ciudadano: estadoCiudadano,
            })
          )
      );
    }
  }, []);

  if (visibleAlerts.length === 0) {
    return null;
  }

  const top = visibleAlerts[0];
  const isMax = top.nivel_efectivo === 'ALERTA_MAXIMA';
  const isOrange = top.nivel_efectivo === 'ALERTA_NARANJA';

  const bgClasses = isMax
    ? 'bg-gradient-to-r from-red-700 via-rose-700 to-red-800 border-red-400 text-white'
    : isOrange
    ? 'bg-gradient-to-r from-orange-600 via-amber-600 to-orange-700 border-amber-300 text-white'
    : 'bg-gradient-to-r from-amber-500 to-yellow-500 border-yellow-300 text-slate-950';

  const badgeLabel =
    top.categoria_alcance === 'ZONA_DIRECTA'
      ? '🚨 ALERTA MÁXIMA EN TU SECTOR'
      : top.categoria_alcance === 'PERIMETRO_EXTERNO'
      ? `⚠️ ALERTA PERIMETRAL (+${((top.distancia_metros || 0) / 1000).toFixed(2)} km)`
      : '📢 AVISO GENERAL DE EMERGENCIA EN ESMERALDAS';

  return (
    <>
      <div className={`border-b-2 px-3 sm:px-4 py-2 shadow-lg z-20 shrink-0 ${bgClasses}`}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2.5 min-w-0 flex-1">
            <BellRing className={`w-4 h-4 shrink-0 ${isMax ? 'animate-bounce' : 'animate-pulse'}`} />
            <div className="min-w-0 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs">
              <span className="font-black uppercase tracking-wider px-2 py-0.5 rounded bg-black/25 whitespace-nowrap">
                {badgeLabel}
              </span>
              <span className="font-extrabold truncate">{top.titulo}</span>
              <span className="opacity-90 hidden md:inline truncate">— {top.mensaje_alerta}</span>
            </div>
          </div>

          <div className="flex items-center gap-1.5 shrink-0 text-[11px]">
            {visibleAlerts.length > 1 && (
              <span className="px-2 py-0.5 rounded-full bg-black/25 font-black">
                +{visibleAlerts.length - 1} más
              </span>
            )}
            <button
              type="button"
              onClick={() => navigate('/sala-crisis')}
              className="px-2.5 py-1 rounded-lg bg-white/20 hover:bg-white/30 font-bold flex items-center gap-1 transition"
            >
              <MapPin className="w-3.5 h-3.5" />
              <span>Ver Mapa</span>
            </button>
            <button
              type="button"
              onClick={() => setExpanded((v) => !v)}
              className="px-2 py-1 rounded-lg bg-black/20 hover:bg-black/30 font-bold flex items-center gap-1 transition"
              title="Ver detalles e instrucciones"
            >
              <span>{expanded ? 'Ocultar' : 'Detalles'}</span>
              {expanded ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
            </button>
            <button
              type="button"
              onClick={() => setShowCloseConfirm(true)}
              className="p-1 rounded-lg hover:bg-black/20 transition"
              title="Cerrar aviso"
              aria-label="Cerrar aviso de emergencia"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {expanded && (
          <div className="mt-2 pt-2 border-t border-white/20 space-y-2 text-xs">
            {visibleAlerts.map((al) => (
              <div
                key={al.zona_id}
                className="bg-black/20 rounded-xl p-2.5 flex flex-col sm:flex-row sm:items-center justify-between gap-2"
              >
                <div className="space-y-0.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-black">{al.titulo}</span>
                    <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-white/20">
                      {al.sector}
                    </span>
                    {al.distancia_metros != null && (
                      <span className="text-[10px] font-mono bg-black/25 px-1.5 py-0.5 rounded">
                        Distancia: {Math.round(al.distancia_metros)} m
                      </span>
                    )}
                  </div>
                  <p className="opacity-95">{al.mensaje_alerta}</p>
                  {al.instrucciones_evacuacion && (
                    <p className="text-[11px] font-bold opacity-90">
                      🧭 Evacuación: {al.instrucciones_evacuacion}
                    </p>
                  )}
                </div>

                <div className="flex items-center gap-1.5 shrink-0 text-[11px]">
                  <button
                    type="button"
                    onClick={() => dismissAlerts([al], 'A_SALVO')}
                    className="px-2.5 py-1 rounded-lg font-bold flex items-center gap-1 bg-emerald-600 hover:bg-emerald-500 text-white shadow transition"
                  >
                    <ShieldCheck className="w-3.5 h-3.5" />
                    <span>Estoy a salvo</span>
                  </button>
                  <button
                    type="button"
                    onClick={async () => {
                      await dismissAlerts([al], 'NECESITA_AYUDA');
                      navigate('/reportes');
                    }}
                    className="px-2.5 py-1 rounded-lg font-bold flex items-center gap-1 bg-red-900 hover:bg-red-800 text-white border border-red-400/50 transition"
                  >
                    <AlertTriangle className="w-3.5 h-3.5" />
                    <span>Necesito ayuda</span>
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* MODAL DE DOBLE CONFIRMACIÓN AL PULSAR X / CERRAR AVISO */}
      {showCloseConfirm && (
        <div className="fixed inset-0 z-[1600] flex items-center justify-center p-4 bg-black/65 backdrop-blur-sm animate-in fade-in duration-150">
          <div className="w-full max-w-md bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-2xl shadow-2xl p-5 space-y-4 text-slate-900 dark:text-slate-100">
            <div className="flex items-start justify-between gap-3 border-b border-slate-200 dark:border-slate-800 pb-3">
              <div className="flex items-center gap-2.5">
                <div className="w-9 h-9 rounded-xl bg-amber-500/15 border border-amber-500/30 flex items-center justify-center text-amber-600 dark:text-amber-400 shrink-0">
                  <HeartHandshake className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-sm font-black text-slate-900 dark:text-white">
                    Antes de cerrar el aviso de emergencia
                  </h3>
                  <p className="text-[11px] text-slate-500 dark:text-slate-400">
                    Confirmación ciudadana • COE Esmeraldas
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowCloseConfirm(false)}
                className="text-slate-400 hover:text-slate-700 dark:hover:text-white p-1"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <p className="text-xs leading-relaxed text-slate-700 dark:text-slate-300 bg-slate-50 dark:bg-slate-800/70 p-3 rounded-xl border border-slate-200 dark:border-slate-700">
              Nos ayudaría mucho que nos digas cómo estás. Si estás a salvo puedes confirmar y cerrar el aviso; si no, por favor indícanos para priorizar asistencia en tu sector.
            </p>

            <div className="space-y-2 text-xs">
              <button
                type="button"
                onClick={() => dismissAlerts(visibleAlerts, 'A_SALVO')}
                className="w-full py-2.5 px-4 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white font-black flex items-center justify-center gap-2 shadow transition active:scale-95"
              >
                <ShieldCheck className="w-4 h-4" />
                <span>Estoy a salvo y cerrar aviso</span>
              </button>

              <button
                type="button"
                onClick={async () => {
                  await dismissAlerts(visibleAlerts, 'NECESITA_AYUDA');
                  navigate('/reportes');
                }}
                className="w-full py-2.5 px-4 rounded-xl bg-red-600 hover:bg-red-500 text-white font-black flex items-center justify-center gap-2 shadow transition active:scale-95"
              >
                <AlertTriangle className="w-4 h-4" />
                <span>No estoy a salvo / Necesito ayuda</span>
              </button>

              <div className="grid grid-cols-2 gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => dismissAlerts(visibleAlerts, null)}
                  className="py-2 px-3 rounded-xl bg-slate-200 hover:bg-slate-300 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-800 dark:text-slate-200 font-bold transition"
                >
                  Cerrar aviso sin responder
                </button>
                <button
                  type="button"
                  onClick={() => setShowCloseConfirm(false)}
                  className="py-2 px-3 rounded-xl border border-slate-300 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-300 font-bold transition"
                >
                  Cancelar
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </>
  );
};

export default GlobalAlertBanner;
