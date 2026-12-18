// Web estática: lee los JSON de ./data generados por el pipeline.
const TZ = "America/Lima";
const MODEL_LABEL = {
  dixon_coles: "Dixon-Coles (publicado)",
  elo: "Solo Elo",
  naive: "Ingenuo (frecuencias)",
  bookmaker: "Casas de apuestas",
};

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const pct = (p, d = 0) => `${(p * 100).toFixed(d)}%`;
const $ = (id) => document.getElementById(id);

async function load(name) {
  const res = await fetch(`data/${name}.json`, { cache: "no-cache" });
  if (!res.ok) throw new Error(`${name}.json: ${res.status}`);
  return res.json();
}

function fmtDate(iso, opts) {
  return new Intl.DateTimeFormat("es-PE", { timeZone: TZ, ...opts }).format(new Date(iso));
}

// ------------------------------------------------------------------ tabs
function setupTabs() {
  const buttons = document.querySelectorAll("#tabs button");
  const show = (view) => {
    buttons.forEach((b) => b.setAttribute("aria-selected", String(b.dataset.view === view)));
    document.querySelectorAll(".view").forEach((s) => (s.hidden = s.id !== view));
  };
  buttons.forEach((b) =>
    b.addEventListener("click", () => {
      history.replaceState(null, "", `#${b.dataset.view}`);
      show(b.dataset.view);
    }),
  );
  const fromHash = () => {
    const view = location.hash.slice(1);
    if (view && $(view)?.classList.contains("view")) show(view);
  };
  window.addEventListener("hashchange", fromHash);
  fromHash();
}

// ------------------------------------------------------------------ partidos
function renderMatches(pred) {
  const sel = $("f-league");
  for (const lg of pred.leagues) sel.insertAdjacentHTML("beforeend", `<option value="${esc(lg.id)}">${esc(lg.name)}</option>`);
  const draw = () => {
    const league = sel.value;
    const list = pred.matches.filter((m) => !league || m.league === league);
    if (!list.length) {
      $("matches").innerHTML = `<p class="empty">No hay partidos programados en los próximos 14 días.</p>`;
      return;
    }
    let html = "";
    let lastDay = "";
    for (const m of list) {
      const day = fmtDate(m.kickoff, { weekday: "long", day: "numeric", month: "long" });
      if (day !== lastDay) {
        html += `<h3 class="day">${esc(day)}</h3>`;
        lastDay = day;
      }
      html += matchCard(m);
    }
    $("matches").innerHTML = html;
  };
  sel.addEventListener("change", draw);
  draw();
}

function matchCard(m) {
  const p = m.probs;
  const seg = (cls, v, label) =>
    `<div class="${cls}" style="width:${(v * 100).toFixed(1)}%" title="${label}: ${pct(v, 1)}">${v >= 0.12 ? pct(v) : ""}</div>`;
  const market = m.market
    ? `<div class="market">Casas de apuestas: ${pct(m.market.home)} · ${pct(m.market.draw)} · ${pct(m.market.away)}</div>`
    : "";
  const factors = m.key_factors.length
    ? `<ul class="factors">${m.key_factors.map((f) => `<li>${esc(f)}</li>`).join("")}</ul>`
    : "";
  const notes = (m.notes || []).map((n) => `<div class="note">⚠️ ${esc(n)}</div>`).join("");
  const scores = m.top_scores.map(([s, v]) => `${esc(s)} <span class="muted">(${pct(v)})</span>`).join(" · ");
  return `<article class="card">
    <div class="match-head">
      <span class="teams">${esc(m.home)} <span class="muted">vs</span> ${esc(m.away)}</span>
      <span class="time">${fmtDate(m.kickoff, { hour: "2-digit", minute: "2-digit" })} · ${esc(m.league_name || m.league)}</span>
    </div>
    <div class="bar" role="img" aria-label="Local ${pct(p.home)}, empate ${pct(p.draw)}, visita ${pct(p.away)}">
      ${seg("h", p.home, "Local")}${seg("d", p.draw, "Empate")}${seg("a", p.away, "Visita")}
    </div>
    <div class="legend"><span>Gana ${esc(m.home)}</span><span>Empate</span><span>Gana ${esc(m.away)}</span></div>
    ${market}
    <div class="stats">
      <span>Goles esperados <b>${m.expected_goals.home.toFixed(2)} – ${m.expected_goals.away.toFixed(2)}</b></span>
      <span>Más de 2.5 goles <b>${pct(m.over_2_5)}</b></span>
      <span>Ambos anotan <b>${pct(m.btts)}</b></span>
      ${m.elo ? `<span>Elo <b>${m.elo.home} – ${m.elo.away}</b></span>` : ""}
    </div>
    ${factors}${notes}
    <details><summary>Marcadores más probables</summary><p class="stats">${scores}</p></details>
  </article>`;
}

