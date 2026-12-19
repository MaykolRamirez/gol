"use strict";

// ---------- Utilidades ----------
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const num = (n, d = 2) => (n === null || n === undefined ? "—" : Number(n).toLocaleString("es-PE", { minimumFractionDigits: d, maximumFractionDigits: d }));
const dinero = (n) => (n === null || n === undefined ? "—" : `${num(n)} $`);
const pct = (n, d = 0) => (n === null || n === undefined ? "—" : `${num(n * 100, d)} %`);
const puntos = (n, d = 0) => (n === null || n === undefined ? "—" : `${n >= 0 ? "+" : ""}${num(n * 100, d)} pts`);
const signo = (n, d = 1) => (n === null || n === undefined ? "—" : `${n >= 0 ? "+" : ""}${num(n * 100, d)} %`);
const fechaHora = (iso) => (iso ? new Date(iso).toLocaleString("es-PE", { weekday: "short", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "—");
const hora = (iso) => new Date(iso).toLocaleTimeString("es-PE", { hour: "2-digit", minute: "2-digit" });
const linea = (l) => (Number.isInteger(l) ? `${l}` : num(l, 1));

// La web es estática (GitHub Pages): lee los JSON que GitHub Actions publica en data/ cada hora.
async function datos(archivo) {
  const r = await fetch(`data/${archivo}?t=${Date.now()}`, { cache: "no-store" });
  if (r.status === 404) throw new Error("Todavía no hay datos publicados para esta pantalla.");
  if (!r.ok) throw new Error(`Error ${r.status} al leer data/${archivo}`);
  return r.json();
}

// Las acciones manuales (marcador, anular un ticket) se hacen desde GitHub:
// Actions → "Actualizar laboratorio" → Run workflow, eligiendo la acción y sus datos.
const urlAcciones = () => (estado?.repositorio ? `https://github.com/${estado.repositorio}/actions/workflows/actualizar.yml` : null);
function comoHacer(accion, campos) {
  const url = urlAcciones();
  const donde = url ? `<a href="${url}" target="_blank" rel="noopener">Actions → Actualizar laboratorio → Run workflow</a>` : "Actions → Actualizar laboratorio → Run workflow";
  return `<span class="nota">En GitHub: ${donde} · acción <code>${esc(accion)}</code>${campos.map(([k, v]) => ` · ${esc(k)} <code>${esc(v)}</code>`).join("")}</span>`;
}

const pill = (texto, tipo = "") => `<span class="pill ${tipo}">${esc(texto)}</span>`;
const VEREDICTO = { pasa: ["Pasa", "bien"], casi: ["Casi pasa", "alerta"], no: ["No pasa", ""] };
const ESTADO_PRON = { pasa: ["Pasa", "bien"], casi: ["Casi pasa", "alerta"], no: ["No pasa", ""] };
const RESULTADO = { gana: ["Se cumplió", "bien"], pierde: ["No se cumplió", "mal"], nula: ["Nula", ""], devuelve: ["Devuelta", ""] };
const ESTADO_TICKET = { abierto: ["Abierto", "info"], acertado: ["Acertado", "bien"], fallado: ["Fallado", "mal"], nulo: ["Nulo", ""], anulado: ["Anulado", ""] };
const ESTADO_BOLETO = { abierto: ["Sin liquidar (archivado)", ""], en_juego: ["Sin liquidar (archivado)", ""], ganado: ["Ganado", "bien"], perdido: ["Perdido", "mal"], devuelto: ["Devuelto", ""], anulado: ["Anulado", ""] };
const CONFIANZA = { verde: "bien", amarilla: "alerta", roja: "mal" };
const metrica = (etq, val, sub = "") => `<div class="metrica"><div class="etq">${esc(etq)}</div><div class="val">${val}</div><div class="sub">${esc(sub)}</div></div>`;
const NOMBRES_ESTAD = { GOLES: "Goles", CORNERS: "Córners", FALTAS: "Faltas", TARJETAS: "Tarjetas amarillas", TIROS: "Tiros", TIROS_PUERTA: "Tiros a puerta" };

let estado = null;
async function cargarEstado() {
  estado = await datos("estado.json");
  const m = $("#modo");
  m.textContent = estado.modo === "demo" ? "modo demo" : "datos reales";
  m.className = `pill ${estado.modo === "demo" ? "alerta" : "bien"}`;
  return estado;
}

// ---------- Navegación ----------
const vistas = { hoy: vistaHoy, competiciones: vistaCompeticiones, predicciones: vistaPredicciones, tickets: vistaTickets, rendimiento: vistaRendimiento, archivo: vistaArchivo, configuracion: vistaConfiguracion };

async function router() {
  const h = location.hash.replace("#", "") || "hoy";
  $$("nav a").forEach((a) => a.classList.toggle("activo", a.getAttribute("href") === `#${h}`));
  try {
    if (!estado) await cargarEstado();
    if (h.startsWith("partido-")) await vistaPartido(Number(h.split("-")[1]));
    else await (vistas[h] || vistaHoy)();
  } catch (e) {
    $("#vista").innerHTML = `<div class="caja mal"><h3>No se pudo cargar</h3><p>${esc(e.message)}</p>
      <p class="nota">Los datos se publican con cada actualización de GitHub Actions (cada hora). Si acabas de crear el repositorio, espera a que termine la primera.</p></div>`;
  }
}
window.addEventListener("hashchange", router);
window.addEventListener("load", router);

// ---------- Piezas comunes ----------
function frenteLiga(p) {
  if (p.base === null || p.base === undefined) return "sin frecuencia de la liga todavía";
  return `la liga lo cumple el ${pct(p.base)} · ${puntos(p.lift)} sobre la liga`;
}

function tarjetaPronostico(p) {
  return `<article class="jugada">
    <div class="prob">${pct(p.prob)}<small>prob.</small></div>
    <div>
      <div class="meta">${esc(p.competicion)} · ${hora(p.fecha_utc)} · ${esc(p.nombre_mercado)} · ${p.alineacion ? "alineación confirmada" : "alineación pendiente"}</div>
      <a class="partido" href="#partido-${p.partido_id}">${esc(p.local)} vs ${esc(p.visitante)}</a>
      <div class="apuesta"><strong>${esc(p.descripcion)}</strong></div>
      <div class="detalle">${esc(frenteLiga(p))} · puntuación ${num(p.puntuacion, 0)} · ${esc(p.motivo)}</div>
    </div>
    <div></div>
  </article>`;
}

function tablaItems(items, conResultado = true) {
  return `<div class="tabla-scroll" style="margin-top:8px"><table><thead><tr><th>Partido</th><th>Pronóstico</th><th class="num">Prob.</th><th class="num">Liga</th>${conResultado ? "<th>Resultado</th>" : ""}</tr></thead><tbody>
    ${items.map((it) => `<tr><td><a href="#partido-${it.partido_id}">${esc(it.local)} vs ${esc(it.visitante)}</a>
        <div class="nota">${esc(it.competicion || "")} · ${fechaHora(it.fecha_utc)}${it.goles_local !== null && it.estado_partido !== "NS" ? ` · <strong>${it.goles_local}-${it.goles_visitante}</strong>` : ""}</div></td>
      <td>${esc(it.descripcion)}</td><td class="num">${pct(it.prob)}</td><td class="num">${pct(it.base)}</td>
      ${conResultado ? `<td>${it.resultado ? pill(...RESULTADO[it.resultado]) : pill("Pendiente")}</td>` : ""}</tr>`).join("")}
  </tbody></table></div>`;
}

function tarjetaTicket(t) {
  const [txt, tipo] = ESTADO_TICKET[t.estado] || [t.estado, ""];
  return `<div class="tarjeta">
    <div class="encabezado"><h3>Ticket #${t.id} · ${esc(t.nombre_estrategia)} ${pill(txt, tipo)}</h3>
      <div class="nota">${fechaHora(t.creado_en)}</div></div>
    <div class="nota">${t.items.length} jugada${t.items.length > 1 ? "s" : ""} · probabilidad conjunta <strong>${pct(t.prob)}</strong> · versión de filtros #${t.version_filtros ?? "—"}${t.estado === "anulado" ? ` · anulado: ${esc(t.anulado_motivo)}` : ""}</div>
    ${tablaItems(t.items)}
  </div>`;
}

function cajaNovedades(e) {
  if (!e.novedades.length) return "";
  return `<div class="caja bien"><strong>Últimos días</strong>
    <ul>${e.novedades.map((n) => `<li>${fechaHora(n.fecha)} · ${esc(n.detalle)}</li>`).join("")}</ul></div>`;
}

function cajaAvisos(e) {
  if (!e.avisos.length) return "";
  return `<div class="caja alerta"><strong>Avisos de la última actualización</strong><ul>${e.avisos.map((a) => `<li>${esc(a)}</li>`).join("")}</ul></div>`;
}

// ---------- Hoy ----------
async function vistaHoy() {
  const [e, p] = await Promise.all([cargarEstado(), datos("panel.json")]);
  const r = p.resumen;
  const url = urlAcciones();
  const usadas = (f) => (e.consumo.find((x) => x.fuente === f) || { usadas: 0 }).usadas;
  let html = `<div class="encabezado"><h1>Pronósticos de hoy</h1><div class="acciones">
      ${url ? `<a href="${url}" target="_blank" rel="noopener"><button>Actualizar ahora (GitHub)</button></a>` : ""}</div></div>
    <p class="nota">Próximas 24 horas · solo estadística, sin cuotas · última actualización: ${fechaHora(e.ultimo_ciclo)} · se actualiza sola cada hora</p>
    <div class="metricas">
      ${metrica("Partidos analizados", r.partidos, `${r.pasan} con pronósticos que pasan · ${r.casi} casi`)}
      ${metrica("Pronósticos que pasan", r.pronosticos, `${p.principales.length} principales`)}
      ${metrica("Tickets de hoy", p.tickets.filter((t) => t.estado !== "anulado").length, "se guardan para medir si funciona")}
      ${metrica("Filtros", e.version_nombre || "—", `versión #${e.version_filtros ?? "—"}`)}
      ${e.modo === "real" ? metrica("Consultas hoy", usadas(e.fuente === "football_data" ? "football_data" : "api_football"), `estadísticas: ${usadas("football_data_uk")} descargas`) : ""}
    </div>
    ${cajaNovedades(e)}${cajaAvisos(e)}
    <h2>Principales</h2>
    <p class="nota">Los mejores de cada partido (como mucho 2, de mercados distintos), ordenados por puntuación. "Sobre la liga" es cuánto más probable lo ve el modelo que lo habitual en esa liga.</p>`;
  html += p.principales.length
    ? `<div class="lista">${p.principales.map(tarjetaPronostico).join("")}</div>`
    : `<div class="vacio"><h3>Hoy no hay pronósticos que pasen todos los filtros</h3>
       <p class="nota">Es normal: solo se muestra lo que tiene probabilidad, ventaja sobre la liga y confirmación reciente suficientes. En Competiciones ves por qué se descartó cada partido.</p></div>`;
  html += `<h2>Tickets de hoy</h2>`;
  html += p.tickets.length
    ? p.tickets.map(tarjetaTicket).join("")
    : `<p class="nota">Todavía no hay tickets: se arman solos con los pronósticos más seguros cuando los hay.</p>`;
  if (p.otros.length) {
    html += `<h2>También pasan los filtros</h2>
    <div class="tabla-scroll"><table><thead><tr><th>Partido</th><th>Pronóstico</th><th class="num">Prob.</th><th class="num">Liga</th><th class="num">Puntos</th></tr></thead><tbody>
      ${p.otros.map((s) => `<tr><td><a href="#partido-${s.partido_id}">${esc(s.local)} vs ${esc(s.visitante)}</a><div class="nota">${esc(s.competicion)} · ${hora(s.fecha_utc)}</div></td>
        <td>${esc(s.descripcion)}<div class="nota">${esc(s.nombre_mercado)}</div></td><td class="num">${pct(s.prob)}</td>
        <td class="num">${pct(s.base)}</td><td class="num">${num(s.puntuacion, 0)}</td></tr>`).join("")}</tbody></table></div>`;
  }
  html += `<p class="resumen">${r.casi} partidos casi pasan y ${r.no} no pasan. <a href="#competiciones">Ver motivos</a></p>`;
  $("#vista").innerHTML = html;
}

// ---------- Competiciones ----------
async function vistaCompeticiones() {
  const comps = await datos("competiciones.json");
  const activas = comps.filter((c) => c.activa);
  const inactivas = comps.filter((c) => !c.activa);
  let html = `<div class="encabezado"><h1>Competiciones</h1></div>
    <p class="nota">Todos los partidos de hoy y las próximas 24 horas con su veredicto. Córners, faltas, tarjetas y tiros solo se pronostican en las ligas con estadísticas de football-data.co.uk.</p>`;
  for (const comp of activas) {
    html += `<h2>${esc(comp.nombre)} <span class="nota">${esc(comp.pais || "")}</span> ${pill(comp.tipo === "fija" ? "fija" : "abierta", "info")} ${pill(`confianza ${comp.confianza}`, CONFIANZA[comp.confianza])}
      ${comp.uk ? pill(`${comp.partidos_con_estadisticas} partidos con estadísticas`, "") : pill("solo goles y resultado", "")}</h2>`;
    if (!comp.partidos.length) { html += `<p class="nota">Sin partidos en este periodo.</p>`; continue; }
    html += `<div class="tabla-scroll"><table><thead><tr><th>Hora</th><th>Partido</th><th>Veredicto</th><th>Motivo</th></tr></thead><tbody>
      ${comp.partidos.map((p) => {
        const jugado = p.goles_local !== null && p.estado !== "NS";
        const v = p.veredicto ? pill(...VEREDICTO[p.veredicto]) : pill(p.estado === "NS" ? "Pendiente" : "Sin análisis");
        return `<tr><td>${hora(p.fecha_utc)}</td>
          <td><a href="#partido-${p.id}">${esc(p.local)} vs ${esc(p.visitante)}</a>${jugado ? ` <strong>${p.goles_local}-${p.goles_visitante}</strong>` : ""}</td>
          <td>${v}</td><td class="nota">${esc(p.motivo || "")}${p.capa ? ` (capa ${p.capa})` : ""}</td></tr>`;
      }).join("")}</tbody></table></div>`;
  }
  html += `<h2>Se activan más adelante</h2><p class="nota">${inactivas.map((c) => `${esc(c.nombre)} (${c.tipo})`).join(" · ")}</p>
    <p class="nota">Para activar una, cambia <code>"activa": true</code> en <code>config/competiciones.json</code> del repositorio: la siguiente actualización ya la analiza.</p>`;
  $("#vista").innerHTML = html;
}

// ---------- Ficha del partido ----------
async function vistaPartido(id) {
  let d;
  try { d = await datos(`partidos/${id}.json`); }
  catch { $("#vista").innerHTML = `<p><a href="#hoy">← Volver</a></p><div class="vacio"><h3>Este partido no tiene ficha publicada</h3><p class="nota">Solo se publican los partidos analizados en los últimos 60 días y los que están en algún ticket.</p></div>`; return; }
  const p = d.partido, a = d.analisis;
  const jugado = p.goles_local !== null && p.estado !== "NS";
  let html = `<p><a href="#hoy">← Volver</a></p>
    <div class="encabezado"><h1>${esc(p.local)} vs ${esc(p.visitante)}</h1>${a ? pill(...VEREDICTO[a.veredicto]) : ""}</div>
    <p class="nota">${esc(p.competicion)} · ${fechaHora(p.fecha_utc)} · ${p.alineacion_confirmada ? "alineación confirmada" : "alineación pendiente"}
      ${jugado ? ` · resultado <strong>${p.goles_local}-${p.goles_visitante}</strong>` : ""}</p>`;
  if (a) html += `<div class="caja">${esc(a.motivo)}</div>`;
  const esp = a?.esperados || {};
  const filas = Object.keys(NOMBRES_ESTAD).filter((m) => esp[m] || (d.estadisticas && d.estadisticas[m]));
  if (filas.length) {
    html += `<h2>Esperado y real</h2><div class="tabla-scroll"><table><thead><tr><th></th><th class="num">${esc(p.local)}</th><th class="num">${esc(p.visitante)}</th><th class="num">Total esperado</th><th class="num">Real</th></tr></thead><tbody>
      ${filas.map((m) => {
        const e = esp[m];
        let real = "—";
        if (m === "GOLES" && jugado) real = `${p.goles_local}-${p.goles_visitante}`;
        else if (d.estadisticas && d.estadisticas[m] && d.estadisticas[m][0] !== null) real = `${d.estadisticas[m][0]}-${d.estadisticas[m][1]}`;
        return `<tr><td>${NOMBRES_ESTAD[m]}</td><td class="num">${e ? num(e[0], 1) : "—"}</td><td class="num">${e ? num(e[1], 1) : "—"}</td>
          <td class="num">${e ? num(e[0] + e[1], 1) : "—"}</td><td class="num">${real}</td></tr>`;
      }).join("")}</tbody></table></div>`;
  }
  if (!d.pronosticos.length) html += `<div class="vacio"><p>Ningún pronóstico de este partido llega a la probabilidad mínima.</p></div>`;
  else {
    html += `<h2>Pronósticos</h2><div class="tabla-scroll"><table><thead><tr><th>Pronóstico</th><th class="num">Prob.</th><th class="num">Liga</th>
      <th class="num">Sobre la liga</th><th class="num">Puntos</th><th>Estado</th><th>Motivo</th><th>Resultado</th></tr></thead><tbody>
      ${d.pronosticos.map((s) => `<tr>
        <td>${esc(s.descripcion)}<div class="nota">${esc(s.nombre_mercado)}${s.principal ? " · principal" : ""}</div></td>
        <td class="num">${pct(s.prob)}</td><td class="num">${pct(s.base)}</td><td class="num">${puntos(s.lift)}</td>
        <td class="num">${s.puntuacion !== null ? num(s.puntuacion, 0) : "—"}</td>
        <td>${pill(...(ESTADO_PRON[s.estado] || [s.estado, ""]))}</td><td class="nota">${esc(s.motivo)}</td>
        <td>${s.resultado ? pill(...RESULTADO[s.resultado]) : "—"}</td></tr>`).join("")}</tbody></table></div>`;
  }
  $("#vista").innerHTML = html;
}

// ---------- Predicciones ----------
let filtroPred = "";
let diasPred = 7;
const GRUPO_PRED = { principal: ["Principal", "bien"], pasa: ["Pasa", "info"], casi: ["Casi pasa", "alerta"] };

function resultadoPred(s) {
  if (s.resultado) return pill(...RESULTADO[s.resultado]);
  if (s.espera_estadisticas) return `${pill("Esperando estadísticas", "info")}<div class="nota">Llegan 1 a 3 días después del partido.</div>`;
  if (s.falta_marcador) return `${pill("Sin marcador", "alerta")}<div class="nota">La API todavía no trae el resultado.</div>
      ${comoHacer("marcador", [["id", s.partido_id], ["valor", "2-1"]])}`;
  return pill("Pendiente");
}

async function vistaPredicciones() {
  const d = await datos(`predicciones_${diasPred}.json`);
  const lista = filtroPred ? d.predicciones.filter((s) => s.grupo === filtroPred) : d.predicciones;
  const filtros = [["", "Todas"], ["principal", "Principales"], ["pasa", "Pasan"], ["casi", "Casi pasan"]];
  let html = `<div class="encabezado"><h1>Predicciones</h1><div class="acciones">
      ${[7, 30].map((n) => `<button class="dias ${n === diasPred ? "principal" : ""}" data-n="${n}">Últimos ${n} días</button>`).join("")}</div></div>
    <p class="nota">Todo lo que pasó o casi pasó los filtros, y si se cumplió. El resultado se pone solo con el marcador real y las estadísticas del partido.</p>
    <div class="tabla-scroll" style="margin:12px 0"><table><thead><tr><th>Grupo</th><th class="num">Pronósticos</th><th class="num">Resueltos</th>
      <th class="num">Prob. media</th><th class="num">Acierto real</th><th class="num">Liga</th></tr></thead><tbody>
      ${Object.entries(d.resumen).map(([g, r]) => `<tr><td>${pill(...GRUPO_PRED[g])}</td><td class="num">${r.total}</td><td class="num">${r.n}</td>
        <td class="num">${pct(r.prob_media)}</td><td class="num">${pct(r.acierto)}</td><td class="num">${pct(r.base_media)}</td></tr>`).join("")}
    </tbody></table></div>
    <p class="nota">Si el acierto real queda por encima de lo que cumple la liga, la estadística aporta. Si queda muy por debajo de la probabilidad media, el modelo es demasiado optimista.</p>
    <div class="acciones" style="margin:12px 0">${filtros.map(([v, t]) => `<button class="filtro-pred ${v === filtroPred ? "principal" : ""}" data-v="${v}">${t}</button>`).join("")}</div>`;
  if (!lista.length) html += `<div class="vacio"><h3>No hay predicciones en este periodo</h3><p class="nota">Aparecen cuando la web analiza partidos con algún pronóstico que pasa o casi pasa.</p></div>`;
  else html += `<div class="tabla-scroll"><table><thead><tr><th>Partido</th><th>Pronóstico</th><th>Grupo</th><th class="num">Prob.</th><th class="num">Liga</th><th>Resultado</th></tr></thead><tbody>
    ${lista.map((s) => `<tr>
      <td><a href="#partido-${s.partido_id}">${esc(s.local)} vs ${esc(s.visitante)}</a>
        <div class="nota">${esc(s.competicion || "")} · ${fechaHora(s.fecha_utc)}${s.goles_local !== null && s.estado_partido !== "NS" ? ` · <strong>${s.goles_local}-${s.goles_visitante}</strong>` : ""}</div></td>
      <td>${esc(s.descripcion)}<div class="nota">${esc(s.nombre_mercado)}</div></td>
      <td>${pill(...GRUPO_PRED[s.grupo])}</td><td class="num">${pct(s.prob)}</td><td class="num">${pct(s.base)}</td><td>${resultadoPred(s)}</td></tr>`).join("")}
  </tbody></table></div>`;
  $("#vista").innerHTML = html;
  $$(".dias").forEach((b) => b.addEventListener("click", () => { diasPred = Number(b.dataset.n); vistaPredicciones(); }));
  $$(".filtro-pred").forEach((b) => b.addEventListener("click", () => { filtroPred = b.dataset.v; vistaPredicciones(); }));
}

// ---------- Tickets ----------
let filtroTickets = "";
async function vistaTickets() {
  const [todos, rend] = await Promise.all([datos("tickets.json"), datos("rendimiento.json")]);
  const lista = filtroTickets ? todos.filter((t) => t.estrategia === filtroTickets) : todos;
  const estrategias = rend.tickets;
  let html = `<div class="encabezado"><h1>Tickets</h1><a href="data/tickets.csv" download><button>Exportar CSV</button></a></div>
    <p class="nota">Combinaciones armadas solas antes de los partidos, sin dinero: sirven para comprobar si la estadística funciona.
      Si funciona, cada estrategia debería acertar más o menos tantos tickets como su probabilidad media anuncia. Los tickets no se borran; si uno tuvo un error, anúlalo: ${comoHacer("anular", [["id", "número del ticket"], ["motivo", "por qué"]])}</p>
    <div class="tabla-scroll" style="margin:12px 0"><table><thead><tr><th>Estrategia</th><th class="num">Tickets</th><th class="num">Resueltos</th><th class="num">Acertados</th>
      <th class="num">Acierto real</th><th class="num">Prob. anunciada</th><th class="num">Jugadas</th></tr></thead><tbody>
      ${estrategias.map((e) => `<tr><td>${esc(e.nombre)}<div class="nota">${esc(e.descripcion)}</div></td><td class="num">${e.total}</td><td class="num">${e.resueltos}</td>
        <td class="num">${e.acertados}</td><td class="num">${pct(e.acierto)}</td><td class="num">${pct(e.prob_media)}</td><td class="num">${num(e.jugadas_media, 1)}</td></tr>`).join("")}
    </tbody></table></div>
    <div class="acciones" style="margin:12px 0">${[["", "Todos"], ...estrategias.map((e) => [e.id, e.nombre])].map(([v, t]) => `<button class="filtro ${v === filtroTickets ? "principal" : ""}" data-v="${esc(v)}">${esc(t)}</button>`).join("")}</div>`;
  if (!lista.length) html += `<div class="vacio"><h3>No hay tickets${filtroTickets ? " de esta estrategia" : " todavía"}</h3><p class="nota">Cuando haya pronósticos suficientemente seguros, la próxima actualización arma los tickets del día.</p></div>`;
  html += lista.map(tarjetaTicket).join("");
  $("#vista").innerHTML = html;
  $$(".filtro").forEach((b) => b.addEventListener("click", () => { filtroTickets = b.dataset.v; vistaTickets(); }));
}

// ---------- Rendimiento ----------
function tablaResumen(titulo, filas, nota = "") {
  if (!filas.length || filas.every((g) => !g.n)) return `<h2>${titulo}</h2><p class="nota">Sin pronósticos resueltos todavía.</p>`;
  return `<h2>${titulo}</h2>${nota ? `<p class="nota">${nota}</p>` : ""}<div class="tabla-scroll"><table><thead><tr><th>Grupo</th><th class="num">Resueltos</th><th class="num">Prob. media</th>
    <th class="num">Acierto real</th><th class="num">Liga</th><th class="num">Real − liga</th><th class="num">Brier</th><th class="num">Mejora vs liga</th></tr></thead><tbody>
    ${filas.map((g) => `<tr><td>${esc(g.nombre)}${g.descripcion ? `<div class="nota">${esc(g.descripcion)}</div>` : ""}</td><td class="num">${g.n}</td><td class="num">${pct(g.prob_media)}</td>
      <td class="num">${pct(g.acierto)}</td><td class="num">${pct(g.base_media)}</td>
      <td class="num">${g.acierto !== null && g.base_media !== null ? puntos(g.acierto - g.base_media) : "—"}</td>
      <td class="num">${num(g.brier, 3)}</td><td class="num">${signo(g.mejora)}</td></tr>`).join("")}
  </tbody></table></div>`;
}

async function vistaRendimiento() {
  const d = await datos("rendimiento.json");
  const r = d.resumen;
  let html = `<div class="encabezado"><h1>Rendimiento</h1><span class="nota">Solo estadística, sin cuotas</span></div>`;
  if (r.n < d.muestra_minima) html += `<div class="caja alerta">Llevas ${r.n} pronósticos resueltos que pasan los filtros. Con menos de ${d.muestra_minima}, estos números todavía dependen mucho de la suerte.</div>`;
  html += `<div class="metricas">
    ${metrica("Pronósticos resueltos", r.n, "de los que pasan los filtros")}
    ${metrica("Acierto real", pct(r.acierto), `el modelo decía ${pct(r.prob_media)}`)}
    ${metrica("Lo que cumple la liga", pct(r.base_media), r.acierto !== null && r.base_media !== null ? `la estadística aporta ${puntos(r.acierto - r.base_media)}` : "")}
    ${metrica("Mejora frente a la liga", signo(r.mejora), `Brier ${num(r.brier, 3)} contra ${num(r.brier_base, 3)} de la liga`)}
  </div>
  <p class="nota"><strong>Cómo leerlo:</strong> "Liga" es lo que habría acertado alguien que siempre dice lo habitual de esa liga. Si el acierto real supera a la liga, la estadística sabe algo más. El Brier mide el error de las probabilidades (0 es perfecto); "mejora frente a la liga" positiva significa que el modelo predice mejor que lo de siempre.</p>
  ${tablaResumen("¿Separan bien los filtros?", d.grupos, "Si los principales aciertan más que los que pasan, y estos más que los que casi pasan, los filtros funcionan.")}
  <h2>Calibración</h2>
  <p class="nota">Si el modelo está bien calibrado, el acierto real (barra) queda cerca de la probabilidad media (marca).</p>
  <div class="tabla-scroll"><table><thead><tr><th>Tramo</th><th class="num">Resueltos</th><th class="num">Prob. media</th><th class="num">Liga</th><th class="num">Acierto real</th><th>Comparación</th></tr></thead><tbody>
    ${d.calibracion.map((t) => `<tr><td>${esc(t.tramo)}</td><td class="num">${t.n}</td><td class="num">${pct(t.prob_media)}</td><td class="num">${pct(t.base_media)}</td><td class="num">${pct(t.acierto)}</td>
      <td>${t.n ? `<div class="barra-cal"><span style="width:${(t.acierto || 0) * 100}%"></span><i style="left:${(t.prob_media || 0) * 100}%"></i></div>` : ""}</td></tr>`).join("")}
  </tbody></table></div>
  ${tablaResumen("Por mercado", d.por_mercado)}
  ${tablaResumen("Por competición", d.por_competicion)}
  ${tablaResumen("Variantes en sombra", d.variantes, "Otras configuraciones de filtros evaluadas sobre los mismos pronósticos, sin cambiar nada. Cuando una variante supere de forma clara y con muestra suficiente a la oficial, puedes adoptarla en config/filtros.json.")}
  ${tablaResumen("Todos los pronósticos guardados, por mercado", d.por_mercado_todos, "Incluye los que no pasan: sirve para ver si algún mercado predice bien aunque los filtros lo descarten.")}
  ${tablaResumen("Por semana", d.por_semana)}
  <p class="nota">La Temporada 1 (con cuotas y bankroll virtual) está en <a href="#archivo">Archivo</a>.</p>`;
  $("#vista").innerHTML = html;
}

// ---------- Archivo (Temporada 1) ----------
async function vistaArchivo() {
  const d = await datos("archivo.json");
  const r = d.resumen;
  let html = `<div class="encabezado"><h1>Archivo · Temporada 1 (con cuotas)</h1></div>
    <p class="nota">La primera versión apostaba con cuotas y un bankroll virtual. Se guarda tal cual, solo para consulta: ya no cambia.</p>
    <div class="metricas">
      ${metrica("Boletos", r.boletos, `${r.ganados} ganados · ${r.perdidos} perdidos`)}
      ${metrica("Acierto", pct(r.acierto), "de los decididos")}
      ${metrica("ROI", signo(r.roi), `ganancia ${dinero(r.ganancia)} de ${dinero(r.apostado)}`)}
    </div>`;
  if (!d.boletos.length) html += `<div class="vacio"><p>No hay boletos archivados.</p></div>`;
  for (const b of d.boletos) {
    const [txt, tipo] = ESTADO_BOLETO[b.estado] || [b.estado, ""];
    html += `<div class="tarjeta">
      <div class="encabezado"><h3>Boleto #${b.id} · ${esc(b.tipo)} ${pill(txt, tipo)}</h3><div class="nota">${fechaHora(b.creado_en)}</div></div>
      <div class="nota">Stake ${dinero(b.stake)} · cuota ${num(b.cuota_total)} · ${b.estado === "anulado" ? `anulado: ${esc(b.anulado_motivo)}` : `ganancia ${dinero(b.ganancia)}`}</div>
      <div class="tabla-scroll" style="margin-top:8px"><table><thead><tr><th>Partido</th><th>Apuesta</th><th class="num">Cuota</th><th class="num">Prob.</th><th>Resultado</th></tr></thead><tbody>
      ${b.items.map((it) => `<tr><td>${esc(it.local)} vs ${esc(it.visitante)}<div class="nota">${esc(it.competicion || "")} · ${fechaHora(it.fecha_utc)}${it.goles_local !== null ? ` · ${it.goles_local}-${it.goles_visitante}` : ""}</div></td>
        <td>${esc(it.descripcion)}</td><td class="num">${num(it.cuota_tomada)}</td><td class="num">${pct(it.prob_modelo)}</td>
        <td>${it.resultado ? pill(...(RESULTADO[it.resultado] || [it.resultado, ""])) : "—"}</td></tr>`).join("")}
      </tbody></table></div></div>`;
  }
  $("#vista").innerHTML = html;
}

// ---------- Configuración ----------
async function vistaConfiguracion() {
  const d = await datos("config.json");
  const repo = d.repositorio ? `<a href="https://github.com/${esc(d.repositorio)}" target="_blank" rel="noopener">${esc(d.repositorio)}</a>` : "el repositorio";
  const html = `<div class="encabezado"><h1>Configuración</h1></div>
  <div class="metricas">
    ${metrica("Modo", d.modo === "demo" ? "Demo" : "Datos reales", d.fuente === "football_data"
      ? `partidos de football-data.org${d.tiene_football_data ? "" : " (falta la clave)"}`
      : `partidos de API-Football${d.tiene_api_football ? "" : " (falta la clave)"}`)}
    ${metrica("Estadísticas", "football-data.co.uk", "córners, faltas, tarjetas y tiros (1 a 3 días de retraso)")}
    ${metrica("Actualización", "cada hora", "GitHub Actions, sin servidor")}
    ${metrica("Historial", "en el repositorio", "carpeta estado/, con cada versión en git")}
  </div>
  <p class="nota">Los umbrales se cambian en los archivos de la carpeta <code>config</code> de ${repo}; cada cambio crea una versión nueva de filtros. Las claves de las APIs son secretos del repositorio (Settings → Secrets and variables → Actions).</p>
  <h2>Consultas a las APIs</h2>
  ${d.consumo.length ? `<div class="tabla-scroll"><table><thead><tr><th>Fecha (UTC)</th><th>Fuente</th><th class="num">Consultas</th></tr></thead><tbody>
    ${d.consumo.map((r) => `<tr><td>${esc(r.fecha)}</td><td>${esc(r.fuente)}</td><td class="num">${r.usadas}</td></tr>`).join("")}</tbody></table></div>` : `<p class="nota">Todavía no se hizo ninguna consulta a APIs reales.</p>`}
  <h2>Competiciones</h2>
  <div class="tabla-scroll"><table><thead><tr><th>Competición</th><th>Tipo</th><th>Grupo</th><th>Confianza</th><th>Estadísticas</th><th>Activa</th></tr></thead><tbody>
    ${d.competiciones.map((c) => `<tr><td>${esc(c.nombre)} <span class="nota">${esc(c.pais || "")}</span></td><td>${esc(c.tipo)}</td><td>${esc(c.grupo || "")}</td>
      <td>${pill(c.confianza, CONFIANZA[c.confianza])}</td><td>${c.uk ? pill(c.uk, "info") : pill("no")}</td><td>${c.activa ? pill("sí", "bien") : pill("no")}</td></tr>`).join("")}</tbody></table></div>
  <h2>Filtros <span class="nota">config/filtros.json</span></h2><pre>${esc(d.filtros)}</pre>
  <h2>Tickets <span class="nota">config/tickets.json</span></h2><pre>${esc(d.tickets)}</pre>
  <h2>Variantes en sombra <span class="nota">config/variantes.json</span></h2><pre>${esc(d.variantes)}</pre>
  <h2>Versiones de filtros</h2>
  <div class="tabla-scroll"><table><thead><tr><th class="num">Versión</th><th>Fecha</th><th>Huella</th></tr></thead><tbody>
    ${d.versiones.map((v) => `<tr><td class="num">#${v.id}</td><td>${fechaHora(v.fecha)}</td><td><code>${esc(v.huella)}</code></td></tr>`).join("")}</tbody></table></div>`;
  $("#vista").innerHTML = html;
}
