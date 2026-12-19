"use strict";

// ---------- Utilidades ----------
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const num = (n, d = 2) => (n === null || n === undefined ? "—" : Number(n).toLocaleString("es-PE", { minimumFractionDigits: d, maximumFractionDigits: d }));
const dinero = (n) => (n === null || n === undefined ? "—" : `${num(n)} $`);
const pct = (n, d = 0) => (n === null || n === undefined ? "—" : `${num(n * 100, d)} %`);
const signo = (n, d = 1) => (n === null || n === undefined ? "—" : `${n >= 0 ? "+" : ""}${num(n * 100, d)} %`);
const fechaHora = (iso) => (iso ? new Date(iso).toLocaleString("es-PE", { weekday: "short", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "—");
const hora = (iso) => new Date(iso).toLocaleTimeString("es-PE", { hour: "2-digit", minute: "2-digit" });

// La web es estática (GitHub Pages): lee los JSON que GitHub Actions publica en data/ cada hora.
async function datos(archivo) {
  const r = await fetch(`data/${archivo}?t=${Date.now()}`, { cache: "no-store" });
  if (r.status === 404) throw new Error("Todavía no hay datos publicados para esta pantalla.");
  if (!r.ok) throw new Error(`Error ${r.status} al leer data/${archivo}`);
  return r.json();
}

// Lo que antes eran botones (cuota manual, marcador, anular, nueva temporada) se hace desde
// GitHub: Actions → "Actualizar laboratorio" → Run workflow, eligiendo la acción y sus datos.
const urlAcciones = () => (estado?.repositorio ? `https://github.com/${estado.repositorio}/actions/workflows/actualizar.yml` : null);
function comoHacer(accion, campos) {
  const url = urlAcciones();
  const donde = url ? `<a href="${url}" target="_blank" rel="noopener">Actions → Actualizar laboratorio → Run workflow</a>` : "Actions → Actualizar laboratorio → Run workflow";
  return `<span class="nota">En GitHub: ${donde} · acción <code>${esc(accion)}</code>${campos.map(([k, v]) => ` · ${esc(k)} <code>${esc(v)}</code>`).join("")}</span>`;
}

function avisar(texto, tipo = "ok") {
  const el = $("#aviso");
  el.textContent = texto;
  el.className = `aviso ${tipo === "mal" ? "mal" : ""}`;
  el.hidden = false;
  clearTimeout(avisar.t);
  avisar.t = setTimeout(() => (el.hidden = true), 6000);
}

const pill = (texto, tipo = "") => `<span class="pill ${tipo}">${esc(texto)}</span>`;
const ESTADO_BOLETO = { abierto: ["Abierto", "info"], en_juego: ["En juego", "alerta"], ganado: ["Ganado", "bien"], perdido: ["Perdido", "mal"], devuelto: ["Devuelto", ""], anulado: ["Anulado", ""] };
const VEREDICTO = { pasa: ["Pasa", "bien"], casi: ["Casi pasa", "alerta"], no: ["No pasa", ""] };
const ESTADO_SEL = { pasa: ["Pasa", "bien"], casi: ["Casi pasa", "alerta"], no: ["No pasa", ""], sospechosa: ["Sospechosa", "mal"], sin_cuota: ["Sin cuota", "info"], descartada: ["Descartada", ""] };
const RESULTADO = { gana: ["Ganó", "bien"], pierde: ["Perdió", "mal"], devuelve: ["Devuelta", ""] };
const CONFIANZA = { verde: "bien", amarilla: "alerta", roja: "mal" };
const metrica = (etq, val, sub = "") => `<div class="metrica"><div class="etq">${esc(etq)}</div><div class="val">${val}</div><div class="sub">${esc(sub)}</div></div>`;

let estado = null;
async function cargarEstado() {
  estado = await datos("estado.json");
  const m = $("#modo");
  m.textContent = estado.modo === "demo" ? "modo demo" : "datos reales";
  m.className = `pill ${estado.modo === "demo" ? "alerta" : "bien"}`;
  return estado;
}

// ---------- Navegación ----------
const vistas = { hoy: vistaHoy, competiciones: vistaCompeticiones, predicciones: vistaPredicciones, historial: vistaHistorial, rendimiento: vistaRendimiento, configuracion: vistaConfiguracion };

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

// ---------- Hoy ----------
function marcaBoleto(s) {
  if (s.boleto_id) return `<a class="pill bien" href="#historial">Apostado #${s.boleto_id}</a>`;
  if (s.motivo_auto) return `<span class="pill" title="${esc(s.motivo_auto)}">Sin boleto</span>`;
  return `<span class="pill info">Se apuesta en la próxima actualización</span>`;
}

function tarjetaJugada(s) {
  const boton = `<div>${marcaBoleto(s)}${!s.boleto_id && s.motivo_auto ? `<div class="nota">${esc(s.motivo_auto)}</div>` : ""}</div>`;
  return `<article class="jugada">
    <div class="prob">${pct(s.prob)}<small>prob.</small></div>
    <div>
      <div class="meta">${esc(s.competicion)} · ${hora(s.fecha_utc)} · ${s.alineacion ? "alineación confirmada" : "alineación pendiente"}</div>
      <a class="partido" href="#partido-${s.partido_id}">${esc(s.local)} vs ${esc(s.visitante)}</a>
      <div class="apuesta">${esc(s.descripcion)} · cuota <strong>${num(s.cuota)}</strong> (${esc(s.casa)}) · apostar <strong>${dinero(s.stake)}</strong></div>
      <div class="detalle">Ventaja ${signo(s.ventaja)} · cuota justa ${num(s.cuota_justa)} · puntuación ${num(s.puntuacion, 0)} · ${esc(s.motivo)}</div>
    </div>
    ${boton}
  </article>`;
}

function tarjetaDoble(d) {
  return `<h2>Doble sugerida</h2>
  <article class="jugada doble">
    <div class="prob">${pct(d.prob)}<small>prob.</small></div>
    <div>
      ${d.selecciones.map((s) => `<div class="pierna"><div class="meta">${esc(s.competicion)} · ${hora(s.fecha_utc)}</div>
        <a class="partido" href="#partido-${s.partido_id}">${esc(s.local)} vs ${esc(s.visitante)}</a>
        <div class="apuesta">${esc(s.descripcion)} · cuota ${num(s.cuota)} · prob. ${pct(s.prob)}</div></div>`).join("")}
      <div class="apuesta">Cuota total <strong>${num(d.cuota)}</strong> · apostar <strong>${dinero(d.stake)}</strong></div>
    </div>
    <div>${marcaBoleto(d.selecciones[0])}${d.selecciones[0].motivo_auto ? `<div class="nota">${esc(d.selecciones[0].motivo_auto)}</div>` : ""}</div>
  </article>`;
}

function seccionEsperandoPareja(lista) {
  return `<h2>Solo para dobles</h2>
  <p class="nota">Pasan todos los filtros, pero su cuota es baja (menos de 1.50) y sola pagaría poco. Se juegan dentro de una doble cuando aparece otra selección así de un partido distinto. Hoy no tienen pareja.</p>
  <div class="tabla-scroll"><table>
    <thead><tr><th>Partido</th><th>Apuesta</th><th class="num">Prob.</th><th class="num">Cuota</th><th class="num">Ventaja</th></tr></thead>
    <tbody>${lista.map((s) => `<tr>
      <td><a href="#partido-${s.partido_id}">${esc(s.local)} vs ${esc(s.visitante)}</a><div class="nota">${esc(s.competicion)} · ${hora(s.fecha_utc)}</div></td>
      <td>${esc(s.descripcion)}</td><td class="num">${pct(s.prob)}</td><td class="num">${num(s.cuota)}<div class="nota">${esc(s.casa)}</div></td>
      <td class="num">${signo(s.ventaja)}</td></tr>`).join("")}</tbody>
  </table></div>`;
}

function seccionSinCuota(lista) {
  return `<h2>Candidatas sin cuota</h2>
  <p class="nota">Pasan la probabilidad y los datos, pero la API no trae cuota. Si tu casa de apuestas la ofrece, escríbela desde GitHub y la web la vuelve a evaluar (y la apuesta sola si pasa).</p>
  <div class="tabla-scroll"><table>
    <thead><tr><th>Partido</th><th>Apuesta</th><th class="num">Prob.</th><th class="num">Cuota justa</th><th>Tu cuota</th></tr></thead>
    <tbody>${lista.map((s) => `<tr>
      <td><a href="#partido-${s.partido_id}">${esc(s.local)} vs ${esc(s.visitante)}</a><div class="nota">${esc(s.competicion)} · ${hora(s.fecha_utc)}</div></td>
      <td>${esc(s.descripcion)}</td><td class="num">${pct(s.prob)}</td><td class="num">${num(s.cuota_justa)}</td>
      <td>${comoHacer("cuota", [["id", s.id], ["valor", "tu cuota"]])}</td></tr>`).join("")}</tbody>
  </table></div>`;
}

function cajaNovedades(e) {
  if (!e.novedades.length) return "";
  return `<div class="caja bien"><strong>Últimos días</strong>
    <ul>${e.novedades.map((n) => `<li>${fechaHora(n.fecha)} · ${esc(n.detalle)}</li>`).join("")}</ul></div>`;
}

function cajaAvisos(e) {
  let html = "";
  if (e.pausa_hasta) html += `<div class="caja mal"><strong>Pausa activa.</strong> Perdiste 3 boletos seguidos. Podrás apostar de nuevo desde ${fechaHora(e.pausa_hasta)}.</div>`;
  if (e.bloqueo_semanal) html += `<div class="caja mal"><strong>Pérdida semanal máxima alcanzada</strong> (${dinero(e.perdida_semana)}). Las apuestas están bloqueadas por ahora.</div>`;
  if (e.reduccion < 1) html += `<div class="caja alerta">El bankroll bajó más de un 20 % desde su máximo: los stakes sugeridos están a la mitad.</div>`;
  if (e.avisos.length) html += `<div class="caja alerta"><strong>Avisos de la última actualización</strong><ul>${e.avisos.map((a) => `<li>${esc(a)}</li>`).join("")}</ul></div>`;
  return html;
}

function metricaConsultas(e) {
  const usadas = (f) => (e.consumo.find((x) => x.fuente === f) || { usadas: 0 }).usadas;
  const cuotas = e.tiene_odds_api
    ? `cuotas: ${usadas("odds_api")} / ${e.odds_api_cupo ?? "—"} hoy${e.odds_api_restantes ? ` · ${e.odds_api_restantes} créditos para ${e.odds_api_dias_renovacion} días` : ""}`
    : "sin clave de The Odds API: escribe tú las cuotas";
  if (e.fuente === "football_data") return metrica("Consultas hoy", `${usadas("football_data")}`, `football-data.org · ${cuotas}`);
  return metrica("Consultas hoy", `${usadas("api_football")} / ${e.limite_api_football}`, `API-Football · ${cuotas}`);
}

async function vistaHoy() {
  const [e, p] = await Promise.all([cargarEstado(), datos("panel.json")]);
  const r = p.resumen;
  const url = urlAcciones();
  let html = `<div class="encabezado"><h1>Jugadas de hoy</h1><div class="acciones">
      ${url ? `<a href="${url}" target="_blank" rel="noopener"><button>Actualizar ahora (GitHub)</button></a>` : ""}</div></div>
    <p class="nota">Próximas 24 horas · ${r.partidos} partidos analizados · ordenadas por probabilidad · última actualización: ${fechaHora(e.ultimo_ciclo)} · se actualiza sola cada hora${e.boletos_automaticos ? " · lo que pasa los filtros se apuesta solo" : ""}</p>
    <div class="metricas">
      ${metrica("Bankroll virtual", dinero(e.saldo), e.en_juego > 0 ? `${dinero(e.en_juego)} en juego` : e.temporada)}
      ${metrica("Apostado hoy", `${num(e.apostado_hoy)} / ${num(e.tope_diario)} $`, `tope diario del ${pct(e.tope_diario_pct)}`)}
      ${metrica("Boletos hoy", `${e.boletos_hoy} / ${e.max_boletos}`, "máximo por día")}
      ${metrica("Estado", e.pausa_hasta ? "En pausa" : e.bloqueo_semanal ? "Bloqueado" : "Activo", `filtros ${e.version_nombre} · versión #${e.version_filtros ?? "—"}`)}
      ${e.modo === "real" ? metricaConsultas(e) : ""}
    </div>
    ${cajaNovedades(e)}${cajaAvisos(e)}
    <h2>Recomendadas</h2>`;
  html += p.simples.length
    ? `<div class="lista">${p.simples.map(tarjetaJugada).join("")}</div>`
    : `<div class="vacio"><h3>Hoy no hay jugadas que pasen todos los filtros</h3>
       <p class="nota">Es normal: la web solo muestra lo que tiene ventaja y confianza suficientes. En Competiciones ves por qué se descartó cada partido.</p></div>`;
  if (p.doble) html += tarjetaDoble(p.doble);
  if (p.esperando_pareja.length) html += seccionEsperandoPareja(p.esperando_pareja);
  if (p.sin_cuota.length) html += seccionSinCuota(p.sin_cuota);
  html += `<p class="resumen">No se muestran ${r.casi + r.no} partidos: ${r.casi} casi pasan y ${r.no} no pasan${r.trampa ? ` (${r.trampa} posibles partidos trampa)` : ""}${r.sospechosas ? ` · ${r.sospechosas} selecciones con ventaja sospechosa` : ""}. <a href="#competiciones">Ver motivos</a></p>`;
  $("#vista").innerHTML = html;
}

// ---------- Competiciones ----------
async function vistaCompeticiones() {
  const comps = await datos("competiciones.json");
  const activas = comps.filter((c) => c.activa);
  const inactivas = comps.filter((c) => !c.activa);
  let html = `<div class="encabezado"><h1>Competiciones</h1></div>
    <p class="nota">Todos los partidos de hoy y las próximas 24 horas con su veredicto. Las fijas se analizan siempre, aunque no generen boletos.</p>`;
  for (const comp of activas) {
    html += `<h2>${esc(comp.nombre)} <span class="nota">${esc(comp.pais || "")}</span> ${pill(comp.tipo === "fija" ? "fija" : "abierta", "info")} ${pill(`confianza ${comp.confianza}`, CONFIANZA[comp.confianza])}</h2>`;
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
  catch { $("#vista").innerHTML = `<p><a href="#hoy">← Volver</a></p><div class="vacio"><h3>Este partido no tiene ficha publicada</h3><p class="nota">Solo se publican los partidos analizados en los últimos 90 días y los que tienen boletos.</p></div>`; return; }
  const p = d.partido, a = d.analisis;
  const abierto = p.estado === "NS";
  let html = `<p><a href="#hoy">← Volver</a></p>
    <div class="encabezado"><h1>${esc(p.local)} vs ${esc(p.visitante)}</h1>${a ? pill(...VEREDICTO[a.veredicto]) : ""}</div>
    <p class="nota">${esc(p.competicion)} · ${fechaHora(p.fecha_utc)} · ${p.alineacion_confirmada ? "alineación confirmada" : "alineación pendiente"}
      ${p.goles_local !== null && !abierto ? ` · resultado <strong>${p.goles_local}-${p.goles_visitante}</strong>` : ""}</p>`;
  if (a) {
    html += `<div class="metricas">
      ${metrica(`Goles esperados ${p.local}`, num(a.lambda_local))}
      ${metrica(`Goles esperados ${p.visitante}`, num(a.lambda_visitante))}
      ${metrica("Goles esperados en total", num(a.lambda_local + a.lambda_visitante))}
      ${metrica("Veredicto", VEREDICTO[a.veredicto][0], a.motivo)}</div>`;
  }
  if (!d.selecciones.length) html += `<div class="vacio"><p>Este partido no tiene mercados evaluados${a ? `: ${esc(a.motivo)}` : "."}</p></div>`;
  else {
    html += `<div class="tabla-scroll"><table><thead><tr><th>Apuesta</th><th class="num">Prob.</th><th class="num">Cuota justa</th>
      <th class="num">Mejor cuota</th><th class="num">Ventaja</th><th class="num">Puntos</th><th>Estado</th><th>Motivo</th>${abierto ? "<th>Tu cuota</th>" : "<th>Resultado</th>"}</tr></thead><tbody>
      ${d.selecciones.map((s) => `<tr>
        <td>${esc(s.descripcion)}<div class="nota">${esc(s.nombre_mercado)}</div></td>
        <td class="num">${pct(s.prob)}</td><td class="num">${num(s.cuota_justa)}</td>
        <td class="num">${s.cuota ? `${num(s.cuota)}<div class="nota">${esc(s.casa)} · ${s.casas.length} casas</div>` : "—"}</td>
        <td class="num">${signo(s.ventaja)}</td><td class="num">${s.puntuacion !== null ? num(s.puntuacion, 0) : "—"}</td>
        <td>${pill(...(ESTADO_SEL[s.estado] || [s.estado, ""]))}</td><td class="nota">${esc(s.motivo)}</td>
        ${abierto ? `<td class="nota">id <code>${s.id}</code></td>`
                  : `<td>${s.resultado ? pill(...RESULTADO[s.resultado]) : "—"}</td>`}
      </tr>`).join("")}</tbody></table></div>`;
    if (abierto) html += `<p>${comoHacer("cuota", [["id", "el de la tabla"], ["valor", "tu cuota"]])}</p>`;
  }
  $("#vista").innerHTML = html;
}

// ---------- Predicciones ----------
let filtroPred = "";
let diasPred = 7;
const GRUPO_PRED = { pasa: ["Pasa", "bien"], doble: ["Solo dobles", "info"], casi: ["Casi pasa", "alerta"], sospechosa: ["Sospechosa", "mal"], sin_cuota: ["Sin cuota", ""], descartada: ["Descartada (mercado)", ""] };

function resultadoPred(s) {
  if (s.resultado === "gana") return pill("Se cumplió", "bien");
  if (s.resultado === "pierde") return pill("No se cumplió", "mal");
  if (s.resultado === "devuelve") return pill("Devuelta", "");
  if (s.falta_marcador) return `${pill("Sin marcador", "alerta")}<div class="nota">La API todavía no trae el resultado.</div>
      ${comoHacer("marcador", [["id", s.partido_id], ["valor", "2-1"]])}`;
  return pill("Pendiente");
}

async function vistaPredicciones() {
  const d = await datos(`predicciones_${diasPred}.json`);
  const lista = filtroPred ? d.predicciones.filter((s) => s.grupo === filtroPred) : d.predicciones;
  const filtros = [["", "Todas"], ["pasa", "Pasan"], ["doble", "Solo dobles"], ["casi", "Casi pasan"], ["sospechosa", "Sospechosas"], ["sin_cuota", "Sin cuota"], ["descartada", "Descartadas (mercado)"]];
  const desc = d.resumen.descartada;
  let veredictoFiltro = "";
  if (desc.resueltas >= 1 && desc.acierto !== null && desc.prob_media !== null && desc.prob_mercado_media !== null) {
    const errModelo = Math.abs(desc.acierto - desc.prob_media), errMercado = Math.abs(desc.acierto - desc.prob_mercado_media);
    veredictoFiltro = `<div class="caja ${errMercado <= errModelo ? "bien" : "alerta"}"><strong>Filtro "el modelo debe coincidir con el mercado":</strong>
      en ${desc.resueltas} resultados descartados, el acierto real fue ${pct(desc.acierto)}; el modelo decía ${pct(desc.prob_media)} y el mercado ${pct(desc.prob_mercado_media)}.
      ${errMercado <= errModelo ? "El mercado estuvo más cerca: el filtro hizo bien en descartarlos." : "El modelo estuvo más cerca: quizá el filtro es demasiado estricto."}
      ${desc.resueltas < 30 ? " Con tan pocos casos todavía es una señal débil." : ""}</div>`;
  }
  let html = `<div class="encabezado"><h1>Predicciones</h1><div class="acciones">
      ${[7, 30, 90].map((n) => `<button class="dias ${n === diasPred ? "principal" : ""}" data-n="${n}">Últimos ${n} días</button>`).join("")}</div></div>
    <p class="nota">Todo lo que la web propuso o casi propuso, y si se cumplió, se haya apostado o no. El resultado se pone solo con el marcador real; si la API no lo trae, puedes escribirlo tú desde GitHub.</p>
    <div class="tabla-scroll" style="margin:12px 0"><table><thead><tr><th>Grupo</th><th class="num">Predicciones</th><th class="num">Resueltas</th>
      <th class="num">Se cumplieron</th><th class="num">Prob. media</th><th class="num">Acierto real</th><th class="num">ROI (1 unidad)</th></tr></thead><tbody>
      ${Object.entries(d.resumen).map(([g, r]) => `<tr><td>${pill(...GRUPO_PRED[g])}</td><td class="num">${r.n}</td><td class="num">${r.resueltas}</td>
        <td class="num">${r.cumplidas}</td><td class="num">${pct(r.prob_media)}</td><td class="num">${pct(r.acierto)}</td><td class="num">${signo(r.roi)}</td></tr>`).join("")}
    </tbody></table></div>
    <p class="nota">Si "Pasan" acierta más y rinde mejor que "Casi pasan", los filtros están separando bien. Si el acierto real queda muy por debajo de la probabilidad media, el modelo es demasiado optimista.</p>
    ${veredictoFiltro}
    <div class="acciones" style="margin:12px 0">${filtros.map(([v, t]) => `<button class="filtro-pred ${v === filtroPred ? "principal" : ""}" data-v="${v}">${t}</button>`).join("")}</div>`;
  if (!lista.length) html += `<div class="vacio"><h3>No hay predicciones en este periodo</h3><p class="nota">Aparecen cuando la web analiza partidos con alguna selección que pasa o casi pasa.</p></div>`;
  else html += `<div class="tabla-scroll"><table><thead><tr><th>Partido</th><th>Apuesta</th><th>Grupo</th><th class="num">Prob.</th><th class="num">Cuota</th><th>Resultado</th></tr></thead><tbody>
    ${lista.map((s) => `<tr>
      <td><a href="#partido-${s.partido_id}">${esc(s.local)} vs ${esc(s.visitante)}</a>
        <div class="nota">${esc(s.competicion || "")} · ${fechaHora(s.fecha_utc)}${s.goles_local !== null && s.estado_partido !== "NS" ? ` · <strong>${s.goles_local}-${s.goles_visitante}</strong>` : ""}</div></td>
      <td>${esc(s.descripcion)}${s.boleto_id ? `<div class="nota">Apostada en el boleto #${s.boleto_id}</div>` : `<div class="nota">No apostada</div>`}</td>
      <td>${pill(...GRUPO_PRED[s.grupo])}</td><td class="num">${pct(s.prob)}${s.prob_mercado !== null ? `<div class="nota">mercado ${pct(s.prob_mercado)}</div>` : ""}</td>
      <td class="num">${s.cuota ? num(s.cuota) : "—"}</td><td>${resultadoPred(s)}</td></tr>`).join("")}
  </tbody></table></div>`;
  $("#vista").innerHTML = html;
  $$(".dias").forEach((b) => b.addEventListener("click", () => { diasPred = Number(b.dataset.n); vistaPredicciones(); }));
  $$(".filtro-pred").forEach((b) => b.addEventListener("click", () => { filtroPred = b.dataset.v; vistaPredicciones(); }));
}

// ---------- Historial ----------
let filtroHistorial = "";
async function vistaHistorial() {
  const todos = await datos("boletos.json");
  const lista = filtroHistorial ? todos.filter((b) => b.estado === filtroHistorial) : todos;
  const filtros = [["", "Todos"], ["abierto", "Abiertos"], ["en_juego", "En juego"], ["ganado", "Ganados"], ["perdido", "Perdidos"], ["devuelto", "Devueltos"], ["anulado", "Anulados"]];
  let html = `<div class="encabezado"><h1>Historial</h1><a href="data/historial.csv" download><button>Exportar CSV</button></a></div>
    <p class="nota">Los boletos no se borran. Si uno tuvo un error, anúlalo: sale de las estadísticas pero sigue aquí. ${comoHacer("anular", [["id", "número del boleto"], ["motivo", "por qué"]])}</p>
    <div class="acciones" style="margin:12px 0">${filtros.map(([v, t]) => `<button class="filtro ${v === filtroHistorial ? "principal" : ""}" data-v="${v}">${t}</button>`).join("")}</div>`;
  if (!lista.length) html += `<div class="vacio"><h3>No hay boletos${filtroHistorial ? " con ese estado" : " todavía"}</h3><p class="nota">Cuando una jugada pase los 5 filtros, la próxima actualización crea su boleto sola y aparecerá aquí.</p></div>`;
  for (const b of lista) {
    const [txt, tipo] = ESTADO_BOLETO[b.estado] || [b.estado, ""];
    html += `<div class="tarjeta">
      <div class="encabezado"><h3>Boleto #${b.id} · ${b.tipo} ${pill(txt, tipo)}</h3>
        <div class="nota">${fechaHora(b.creado_en)}</div></div>
      <div class="nota">Stake ${dinero(b.stake)} · cuota ${num(b.cuota_total)} · ${b.estado === "anulado" ? `anulado: ${esc(b.anulado_motivo)}` : `ganancia ${dinero(b.ganancia)}`} · versión de filtros #${b.version_filtros ?? "—"}</div>
      <div class="tabla-scroll" style="margin-top:8px"><table><thead><tr><th>Partido</th><th>Apuesta</th><th class="num">Cuota tomada</th><th class="num">Cierre</th><th class="num">CLV</th><th class="num">Prob.</th><th>Resultado</th></tr></thead><tbody>
      ${b.items.map((it) => `<tr><td><a href="#partido-${it.partido_id}">${esc(it.local)} vs ${esc(it.visitante)}</a>
          <div class="nota">${esc(it.competicion || "")} · ${fechaHora(it.fecha_utc)}${it.goles_local !== null && it.estado_partido !== "NS" ? ` · ${it.goles_local}-${it.goles_visitante}` : ""}</div></td>
        <td>${esc(it.descripcion)}</td><td class="num">${num(it.cuota_tomada)}</td><td class="num">${it.cuota_cierre ? num(it.cuota_cierre) : "—"}</td>
        <td class="num">${signo(it.clv)}</td><td class="num">${pct(it.prob_modelo)}</td><td>${it.resultado ? pill(...RESULTADO[it.resultado]) : "Pendiente"}</td></tr>`).join("")}
      </tbody></table></div>
    </div>`;
  }
  $("#vista").innerHTML = html;
  $$(".filtro").forEach((b) => b.addEventListener("click", () => { filtroHistorial = b.dataset.v; vistaHistorial(); }));
}

// ---------- Rendimiento ----------
function grafico(serie) {
  if (serie.length < 2) return `<p class="nota">El gráfico aparece cuando haya movimientos en más de un día.</p>`;
  const valores = serie.map((s) => s.saldo);
  const min = Math.min(...valores), max = Math.max(...valores), rango = max - min || 1;
  const puntos = serie.map((s, i) => `${(i / (serie.length - 1)) * 600},${110 - ((s.saldo - min) / rango) * 100}`).join(" ");
  return `<svg class="grafico" viewBox="0 0 600 120" preserveAspectRatio="none" role="img" aria-label="Evolución del bankroll">
    <polyline points="${puntos}" fill="none" stroke="var(--verde)" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>
    <div class="nota" style="display:flex;justify-content:space-between"><span>${esc(serie[0].fecha)} · ${dinero(serie[0].saldo)}</span><span>${esc(serie[serie.length - 1].fecha)} · ${dinero(serie[serie.length - 1].saldo)}</span></div>`;
}

function tablaGrupos(titulo, filas) {
  if (!filas.length) return `<h2>${titulo}</h2><p class="nota">Sin boletos liquidados todavía.</p>`;
  return `<h2>${titulo}</h2><div class="tabla-scroll"><table><thead><tr><th>Grupo</th><th class="num">Boletos</th><th class="num">Acierto</th><th class="num">Apostado</th><th class="num">Ganancia</th><th class="num">ROI</th></tr></thead><tbody>
    ${filas.map((g) => `<tr><td>${esc(g.nombre)}</td><td class="num">${g.n}</td><td class="num">${pct(g.acierto)}</td><td class="num">${dinero(g.apostado)}</td><td class="num">${dinero(g.ganancia)}</td><td class="num">${signo(g.roi)}</td></tr>`).join("")}
  </tbody></table></div>`;
}

async function vistaRendimiento() {
  const d = await datos("rendimiento.json");
  const r = d.resumen;
  const f = d.filtros;
  let html = `<div class="encabezado"><h1>Rendimiento</h1><span class="nota">${esc(d.temporada.nombre)} · desde ${fechaHora(d.temporada.inicio)}</span></div>`;
  if (f.pasan.n < 200) html += `<div class="caja alerta">Llevas ${f.pasan.n} selecciones del panel con resultado. Con menos de 200, estos números todavía dependen mucho de la suerte. El CLV es la señal más fiable al principio.</div>`;
  html += `<div class="metricas">
    ${metrica("Boletos liquidados", r.liquidados, `${r.ganados} ganados · ${r.perdidos} perdidos · ${r.abiertos} abiertos`)}
    ${metrica("Acierto", pct(r.acierto), "boletos ganados de los decididos")}
    ${metrica("ROI", signo(r.roi), `ganancia ${dinero(r.ganancia)} de ${dinero(r.apostado)}`)}
    ${metrica("CLV medio", signo(r.clv), `${r.clv_n} selecciones con cuota de cierre`)}
  </div>
  <div class="tarjeta"><h3>Bankroll virtual</h3>${grafico(d.serie)}</div>
  <h2>¿Funcionan los filtros?</h2>
  <p class="nota">Rendimiento apostando 1 unidad a cada selección, aunque no la hayas jugado.</p>
  <div class="tabla-scroll"><table><thead><tr><th>Grupo</th><th class="num">Selecciones</th><th class="num">Prob. media</th><th class="num">Acierto real</th><th class="num">ROI</th></tr></thead><tbody>
    ${[["Pasan (panel)", f.pasan], ["Casi pasan", f.casi], ["Sospechosas", f.sospechosas]].map(([n, g]) =>
      `<tr><td>${n}</td><td class="num">${g.n}</td><td class="num">${pct(g.prob_media)}</td><td class="num">${pct(g.acierto)}</td><td class="num">${signo(g.roi)}</td></tr>`).join("")}
  </tbody></table></div>
  <h2>Calibración</h2>
  <p class="nota">Si el modelo está bien calibrado, el acierto real (barra) queda cerca de la probabilidad media (marca).</p>
  <div class="tabla-scroll"><table><thead><tr><th>Tramo</th><th class="num">Selecciones</th><th class="num">Prob. media</th><th class="num">Acierto real</th><th>Comparación</th></tr></thead><tbody>
    ${d.calibracion.map((t) => `<tr><td>${esc(t.tramo)}</td><td class="num">${t.n}</td><td class="num">${pct(t.prob_media)}</td><td class="num">${pct(t.acierto)}</td>
      <td>${t.n ? `<div class="barra-cal"><span style="width:${(t.acierto || 0) * 100}%"></span><i style="left:${(t.prob_media || 0) * 100}%"></i></div>` : ""}</td></tr>`).join("")}
  </tbody></table></div>
  ${tablaGrupos("Por competición (simples)", d.por_competicion)}
  ${tablaGrupos("Por mercado (simples)", d.por_mercado)}
  ${tablaGrupos("Simples y dobles", d.por_tipo)}`;
  $("#vista").innerHTML = html;
}

// ---------- Configuración ----------
async function vistaConfiguracion() {
  const d = await datos("config.json");
  const repo = d.repositorio ? `<a href="https://github.com/${esc(d.repositorio)}" target="_blank" rel="noopener">${esc(d.repositorio)}</a>` : "el repositorio";
  let html = `<div class="encabezado"><h1>Configuración</h1></div>
  <div class="metricas">
    ${metrica("Modo", d.modo === "demo" ? "Demo" : "Datos reales", d.fuente === "football_data"
      ? `partidos de football-data.org${d.tiene_football_data ? "" : " (falta la clave)"} · cuotas ${d.tiene_odds_api ? "de The Odds API" : "manuales"}`
      : `partidos de API-Football${d.tiene_api_football ? "" : " (falta la clave)"}`)}
    ${metrica("Actualización", "cada hora", "GitHub Actions, sin servidor")}
    ${metrica("Historial", "en el repositorio", "carpeta estado/, con cada versión en git")}
  </div>
  <p class="nota">Los umbrales se cambian en los archivos de la carpeta <code>config</code> de ${repo}; cada cambio crea una versión nueva de filtros. Las claves de las APIs son secretos del repositorio (Settings → Secrets and variables → Actions).</p>
  <h2>Consultas a las APIs</h2>
  ${d.consumo.length ? `<div class="tabla-scroll"><table><thead><tr><th>Fecha (UTC)</th><th>Fuente</th><th class="num">Consultas</th></tr></thead><tbody>
    ${d.consumo.map((r) => `<tr><td>${esc(r.fecha)}</td><td>${esc(r.fuente)}</td><td class="num">${r.usadas}</td></tr>`).join("")}</tbody></table></div>` : `<p class="nota">Todavía no se hizo ninguna consulta a APIs reales.</p>`}
  <h2>Competiciones</h2>
  <div class="tabla-scroll"><table><thead><tr><th>Competición</th><th>Tipo</th><th>Grupo</th><th>Confianza</th><th>Activa</th></tr></thead><tbody>
    ${d.competiciones.map((c) => `<tr><td>${esc(c.nombre)} <span class="nota">${esc(c.pais || "")}</span></td><td>${esc(c.tipo)}</td><td>${esc(c.grupo || "")}</td>
      <td>${pill(c.confianza, CONFIANZA[c.confianza])}</td><td>${c.activa ? pill("sí", "bien") : pill("no")}</td></tr>`).join("")}</tbody></table></div>
  <h2>Filtros <span class="nota">config/filtros.json</span></h2><pre>${esc(d.filtros)}</pre>
  <h2>Bankroll <span class="nota">config/bankroll.json</span></h2><pre>${esc(d.bankroll)}</pre>
  <h2>Temporadas</h2>
  <div class="tabla-scroll"><table><thead><tr><th>Nombre</th><th>Inicio</th><th>Fin</th><th class="num">Bankroll inicial</th></tr></thead><tbody>
    ${d.temporadas.map((t) => `<tr><td>${esc(t.nombre)} ${t.activa ? pill("activa", "bien") : ""}</td><td>${fechaHora(t.inicio)}</td><td>${fechaHora(t.fin)}</td><td class="num">${dinero(t.bankroll_inicial)}</td></tr>`).join("")}</tbody></table></div>
  <div class="tarjeta" style="margin-top:12px"><h3>Nueva temporada</h3>
    <p class="nota">Archiva la temporada actual con sus métricas y reinicia el bankroll virtual. No se borra nada.</p>
    <p>${comoHacer("temporada", [["valor", "nombre, por ejemplo Temporada 2"]])}</p></div>`;
  $("#vista").innerHTML = html;
}