// ------------------------------------------------------------------ rendimiento
function renderPerformance(perf) {
  let html = "";
  const live = perf.live;
  html += `<article class="card"><h2>Predicciones publicadas</h2>`;
  if (live && live.n) {
    const mt = live.metrics;
    html += `<p>Evaluadas <b>${live.n}</b> predicciones emitidas antes de cada partido.
      Log loss <b>${mt.log_loss}</b> · Brier <b>${mt.brier}</b> · RPS <b>${mt.rps}</b> ·
      Acierto del favorito <b>${pct(mt.accuracy)}</b></p>
      <table><thead><tr><th>Partido</th><th>Resultado</th><th>Local</th><th>Empate</th><th>Visita</th><th></th></tr></thead><tbody>
      ${live.recent
        .map(
          (r) => `<tr><td>${esc(r.home)} – ${esc(r.away)}<br><span class="muted">${fmtDate(r.kickoff, { day: "numeric", month: "short" })}</span></td>
          <td>${esc(r.score)}</td><td>${pct(r.probs.home)}</td><td>${pct(r.probs.draw)}</td><td>${pct(r.probs.away)}</td>
          <td class="${r.hit ? "hit" : "miss"}">${r.hit ? "✓" : "✗"}</td></tr>`,
        )
        .join("")}</tbody></table>`;
  } else {
    html += `<p class="muted">Aún no hay partidos jugados con una predicción registrada. Aparecerán aquí automáticamente.</p>`;
  }
  html += `</article>`;

  for (const lg of perf.leagues) {
    if (!lg.overall || !Object.keys(lg.overall).length) continue;
    const models = Object.keys(lg.overall);
    const best = models.reduce((a, b) => (lg.overall[a].log_loss <= lg.overall[b].log_loss ? a : b));
    html += `<article class="card"><h2>${esc(lg.league_name)}: backtest walk-forward</h2>
      <p class="muted">${lg.n_matches} partidos de las últimas temporadas, cada uno pronosticado solo con datos anteriores
      a su semana. Menor es mejor en log loss, Brier y RPS.${lg.excluded_without_odds ? ` Se excluyen ${lg.excluded_without_odds} partidos sin cuotas.` : ""}</p>
      <table><thead><tr><th>Modelo</th><th>Log loss</th><th>Brier</th><th>RPS</th><th>Acierto</th></tr></thead><tbody>
      ${models
        .map((m) => {
          const s = lg.overall[m];
          return `<tr class="${m === best ? "best" : ""}"><td>${MODEL_LABEL[m] || m}</td><td>${s.log_loss}</td><td>${s.brier}</td><td>${s.rps}</td><td>${pct(s.accuracy)}</td></tr>`;
        })
        .join("")}
      </tbody></table>
      <details><summary>Por temporada (log loss)</summary>
      <table><thead><tr><th>Temporada</th>${models.map((m) => `<th>${MODEL_LABEL[m] || m}</th>`).join("")}</tr></thead><tbody>
      ${lg.by_season.map((s) => `<tr><td>${esc(s.season)}</td>${models.map((m) => `<td>${s[m]?.log_loss ?? "–"}</td>`).join("")}</tr>`).join("")}
      </tbody></table></details>
      <h3>Calibración</h3>
      <p class="muted">Si los puntos están sobre la diagonal, cuando el modelo dice X&nbsp;% ocurre cerca del X&nbsp;% de las veces.</p>
      <div class="grid2">${Object.entries(lg.calibration)
        .map(([m, bins]) => `<div>${calibrationSvg(bins)}<div class="muted" style="text-align:center">${MODEL_LABEL[m] || m}</div></div>`)
        .join("")}</div>
    </article>`;
  }
  $("performance").innerHTML = html;
}

function calibrationSvg(bins) {
  const W = 300, H = 300, P = 34;
  const x = (v) => P + v * (W - P - 20);
  const y = (v) => H - P - v * (H - P - 10);
  const maxCount = Math.max(...bins.map((b) => b.count));
  const dots = bins
    .map((b) => `<circle cx="${x(b.predicted)}" cy="${y(b.observed)}" r="${3 + 6 * Math.sqrt(b.count / maxCount)}"
      fill="var(--accent)" fill-opacity="0.75"><title>Predicho ${pct(b.predicted, 1)} · Observado ${pct(b.observed, 1)} · n=${b.count}</title></circle>`)
    .join("");
  const ticks = [0, 0.25, 0.5, 0.75, 1]
    .map((t) => `<text x="${x(t)}" y="${H - P + 16}" text-anchor="middle">${t * 100}%</text>
      <text x="${P - 6}" y="${y(t) + 4}" text-anchor="end">${t * 100}%</text>`)
    .join("");
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Diagrama de calibración">
    <rect x="${P}" y="10" width="${W - P - 20}" height="${H - P - 10}" fill="none" stroke="var(--border)"/>
    <line x1="${x(0)}" y1="${y(0)}" x2="${x(1)}" y2="${y(1)}" stroke="var(--draw)" stroke-dasharray="4 4"/>
    ${ticks}${dots}
    <text x="${W / 2 + 10}" y="${H - 2}" text-anchor="middle">Probabilidad predicha</text>
  </svg>`;
}

// ------------------------------------------------------------------ equipos
function renderTeams(data) {
  const teams = data.teams;
  const sel = $("f-team");
  sel.innerHTML = `<option value="">Ranking Elo</option>` +
    [...teams].sort((a, b) => a.name.localeCompare(b.name)).map((t) => `<option>${esc(t.name)}</option>`).join("");
  const show = (name) => {
    sel.value = name;
    if (!name) {
      $("team-detail").innerHTML = "";
      $("team-list").innerHTML = `<article class="card"><table class="rank"><thead><tr><th>#</th><th>Equipo</th><th>Elo</th><th>Forma</th><th>Pts</th><th>Ataque</th><th>Defensa</th></tr></thead><tbody>
        ${teams
          .map((t) => `<tr class="team-row" data-team="${esc(t.name)}"><td>${t.elo_rank}</td><td style="text-align:left">${esc(t.name)}</td>
            <td>${Math.round(t.elo)}</td><td>${formChips(t.form)}</td><td>${t.season_record.points}</td>
            <td>${t.attack.toFixed(2)}</td><td>${t.defence.toFixed(2)}</td></tr>`)
          .join("")}</tbody></table>
        <p class="muted">Ataque y defensa son multiplicadores frente a un equipo medio: ataque &gt; 1 marca más de lo normal; defensa &lt; 1 recibe menos.</p></article>`;
      document.querySelectorAll(".team-row").forEach((r) => r.addEventListener("click", () => show(r.dataset.team)));
      return;
    }
    const t = teams.find((x) => x.name === name);
    $("team-list").innerHTML = "";
    const rec = (r) => `${r.won}G ${r.drawn}E ${r.lost}P · ${r.gf}:${r.ga}`;
    $("team-detail").innerHTML = `<article class="card">
      <h2>${esc(t.name)}</h2>
      <p>Elo <b>${Math.round(t.elo)}</b> (#${t.elo_rank}) · Forma ${formChips(t.form)}</p>
      <div class="grid2">
        <div><b>Temporada</b><br>${rec(t.season_record)} · ${t.season_record.points} pts</div>
        <div><b>De local</b><br>${rec(t.home_record)}</div>
        <div><b>De visita</b><br>${rec(t.away_record)}</div>
      </div>
      <h3>Evolución del Elo</h3>${eloSvg(t.elo_history)}
      <h3>Últimos partidos</h3>
      <table><tbody>${t.last_matches
        .map((m) => `<tr><td>${fmtDate(m.kickoff, { day: "numeric", month: "short", year: "numeric" })}</td>
          <td style="text-align:left">${m.venue === "home" ? "vs" : "en"} ${esc(m.opponent)}</td><td>${esc(m.score)}</td><td>${formChips(m.result)}</td></tr>`)
        .join("")}</tbody></table>
      <p><a href="#equipos" id="back">← Volver al ranking</a></p>
    </article>`;
    $("back").addEventListener("click", (e) => { e.preventDefault(); show(""); });
  };
  sel.addEventListener("change", () => show(sel.value));
  show("");
}

const formChips = (s) => [...(s || "")].map((c) => `<span class="chip ${c}">${{ W: "G", D: "E", L: "P" }[c]}</span>`).join("");

function eloSvg(hist) {
  if (hist.length < 2) return `<p class="muted">Sin historial suficiente.</p>`;
  const W = 900, H = 220, P = 40;
  const vals = hist.map((h) => h.elo);
  const lo = Math.min(...vals) - 10, hi = Math.max(...vals) + 10;
  const t0 = Date.parse(hist[0].date), t1 = Date.parse(hist.at(-1).date);
  const x = (d) => P + ((Date.parse(d) - t0) / (t1 - t0 || 1)) * (W - P - 10);
  const y = (v) => 10 + (1 - (v - lo) / (hi - lo)) * (H - P);
  const path = hist.map((h, i) => `${i ? "L" : "M"}${x(h.date).toFixed(1)},${y(h.elo).toFixed(1)}`).join("");
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Evolución del rating Elo">
    <path d="${path}" fill="none" stroke="var(--accent)" stroke-width="2"/>
    <text x="${P - 6}" y="${y(hi - 10) + 4}" text-anchor="end">${Math.round(hi - 10)}</text>
    <text x="${P - 6}" y="${y(lo + 10) + 4}" text-anchor="end">${Math.round(lo + 10)}</text>
    <text x="${P}" y="${H - 8}">${esc(hist[0].date)}</text>
    <text x="${W - 10}" y="${H - 8}" text-anchor="end">${esc(hist.at(-1).date)}</text>
  </svg>`;
}

// ------------------------------------------------------------------ inicio
async function main() {
  setupTabs();
  try {
    const [pred, perf, teams] = await Promise.all([load("predictions"), load("performance"), load("teams")]);
    $("disclaimer").textContent = pred.disclaimer;
    $("meta").textContent = `Actualizado: ${fmtDate(pred.generated_at, { dateStyle: "long", timeStyle: "short" })} (hora de Lima) · Modelo v${pred.model_version}`;
    renderMatches(pred);
    renderPerformance(perf);
    renderTeams(teams);
  } catch (err) {
    $("meta").textContent = `No se pudieron cargar los datos (${err.message}). Ejecuta el pipeline: python -m pipeline.run`;
  }
}
main();
