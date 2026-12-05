'use strict';
const $ = id => document.getElementById(id);
let config, state, macro, token = '', tune = null, mode = 'road', preferences = {};
let version = 0, builtVersion = -1, dirty = true, building = false, starting = false, stopped = false;
let context = '', timer, noticeTimer, buildError = '', completion = null, settingsKey = '';
let queue = Promise.resolve(), clearQueued = false;
let dashDemo = false, dashOnline = false, dashLastSignal = 0;
let dashMotion = null, dashFrame = null, speedUnit = 'mph';
const speedUnits = {mph:{factor:2.2369362920544,label:'MPH',description:'miles per hour'},
  kmh:{factor:3.6,label:'KM/H',description:'kilometers per hour'}};
let improveProblem = 'sliders';
let driveAssessment = null, assessmentContext = '', checkingDrive = false, driveCheckError = '';
let syncingSaved = false, savedSyncContext = '', syncRetryAt = 0, savedSyncError = '', syncStatus = '', autoCheckAt = 0;
let improvementOptionsMode = '';
let savedGarage = null, garageKey = '', garageLoading = false, garageLoadError = '';
let savedModsKey = '';
let errorRevision = '', errorLoading = false, reviewContext = '';
let pendingAction = '', cancelRequested = false, cancelPending = false, cancelError = '';
let captureChoice = null, captureIntroError = '', countdownFrame = null, countdownNumber = null;
const captureModes = {
  full:{title:'Full capture'}, tune:{title:'Tune capture'}, parts:{title:'Parts capture'}
};
let resumePending = false, resumeError = '';
let dismissedOperation = '', dismissAfterStop = false, lastCompletedApply = '', awaitingChoice = false;
let carPreferences = {}, feelPreferenceKey = '', feelBaselineId = '', feelPreferenceContext = '';
const segmentShapes = ['6,2 34,2 38,6 34,10 6,10 2,6', '35,12 39,8 39,34 35,38 31,34 31,16', '35,42 39,46 39,72 35,76 31,72 31,46', '6,74 30,74 34,78 30,82 6,82 2,78', '1,42 5,46 5,72 1,76 -3,72 -3,46', '1,8 5,12 5,34 1,38 -3,34 -3,12', '6,38 30,38 34,42 30,46 6,46 2,42'];
const segmentGlyphs = {'0':'abcdef','1':'bc','2':'abdeg','3':'abcdg','4':'bcfg','5':'acdfg','6':'acdefg','7':'abc','8':'abcdefg','9':'abcdfg','-':'g','N':'ceg','R':'eg',' ':'',};
const digitNodes = new Map();
const digitPoints = new Map();
let boostRange = null;
const boostSegmentCount = 36, boostStartAngle = 115, boostSweep = 270;
const tachSegments = 40;
const modeIcons = {road:'⌁', drift:'↝', drag:'⇈', rally:'⌇', offroad:'⋀', speed:'»'};
// The old shared preferences cannot be attributed to a particular car.
try { const saved = JSON.parse(localStorage.getItem('apex-car-feel-v2') || '{}'); carPreferences = saved.builds || {}; } catch {}
try { if (localStorage.getItem('apex-speed-unit-v1') === 'kmh') speedUnit = 'kmh'; } catch {}

function element(tag, className, text) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== undefined) el.textContent = text;
  return el;
}
function initDashboard() {
  for (const [id, count] of [['speed-display',3], ['power-display',4], ['torque-display',4], ['boost-display',3]]) {
    const digits = [];
    for (let i = 0; i < count; i++) {
      const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      svg.setAttribute('viewBox','-5 0 48 84'); svg.setAttribute('aria-hidden','true');
      const segments = segmentShapes.map(points => {
        const polygon = document.createElementNS(svg.namespaceURI, 'polygon');
        polygon.setAttribute('points', points); svg.append(polygon); return polygon;
      });
      if (id === 'boost-display' && i === count - 2) {
        svg.setAttribute('viewBox', '-5 0 53 84');
        const point = document.createElementNS(svg.namespaceURI, 'circle');
        point.setAttribute('cx', '44'); point.setAttribute('cy', '79'); point.setAttribute('r', '3');
        point.setAttribute('class', 'segment-point'); svg.append(point); digitPoints.set(id, point);
      }
      $(id).append(svg); digits.push(segments);
    }
    digitNodes.set(id, digits);
  }
  for (let i = 0; i < tachSegments; i++) {
    const curve = Math.min(i / (tachSegments - 1) / .78, 1);
    const bar = element('i'); bar.style.height = `${12 + 88 * (1 - (1 - curve) ** 2)}%`;
    $('tach-bars').append(bar);
  }
  for (let i = 0; i < boostSegmentCount; i++) {
    const start = boostStartAngle + (i + .12) / boostSegmentCount * boostSweep;
    const end = boostStartAngle + (i + .88) / boostSegmentCount * boostSweep;
    const point = (radius, angle) => {
      const radians = angle * Math.PI / 180;
      return `${(112 + radius * Math.cos(radians)).toFixed(2)} ${(134 + radius * Math.sin(radians)).toFixed(2)}`;
    };
    const bar = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    bar.setAttribute('d', `M${point(73,start)}L${point(97,start)}A97 97 0 0 1 ${point(97,end)}L${point(73,end)}A73 73 0 0 0 ${point(73,start)}Z`);
    $('boost-segments').append(bar);
  }
  for (const id of ['throttle-meter','brake-meter','handbrake-meter']) {
    for (let i = 0; i < 20; i++) $(id).append(element('i'));
  }
  for (const gear of ['R','N',1,2,3,4,5,6,7,8,9,10]) {
    const indicator = element('span', '', String(gear));
    indicator.dataset.gear = String(gear); indicator.setAttribute('aria-hidden', 'true');
    $('gear-strip').append(indicator);
  }
  $('telemetry-toggle').addEventListener('click', () => {
    $('telemetry-details').hidden = !$('telemetry-details').hidden;
    $('telemetry-toggle').setAttribute('aria-expanded', String(!$('telemetry-details').hidden));
    $('telemetry-toggle').textContent = $('telemetry-details').hidden ? 'More telemetry' : 'Less telemetry';
    renderDashboard();
  });
  $('dash-demo').addEventListener('click', () => { dashDemo = !dashDemo; renderDashboard(); });
  $('speed-unit-toggle').addEventListener('click', () => {
    speedUnit = speedUnit === 'mph' ? 'kmh' : 'mph';
    try { localStorage.setItem('apex-speed-unit-v1', speedUnit); } catch {}
    renderDashboard();
  });
  document.addEventListener('visibilitychange', () => {
    resetDashboardMotion();
    if (!document.hidden) renderDashboard();
  });
  // Demo data is confined to these instruments. It never enters car identity,
  // tune calculations, recordings or the game's telemetry receiver.
  setInterval(() => {
    if (dashDemo || dashOnline && performance.now() - dashLastSignal > 2200) renderDashboard();
  }, 120);
  renderDashboard();
}
function displayDigits(id, value, label) {
  const digits = digitNodes.get(id), decimal = value != null && String(value).includes('.');
  const text = value == null ? '-'.repeat(digits.length) : String(value).padStart(digits.length + Number(decimal), ' ').slice(-digits.length - Number(decimal));
  $(id).setAttribute('aria-label', `${label} ${value == null ? 'unavailable' : value}`);
  if ($(id).dataset.value === text) return;
  $(id).dataset.value = text;
  digitPoints.get(id)?.classList.toggle('lit', decimal);
  const glyphs = text.replace('.', '');
  digits.forEach((segments, index) => {
    const active = segmentGlyphs[glyphs[index]] || '';
    segments.forEach((segment, position) => segment.classList.toggle('lit', active.includes('abcdefg'[position])));
  });
}
function dashboardLive(now) {
  return !stopped && dashOnline && state?.status === 'live' && state.car &&
    now - dashLastSignal < 2200 && (state.age || 0) * 1000 + now - dashLastSignal < 3000;
}
function resetDashboardMotion() {
  if (dashFrame !== null) cancelAnimationFrame(dashFrame);
  dashFrame = null; dashMotion = null;
}
function advanceDashboardMotion(now) {
  const elapsed = Math.max(0, now - dashMotion.at);
  for (const [key, lag, precision] of [['speed',100,.01], ['rpm',70,1]]) {
    const target = dashMotion.target[key], current = dashMotion[key];
    const value = current == null || target == null ? target : current + (target - current) * (1 - Math.exp(-elapsed / lag));
    dashMotion[key] = value == null || Math.abs(target - value) <= precision ? target : value;
  }
  dashMotion.at = now;
}
function paintDashboardMotion() {
  const unit = speedUnits[speedUnit];
  const rpm = dashMotion?.rpm, speed = dashMotion?.speed;
  const value = speed == null ? null : Math.max(0, Math.min(999, speed * unit.factor));
  if (dashMotion) {
    // A small dead band stops one-digit flicker at rounding boundaries.
    if (value == null || value === 0 || dashMotion.speedInteger == null || Math.abs(value - dashMotion.speedInteger) >= .65) {
      dashMotion.speedInteger = value == null ? null : Math.round(value);
    }
  }
  displayDigits('speed-display', dashMotion?.speedInteger ?? null, `Speed in ${unit.description}`);
  $('tach-bars').setAttribute('aria-label', rpm == null ? 'Engine RPM unavailable' : `Engine ${Math.round(rpm)} RPM, reported limit ${dashMotion.redline ?? 'unavailable'}`);
  Array.from($('tach-bars').children).forEach((bar,i) => {
    bar.classList.toggle('lit', rpm != null && (i + 1) / tachSegments <= Math.min(1, rpm / dashMotion.topRpm));
  });
}
function animateDashboard(now) {
  dashFrame = null;
  if (!dashMotion || document.hidden) return;
  if (stopped || dashMotion.source === 'live' && !dashboardLive(now) || now - dashMotion.at > 500) {
    resetDashboardMotion(); renderDashboard(); return;
  }
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) { renderDashboard(); return; }
  advanceDashboardMotion(now); paintDashboardMotion();
  if (dashMotion.speed !== dashMotion.target.speed || dashMotion.rpm !== dashMotion.target.rpm) {
    dashFrame = requestAnimationFrame(animateDashboard);
  }
}
function updateDashboardMotion(car, source, topRpm, reduced, now) {
  if (!car) { resetDashboardMotion(); paintDashboardMotion(); return; }
  const target = {speed:Number.isFinite(car.speed) ? car.speed : null, rpm:Number.isFinite(car.rpm) ? car.rpm : null};
  const key = JSON.stringify([source, source === 'live' ? state?.generation : null, car.signature || car.car_id, topRpm, car.redline, speedUnit]);
  const reset = !dashMotion || key !== dashMotion.key || now - dashMotion.at > 500 ||
    Number.isFinite(car.timestamp) && car.timestamp < dashMotion.timestamp;
  if (reset || reduced) {
    resetDashboardMotion();
    dashMotion = {...target, target, key, at:now, source, topRpm, redline:car.redline};
  } else {
    // Smooth only the instruments; the original telemetry stays unchanged for tuning and recordings.
    advanceDashboardMotion(now); dashMotion.target = target;
    for (const field of ['speed','rpm']) if (target[field] == null || dashMotion[field] == null) dashMotion[field] = target[field];
  }
  dashMotion.timestamp = car.timestamp;
  paintDashboardMotion();
  if (!reduced && !document.hidden && dashFrame === null &&
      (dashMotion.speed !== target.speed || dashMotion.rpm !== target.rpm)) dashFrame = requestAnimationFrame(animateDashboard);
}
function renderDashboard() {
  if (!digitNodes.size) return;
  const now = performance.now(), live = dashboardLive(now);
  const freshCar = dashOnline && state?.car && ['live', 'paused'].includes(state.status) && state.age !== null && state.age <= 3;
  if (freshCar) dashDemo = false;
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const wave = reduced ? .9 : .72 + Math.sin(performance.now() / 1800) * .24;
  const demo = dashDemo && !live && !stopped;
  const car = live ? state.car : demo ? {speed: 46 + wave * 12, rpm: 8200 * wave, redline: 8000, gear: 5,
    power_kw: 250 * wave, torque_nm: 460 * wave, boost_psi: 24 * wave - 3, throttle: wave, brake: .04, clutch: 0, handbrake: 0, steer: -.24,
    g_force:{lateral:reduced ? -.72 : Math.sin(performance.now()/1500)*.8, longitudinal:.38, vertical:.02},
    temperatures:[181,185,194,191],slip:[.12,.15,.32,.28],slip_angle:[.22,.24,.37,.35],suspension:[.41,.53,.48,.57],
    current_lap:32.25,best_lap:64.2,last_lap:65.08,lap_number:2,race_position:3} : null;
  const usable = value => Number.isFinite(value) ? value : null;
  const redline = usable(car?.redline);
  const topRpm = redline && redline > 0 ? Math.max(9000, Math.ceil(redline / 1000) * 1000) : 9000;
  const source = live ? 'live' : demo ? 'demo' : 'standby';
  $('dashboard').dataset.source = source;
  $('dashboard').setAttribute('aria-label', demo ? 'Dashboard preview' : 'Digital dashboard');
  renderConnection(demo);
  $('dash-demo').setAttribute('aria-pressed', String(demo));
  $('dash-demo').disabled = !!freshCar;
  $('speed-unit').textContent = speedUnits[speedUnit].label;
  $('speed-unit-toggle').textContent = `Speed: ${speedUnits[speedUnit].label}`;
  const scaleKey = `${topRpm}:${redline}`;
  if ($('tach-scale').dataset.max !== scaleKey) {
    $('tach-scale').dataset.max = scaleKey;
    const tickStep = Math.max(1, Math.ceil(topRpm / 12000));
    const ticks = [];
    for (let value = 0; value <= topRpm / 1000; value += tickStep) {
      const tick = element('span', '', String(value));
      tick.dataset.zone = value * 1000 >= (redline || topRpm) * .92 ? 'red' : value * 1000 >= (redline || topRpm) * .78 ? 'amber' : 'green';
      tick.style.left = `${value * 100000 / topRpm}%`; ticks.push(tick);
    }
    $('tach-scale').replaceChildren(...ticks);
  }
  for (const [i, bar] of Array.from($('tach-bars').children).entries()) {
    const fraction = (i + 1) / tachSegments;
    bar.dataset.zone = fraction >= (redline || topRpm) / topRpm * .92 ? 'red' : fraction >= (redline || topRpm) / topRpm * .78 ? 'amber' : 'green';
  }
  updateDashboardMotion(car, source, topRpm, reduced, now);
  const gear = !Number.isInteger(car?.gear) ? null : car.gear === 0 ? 'R' : car.gear === 255 ? 'N' : car.gear >= 1 && car.gear <= 10 ? car.gear : null;
  $('gear-strip').setAttribute('aria-label', gear == null ? 'Gear unavailable' : `Gear ${gear}`);
  for (const indicator of $('gear-strip').children) {
    indicator.classList.toggle('active', indicator.dataset.gear === String(gear));
    indicator.hidden = indicator.dataset.gear === 'R' ? gear !== 'R' : Number(indicator.dataset.gear) > Math.max(7, Number(gear) || 0);
  }
  renderGForce(car?.g_force);
  if (!$('telemetry-details').hidden) renderExtraTelemetry(car);
  for (const [id, value, factor, label] of [['power-display',car?.power_kw,1.341022,'Power in horsepower'],['torque-display',car?.torque_nm,.737562,'Torque in pound feet']]) {
    displayDigits(id, usable(value) == null ? null : Math.max(-999, Math.min(9999, Math.round(value * factor))), label);
  }
  renderBoost(car, source);
  for (const id of ['throttle','brake','handbrake']) {
    const value = usable(car?.[id]);
    const percentage = value == null ? null : Math.round(Math.max(0, Math.min(1, value)) * 100);
    $(`${id}-value`).textContent = percentage == null ? '···' : `${percentage}%`;
    Array.from($(`${id}-meter`).children).forEach((bar,i) => bar.classList.toggle('lit', percentage != null && i < percentage / 5));
  }
}
function recordedTurbo() {
  const car = state?.car;
  // Parts identify the hardware; positive pressure alone could be a supercharger.
  // Saved evidence may drive a display, but never relaxes the separate Launch gate.
  if (!car?.signature) return false;
  const builds = [macro?.installed_build, macro?.recording?.installed_build, macro?.bundle?.installed_build]
    .filter(build => build?.identity?.[0] === car.signature && build.pi === car.pi)
    .sort((a,b) => (b.scanned_at || 0) - (a.scanned_at || 0));
  const text = value => String(value || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
  const isTurbo = value => /\bturbo(?:charger|chargers|charged)?\b/.test(value);
  const isAbsent = value => /\b(?:no turbo|without turbo|naturally aspirated|turbo removal)\b/.test(value);
  for (const build of builds) {
    const parts = (build.parts || []).filter(part => part.verified === true);
    const induction = parts.filter(part => /\b(?:engine|conversion|conversions|aspiration)\b/.test(text(part.category)));
    if (induction.some(part => isAbsent(text(part.name)) || /\bsupercharg/.test(text(part.name)))) return false;
    if (parts.some(part => {
    const category = text(part.category), name = text(part.name);
    if (isAbsent(name) || /\bsupercharg/.test(name) || !/\b(?:engine|conversion|conversions|aspiration)\b/.test(category)) return false;
    return isTurbo(name) || /\bengine\b/.test(category) && isTurbo(category);
    })) return true;
  }
  // Pressure evidence means observed boost, not a guessed turbo part. It is
  // collected over multiple real packets and remembered for this exact build.
  return car.boost_evidence?.signature === car.signature &&
    ['measured-boost','user-confirmed-turbo'].includes(car.boost_evidence.source);
}
function renderBoost(car, source) {
  const visible = source === 'demo' || recordedTurbo();
  $('boost-instrument').hidden = !visible;
  $('instrument-cluster').dataset.boost = String(visible);
  const raw = visible && Number.isFinite(car?.boost_psi) ? car.boost_psi : null;
  // Three numeric positions plus a separate vacuum sign. Above 99.9 PSI,
  // use whole PSI rather than dropping a leading digit or wrapping to zero.
  const rounded = raw == null ? null : Number(raw.toFixed(1));
  const formatted = rounded == null ? null : Math.abs(rounded).toFixed(Math.abs(rounded) < 100 ? 1 : 0);
  const value = formatted != null && formatted.replace('.', '').length <= 3 ? raw : null;
  displayDigits('boost-display', value == null ? null : formatted, 'Boost pressure in PSI');
  $('boost-display').setAttribute('aria-label', value == null ? 'Boost pressure in PSI unavailable' : `Boost pressure in PSI ${rounded.toFixed(1)}`);
  $('boost-sign').hidden = value == null || rounded >= 0;
  const key = JSON.stringify([source === 'demo' ? 'demo' : state?.car?.signature, state?.generation, macro?.installed_build?.id]);
  if (!boostRange || boostRange.key !== key || !visible) boostRange = {key,min:-10,max:20};
  if (value != null) {
    // Expand in labelled PSI steps and retain the range for this car/build.
    boostRange.min = Math.min(boostRange.min, Math.floor(value / 10) * 10);
    boostRange.max = Math.max(boostRange.max, Math.ceil(value / 10) * 10);
  }
  const {min,max} = boostRange, span = max - min, scaleKey = `${min}:${max}`;
  if ($('boost-scale').dataset.range !== scaleKey) {
    $('boost-scale').dataset.range = scaleKey;
    const ticks = [], step = Math.max(10, Math.ceil(span / 40) * 10);
    const values = [...new Set([min, ...Array.from({length:Math.ceil(span / step)}, (_,i) => Math.ceil(min / step) * step + i * step).filter(v => v > min && v < max), max])];
    for (const psi of values) {
      const angle = (boostStartAngle + (psi - min) / span * boostSweep) * Math.PI / 180;
      const tick = document.createElementNS('http://www.w3.org/2000/svg', 'text');
      tick.setAttribute('x', String(112 + 126 * Math.cos(angle)));
      tick.setAttribute('y', String(140 + 126 * Math.sin(angle)));
      tick.textContent = String(psi); ticks.push(tick);
    }
    $('boost-scale').replaceChildren(...ticks);
  }
  Array.from($('boost-segments').children).forEach((bar,i) => {
    const upper = min + (i + 1) / boostSegmentCount * span;
    bar.dataset.zone = upper > max * .85 ? 'red' : upper > max * .6 ? 'amber' : 'green';
    bar.classList.toggle('lit', value != null && upper <= value);
  });
}
function renderGForce(force) {
  const available = Number.isFinite(force?.lateral) && Number.isFinite(force?.longitudinal);
  $('g-dot').toggleAttribute('hidden', !available);
  $('g-circle').setAttribute('aria-label', available ? `Acceleration: lateral ${force.lateral.toFixed(2)} g, longitudinal ${force.longitudinal.toFixed(2)} g. Outer ring 2 g.` : 'G-force unavailable');
  if (!available) { $('g-total').textContent = '···'; return; }
  const magnitude = Math.hypot(force.lateral, force.longitudinal);
  // Preserve the actual numeric reading when the dot exceeds the 2g plot.
  const scale = 26 * Math.min(1, 2 / (magnitude || 1));
  $('g-dot').setAttribute('cx', String(80 + force.lateral * scale));
  $('g-dot').setAttribute('cy', String(72 - force.longitudinal * scale));
  $('g-total').textContent = `${magnitude.toFixed(2)}g`;
}
function renderExtraTelemetry(car) {
  const number = (value, decimals=0, suffix='') => Number.isFinite(value) ? value.toFixed(decimals) + suffix : '···';
  const percent = value => Number.isFinite(value) ? number(value * 100, 0, '%') : '···';
  const lapTime = seconds => Number.isFinite(seconds) && seconds > 0 ? `${Math.floor(seconds/60)}:${(seconds%60).toFixed(2).padStart(5,'0')}` : '···';
  $('wheel-values').replaceChildren(...['FL','FR','RL','RR'].map((wheel,i) => {
    const row = element('tr');
    row.append(...[wheel,number(car?.temperatures?.[i]),number(car?.slip?.[i],2),number(car?.slip_angle?.[i],2),percent(car?.suspension?.[i])].map(text => element('td','',text)));
    return row;
  }));
  const readings = [['Lateral G',number(car?.g_force?.lateral,2)],['Longitudinal G',number(car?.g_force?.longitudinal,2)],
    ['Vertical G',number(car?.g_force?.vertical,2)],['Steering',percent(car?.steer)],['Clutch',percent(car?.clutch)],['Handbrake',percent(car?.handbrake)],
    ['Current lap',lapTime(car?.current_lap)],['Last lap',lapTime(car?.last_lap)],['Best lap',lapTime(car?.best_lap)],
    ['Lap',car?.race_position > 0 ? number(car?.lap_number) : '···'],['Position',car?.race_position > 0 ? number(car.race_position) : '···']];
  $('extra-telemetry').replaceChildren(...readings.map(([label,value]) => {
    const row = element('div'); row.append(element('dt','',label),element('dd','',value)); return row;
  }));
}
function announce(text, error = false) {
  clearTimeout(noticeTimer);
  $('notice').textContent = text; $('notice').className = error ? 'error' : ''; $('notice').hidden = false;
  noticeTimer = setTimeout(() => { $('notice').hidden = true; }, 8000);
}
async function api(path, body) {
  const controller = new AbortController(), timeout = setTimeout(() => controller.abort(), 10000);
  try {
    const response = await fetch(path, {method: body === undefined ? 'GET' : 'POST', signal: controller.signal,
      headers: body === undefined ? {} : {'Content-Type': 'application/json', 'X-Companion-Token': token},
      body: body === undefined ? undefined : JSON.stringify(body)});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'APEX could not complete that action.');
    return data;
  } finally { clearTimeout(timeout); }
}
function mutate(action) { const pending = queue.catch(() => {}).then(action); queue = pending; return pending; }
function savePreferences() {
  if (!feelPreferenceKey) return;
  carPreferences[feelPreferenceKey] = {baseline_id:feelBaselineId, mode, values:preferences};
  try { localStorage.setItem('apex-car-feel-v2', JSON.stringify({builds:carPreferences})); } catch {}
}
function syncFeelPreferences() {
  const record = recordedForCurrentCar(), feel = record ? macro?.feel_context : null;
  const key = feel?.key || '', baseline = feel?.baseline_id || '';
  const contextKey = `${state?.car?.signature || 'offline'}|${key}|${baseline}`;
  if (contextKey === feelPreferenceContext) return false;
  feelPreferenceContext = contextKey; feelPreferenceKey = key; feelBaselineId = baseline;
  const saved = key ? carPreferences[key] : null;
  preferences = saved?.baseline_id === baseline ? saved.values || {} : {};
  mode = saved?.mode || feel?.saved?.mode || 'road';
  if (!saved && feel?.saved?.dials && config.drive_modes[feel.saved.mode]) {
    preferences = {[feel.saved.mode]:feel.saved.dials};
  }
  if (!config.drive_modes[mode]) mode = 'road';
  renderDials(); savePreferences();
  return true;
}
function dialValues() {
  const saved = preferences[mode] || {};
  return Object.fromEntries(config.drive_modes[mode].dials.map(d => [d.id, Number.isInteger(saved[d.id]) && saved[d.id] >= 0 && saved[d.id] <= 100 ? saved[d.id] : d.default]));
}
function disarm() {
  if (!token || clearQueued) return;
  clearQueued = true;
  mutate(() => api('/api/macro/clear', {})).catch(error => { buildError = error.message; }).finally(() => { clearQueued = false; });
}
function changed() {
  awaitingChoice = false;
  if (tune?.history_entry_id) { clearTimeout(noticeTimer); $('notice').hidden = true; }
  version++; dirty = true; buildError = '';
  if (tune || building || macro?.prepared) disarm();
  tune = null;
  if (macro) macro.prepared = null;
  clearTimeout(timer); timer = setTimeout(buildPreview, 350);
  savePreferences(); render();
}
function renderDials() {
  const definition = config.drive_modes[mode], values = dialValues();
  for (const button of $('modes').children) button.setAttribute('aria-pressed', String(button.dataset.mode === mode));
  $('dials').replaceChildren(...definition.dials.map(d => {
    const card = element('div', 'dial-card'); card.id = `card-${d.id}`;
    const heading = element('div', 'dial-heading'), label = element('label', '', d.label), output = element('output', '', String(values[d.id]));
    label.htmlFor = `dial-${d.id}`; output.id = `value-${d.id}`; output.htmlFor = label.htmlFor;
    heading.append(label, output);
    const input = element('input'); Object.assign(input, {type: 'range', id: label.htmlFor, min: '0', max: '100', step: '1', value: String(values[d.id])});
    input.setAttribute('aria-description', d.detail); input.style.setProperty('--fill', `${values[d.id]}%`);
    input.addEventListener('input', () => {
      if (!scanAcknowledged() || macro?.busy || starting) return;
      const value = Number(input.value); preferences[mode] = {...dialValues(), [d.id]: value};
      output.value = String(value); input.style.setProperty('--fill', `${value}%`);
      changed();
    });
    const ends = element('div', 'dial-ends'); ends.append(element('span', '', d.low), element('span', '', d.high));
    const track = element('div', 'dial-track'); track.id = `track-${d.id}`;
    const base = element('span', 'dial-base'); base.setAttribute('aria-hidden','true');
    const current = element('span', 'dial-current'); current.id = `current-${d.id}`; current.hidden = true; current.setAttribute('aria-hidden','true');
    track.append(base, current, input);
    card.append(heading, track, ends); return card;
  }));
}
function renderDialMarkers(synced) {
  const selected = dialValues(), feel = macro?.feel_context;
  for (const d of config.drive_modes[mode].dials) {
    const value = selected[d.id];
    const position = synced ? (feel?.current_mode === mode ? feel.current_dials?.[d.id] : feel?.at_baseline ? 50 : null) : null;
    const known = Number.isInteger(position) && position >= 0 && position <= 100;
    const marker = $(`current-${d.id}`), track = $(`track-${d.id}`);
    marker.hidden = !known;
    if (known) marker.style.left = `calc(${position}% + ${10-position*.2}px)`;
    track.style.setProperty('--gap-start',`${Math.min(known ? position : 50,value)}%`);
    track.style.setProperty('--gap-end',`${Math.max(known ? position : 50,value)}%`);
    $(`dial-${d.id}`).setAttribute('aria-valuetext',`${value} requested${known ? `; last verified ${position}` : ''}; recorded base 50`);
  }
}
async function buildPreview() {
  clearTimeout(timer); timer = null;
  if (!scanAcknowledged() || macro.busy || starting || syncingSaved || building || !dirty || stopped) return;
  const mine = version, recordId = macro.recording.id;
  const body = {recording_id: recordId, mode, dials: dialValues(), problem: improveProblem, signature: state.car?.signature || null, generation: state.generation, observed_at: macro.bundle?.scanned_at ?? null};
  dirty = false; building = true; render();
  try {
    const result = await mutate(() => mine === version ? api('/api/drive-tune', body) : null);
    if (!result || mine !== version || recordId !== macro.recording?.id) return;
    tune = result; builtVersion = mine; buildError = '';
    macro = await api('/api/macro');
  } catch (error) { if (mine === version) { buildError = error.message; tune = null; } }
  finally { building = false; render(); if (dirty) timer = setTimeout(buildPreview, 150); }
}
function currentValues() {
  return new Map((macro?.bundle?.pages || []).flatMap(p => p.fields).map(f => [f.id, f.value]));
}
function settledValue(field) {
  const adjustment = macro?.applied_tune_id && macro?.bundle?.complete && macro?.bundle?.id === tune?.recording_id && macro?.step_adjustments?.[field.id];
  return adjustment && adjustment.requested === field.value && adjustment.unit === field.unit && currentValues().get(field.id) === adjustment.value ? adjustment.value : field.value;
}
function updateCount() {
  if (!tune) return 0;
  const current = currentValues();
  return tune.settings.filter(f => settledValue(f) !== (current.has(f.id) ? current.get(f.id) : f.recorded)).length;
}
function scanAcknowledged() {
  const record = macro?.recording, bundle = macro?.bundle, car = state?.car;
  return !!(dashOnline && !macro?.requires_full_capture && record?.fresh && bundle?.complete && bundle.id === record.id && car
    && record.pi === car.pi && bundle.identity?.[0] === car.signature
    && bundle.identity[1] === state.generation && bundle.identity[2] === car.pi);
}
function currentDriveContext() {
  return JSON.stringify([state?.car?.signature, state?.generation, macro?.recording?.id, macro?.bundle?.scanned_at, mode]);
}
function savedContext() {
  return JSON.stringify([state?.car?.signature, state?.generation, macro?.bundle?.scanned_at,
    macro?.applied_tune_id, macro?.completion]);
}
async function syncSavedCar(force = false) {
  if (!state?.car || !dashOnline || !['live','paused'].includes(state.status) || macro?.busy || starting || building || syncingSaved) return;
  const mine = savedContext();
  if (!force && mine === savedSyncContext && Date.now() < syncRetryAt) return;
  syncingSaved = true; savedSyncContext = mine; savedSyncError = ''; render();
  try {
    const result = await api('/api/recording/sync', {signature:state.car.signature, generation:state.generation});
    if (mine !== savedContext()) return;
    const updated = await api('/api/macro');
    if (mine !== savedContext()) return;
    macro = updated; syncStatus = result.status || ''; savedSyncContext = savedContext();
    syncRetryAt = Infinity;
  } catch (error) {
    if (mine === savedContext()) { savedSyncError = 'Sync unavailable'; syncRetryAt = Date.now() + 15000; }
  } finally { syncingSaved = false; render(); }
}
function renderImprovementOptions() {
  if (improvementOptionsMode === mode) return;
  improvementOptionsMode = mode;
  const problems = config.improve_problems?.[mode] || (mode === 'drift' ? config.drift_problems : []) || [];
  $('improve-problem').replaceChildren(...problems.map(problem => {
    const option = element('option', '', problem.id === 'sliders' ? 'Choose an improvement' : problem.name);
    option.value = problem.id; return option;
  }));
}
async function checkDrive() {
  if (!scanAcknowledged() || macro.busy || starting || checkingDrive) return;
  const mine = currentDriveContext(); assessmentContext = mine;
  checkingDrive = true; autoCheckAt = Date.now() + 15000; driveCheckError = ''; render();
  try {
    const result = await api('/api/improve', {recording_id:macro.recording.id, signature:state.car.signature,
      generation:state.generation, observed_at:macro.bundle.scanned_at, mode});
    if (mine === currentDriveContext() && scanAcknowledged()) driveAssessment = result;
  } catch (error) { if (mine === currentDriveContext()) driveCheckError = error.message; }
  finally { checkingDrive = false; render(); }
}
function stageDriveTest() {
  if (!scanAcknowledged() || macro.busy || starting || assessmentContext !== currentDriveContext() || !driveAssessment?.problem) return;
  improveProblem = driveAssessment.problem;
  // The suggested experiment was checked at standard strength. Moving a
  // supported slider afterwards adjusts that pass, within the existing caps.
  preferences[mode] = {}; renderDials(); changed();
}
function renderImprove(acknowledged, busy) {
  if (assessmentContext !== currentDriveContext()) { driveAssessment = null; driveCheckError = ''; autoCheckAt = 0; }
  $('check-drive').disabled = busy || syncingSaved || checkingDrive || !state.car || !dashOnline;
  $('check-drive').parentElement.dataset.working = String(syncingSaved || checkingDrive);
  const hint = !dashOnline || !state.car ? 'Waiting for your car' : syncingSaved ? 'Syncing saved tune…'
    : savedSyncError || (acknowledged ? checkingDrive ? 'Checking drive…' : driveCheckError ? 'Drive check unavailable'
      : driveAssessment?.observations?.length ? 'Drive notes ready' : 'Synced · Listening to drive'
      : recordedForCurrentCar() || syncStatus === 'saved' ? 'Saved tune · Capture to verify' : 'New car · Capture to begin');
  if ($('sync-status').textContent !== hint) $('sync-status').textContent = hint;
  $('check-drive').title = savedSyncError || driveCheckError || 'Sync car and check drive';
  const unsupported = improveProblem !== 'sliders' && tune && !updateCount() && !building && !dirty;
  $('improve-basis').textContent = unsupported ? 'No supported change for this build.' : '';
  $('improve-basis').hidden = !$('improve-basis').textContent;
  $('drive-assessment').hidden = !acknowledged || !(driveAssessment?.observations?.length || driveAssessment?.problem);
  $('drive-finding').textContent = driveAssessment?.title || '';
  $('drive-evidence').textContent = driveAssessment
    ? [...(driveAssessment.observations || []).slice(0,2).map(item => item.text), driveAssessment.detail].filter(Boolean).join(' ') : '';
  $('stage-drive-test').hidden = !driveAssessment?.problem;
  $('stage-drive-test').disabled = busy || !acknowledged || improveProblem === driveAssessment?.problem;
  $('stage-drive-test').textContent = improveProblem === driveAssessment?.problem ? 'Test selected' : 'Stage gearing test';
}
function recordedForCurrentCar() {
  const record = macro?.recording, car = state?.car, bundle = macro?.bundle;
  if (!record || !car) return record || null;
  const identity = record.identity || (bundle?.id === record.id ? bundle.identity : null);
  return matchingInventory({...record, identity}, car, record) ? record : null;
}
function renderSettings() {
  const key = JSON.stringify([tune?.tune_id, macro?.bundle?.scanned_at, macro?.applied_tune_id, macro?.evidence?.[0]?.url]);
  if (key === settingsKey) return;
  settingsKey = key;
  $('copy').disabled = !tune;
  $('preview-summary').textContent = tune ? `${tune.settings.length} controls · ${updateCount()} changes` : '';
  const current = currentValues(), rows = []; let page = '';
  for (const field of tune?.settings || []) {
    if (page !== field.page) {
      page = field.page; const row = element('tr', 'scan-section'), cell = element('th', '', page); cell.colSpan = 4; row.append(cell); rows.push(row);
    }
    const display = value => value == null ? 'Not checked' : `${value.toFixed(field.decimals)} ${field.unit}`;
    const next = element('td', '', display(settledValue(field)));
    if (settledValue(field) !== field.value) next.append(element('small', 'step-note', `Requested ${display(field.value)}. Nearest game step applied.`));
    const row = element('tr'); row.append(element('td', '', field.label), element('td', '', display(field.recorded)), element('td', '', display(current.get(field.id))), next); rows.push(row);
  }
  $('settings-table').replaceChildren(...rows);
  $('record-evidence').replaceChildren(...(macro?.evidence || []).slice(0, 3).map(item => {
    const link = element('a', '', item.status === 'verified' ? 'Verified update report' : item.status === 'scanned' ? 'Recorded settings report' : 'Stopped operation report');
    link.href = item.url; link.target = '_blank'; link.rel = 'noopener'; return link;
  }));
}
function matchingInventory(build, car, record) {
  const current = car || record;
  if (!build || !current || build.pi !== current.pi) return null;
  const signature = car?.signature || record?.identity?.[0];
  if (signature && build.identity?.[0]) return build.identity[0] === signature ? build : null;
  // The server can associate an unbound saved header with this catalogue car
  // for display. Launch still requires a fresh, verified bundle identity.
  if (signature && build.context_signature) return build.context_signature === signature ? build : null;
  // Scans made before telemetry connected have no signature. Their car name
  // and PI must both match; equal PI alone cannot identify an installed build.
  const name = car?.catalog_name || (!car || record?.identity?.[0] === car.signature ? record?.car_name : null);
  const normalized = value => String(value || '').trim().replace(/\s+/g, ' ').toLowerCase();
  return name && normalized(name) === normalized(build.car_name) ? build : null;
}
async function refreshGarage() {
  if (garageLoading || stopped) return;
  garageLoading = true;
  try { savedGarage = await api('/api/garage'); garageLoadError = ''; }
  catch (error) { garageLoadError = error.message; }
  finally { garageLoading = false; renderGarage(); renderSavedMods(); }
}
function historyDate(stamp) { return new Date(stamp * 1000).toLocaleString([], {dateStyle:'medium',timeStyle:'short'}); }
function normalizedCarName(value) { return String(value || '').normalize('NFC').toLowerCase().replace(/[\s\p{Pd}\u00ad\u2212]/gu,''); }
function savedModCar() {
  const record = recordedForCurrentCar(), live = state?.car;
  const signature = live?.signature || record?.identity?.[0];
  const cars = savedGarage?.cars || [];
  if (signature) {
    const match = cars.find(car => car.mod_versions?.some(mod => mod.signature?.split(':')[0] === signature.split(':')[0]));
    if (match) return match;
  }
  const name = normalizedCarName(record?.car_name || live?.catalog_name);
  return name ? cars.find(car => normalizedCarName(car.name) === name) : null;
}
function compatibleSavedMod(entry) {
  const car = state?.car;
  return scanAcknowledged() && !macro?.busy && !starting && !building && entry.pi === car?.pi
    && (entry.signature ? entry.signature === car?.signature : normalizedCarName(entry.car_name) === normalizedCarName(macro?.recording?.car_name));
}
function modLabel(entry) { return `v${entry.version} · ${entry.label}`; }
function renderSavedMods() {
  const car = savedModCar(), current = car?.current_mod;
  const liveMatches = !state?.car || current && (current.signature ? current.signature === state.car.signature : current.pi === state.car.pi);
  $('setup-car').textContent = state?.car?.catalog_name || recordedForCurrentCar()?.car_name || state?.car?.game_short_name || car?.name || 'Waiting for your car';
  $('setup-mod-version').textContent = current && liveMatches ? `v${current.version}` : 'Not recorded';
  $('setup-mod-label').textContent = current && liveMatches ? `${current.label}${car.needs_scan ? ' · Unverified' : ''}` : '';
  $('setup-mod-label').hidden = !$('setup-mod-label').textContent;
  $('open-saved-mods').disabled = !car || macro?.busy || starting || building;
  const dialog = $('saved-mods-dialog');
  if (!dialog.open) return;
  const entries = (car?.mod_versions || []).slice(0,5);
  const key = JSON.stringify([savedGarage?.revision,car?.id,entries.map(e=>e.id),scanAcknowledged(),state?.car?.signature,macro?.busy,starting,building,garageLoadError]);
  if (key === savedModsKey) return;
  savedModsKey = key;
  $('saved-mods-car').textContent = car?.name || 'Saved mods';
  $('saved-mods-status').textContent = garageLoadError || (entries.length ? scanAcknowledged() ? 'Last five used' : 'Record this car to load a saved mod.' : 'No saved mods for this car.');
  function row(entry) {
    const item = element('div','saved-mod'), info = element('div');
    info.append(element('strong','',modLabel(entry)),element('span','helper',`PI ${entry.pi} · ${historyDate(entry.last_used)}`));
    const selected = current?.id === entry.id && liveMatches && !car.needs_scan;
    if (selected) info.append(element('span','helper','Current'));
    const load = element('button','secondary','Load mod'); load.disabled = !compatibleSavedMod(entry);
    load.title = load.disabled ? 'Record this car and build first.' : 'Stage this mod for Launch.';
    load.addEventListener('click',()=>{ dialog.close(); prepareSavedTune(entry.id); });
    item.append(info,load); return item;
  }
  $('saved-mods-list').replaceChildren(...entries.map(row));
  const base = car?.base_mod;
  $('saved-mods-base').replaceChildren(...(base && !entries.some(e=>e.id===base.id) ? [element('p','helper','Original base map'),row(base)] : []));
}
function openSavedMods() {
  if ($('open-saved-mods').disabled) return;
  savedModsKey = ''; $('saved-mods-dialog').showModal(); renderSavedMods(); refreshGarage();
}
async function viewSavedTune(id) {
  try {
    const entry = await api(`/api/garage/entries/${id}`);
    $('garage-tune-title').textContent = `${entry.car_name} / ${entry.label}`;
    $('garage-tune-meta').textContent = `PI ${entry.pi} · ${historyDate(entry.created)}${entry.kind === 'base' ? ' · First recorded settings for this build' : ''}`;
    const rows = [];
    for (const page of entry.snapshot.pages) {
      const heading = element('tr','scan-section'), cell = element('th','',page.title); cell.colSpan = 2; heading.append(cell); rows.push(heading);
      for (const field of page.fields) {
        const row = element('tr'); row.append(element('td','',field.label),element('td','',field.value == null ? 'Not recorded' : `${field.value.toFixed(field.decimals)} ${field.unit}`)); rows.push(row);
      }
    }
    $('garage-tune-values').replaceChildren(...rows);
    $('garage-detail').hidden = false;
    $('garage-detail').scrollIntoView({block:'nearest',behavior:'auto'});
  } catch (error) { announce(error.message,true); }
}
async function prepareSavedTune(id) {
  if (!scanAcknowledged() || macro.busy || starting) return;
  version++; const mine = version;
  dirty = false; clearTimeout(timer); timer = null; tune = null; building = true; render();
  try {
    const result = await mutate(() => api('/api/garage/restore', {entry_id:id,recording_id:macro.recording.id,signature:state.car.signature,generation:state.generation}));
    if (mine !== version) return;
    tune = result; builtVersion = mine; buildError = '';
    macro = await api('/api/macro');
    announce(`${result.label} prepared. Press Launch to apply and verify it.`);
  } catch (error) { if (mine === version) { buildError = error.message; announce(error.message,true); } }
  finally { building = false; render(); if (tune?.history_entry_id) { showView('drive'); $('apply').focus(); } }
}
function renderGarage() {
  $('garage-error').textContent = macro?.history_error || garageLoadError;
  $('garage-error').hidden = !$('garage-error').textContent;
  if (!savedGarage) return;
  const available = scanAcknowledged() && !macro?.busy && !starting && !building;
  const key = JSON.stringify([savedGarage.revision,available,state?.car?.signature,macro?.recording?.car_name]);
  if (key === garageKey) return;
  garageKey = key;
  const open = new Set(Array.from($('garage-cars').children).filter(el=>el.open).map(el=>el.dataset.car));
  $('garage-count').textContent = `${savedGarage.cars.length} ${savedGarage.cars.length === 1 ? 'car' : 'cars'}`;
  $('garage-empty').hidden = savedGarage.cars.length > 0;
  $('garage-cars').replaceChildren(...savedGarage.cars.map(car => {
    const group = element('details','garage-car'); group.dataset.car = car.id; group.open = open.has(car.id);
    const recent = car.mod_versions || car.entries.slice(0,5);
    const entries = car.base_mod && !recent.some(e=>e.id===car.base_mod.id) ? [...recent,car.base_mod] : recent;
    const summary = element('summary'); summary.append(element('span','',car.name),element('span','helper',`${recent.length} recent${car.needs_scan ? ' · Needs scan' : ''}`)); group.append(summary);
    for (const entry of entries) {
      const row = element('div','garage-entry'); row.dataset.kind = entry.kind;
      const info = element('div'), title = element('strong','',entry.version ? modLabel(entry) : entry.label);
      if (entry.id === (car.current_mod?.id || car.current_id)) title.append(element('span','garage-tag',car.needs_scan ? 'Last known' : 'Current'));
      info.append(title,element('span','helper',`PI ${entry.pi} · ${historyDate(entry.created)} · ${entry.settings_count} settings`));
      if (entry.context?.dials && Object.keys(entry.context.dials).length) {
        const definition = config?.drive_modes?.[entry.context.mode];
        const dials = definition?.dials || [];
        info.append(element('span','helper',dials.filter(d=>entry.context.dials[d.id]!=null).map(d=>`${d.label} ${entry.context.dials[d.id]}`).join(' · ')));
      }
      if (entry.kind === 'interrupted') {
        info.append(element('span','helper',entry.context.error || 'Record the car again.'));
        row.append(info);
      } else {
        const actions = element('div','garage-entry-actions');
        const view = element('button','quiet','View'); view.addEventListener('click',()=>viewSavedTune(entry.id));
        const restore = element('button','quiet','Prepare restore');
        restore.disabled = !compatibleSavedMod(entry);
        restore.title = restore.disabled ? 'Record this car and build first.' : 'Prepare these saved values for Launch.';
        restore.addEventListener('click',()=>prepareSavedTune(entry.id));
        actions.append(view,restore); row.append(info,actions);
      }
      group.append(row);
    }
    return group;
  }));
}
function showView(view) {
  $('drive-view').hidden = view !== 'drive'; $('cars-view').hidden = view !== 'cars'; $('errors-view').hidden = view !== 'errors';
  for (const name of ['drive','cars','errors']) {
    if (name === view) $(`nav-${name}`).setAttribute('aria-current','page');
    else $(`nav-${name}`).removeAttribute('aria-current');
  }
}
async function refreshErrors() {
  if (errorLoading) return;
  errorLoading = true;
  try {
    const data = await api('/api/errors');
    const reports = data.reports || [];
    $('errors-status').textContent = data.storage_error || (reports.length ? `${reports.length} review stops saved locally` : '');
    $('errors-empty').hidden = reports.length > 0;
    $('errors-export').hidden = !reports.length;
    const revision = JSON.stringify(reports.map(r=>[r.id,r.evidence_expired,r.attachments]));
    if (revision === errorRevision) return;
    errorRevision = revision;
    const open = new Set(Array.from($('errors-list').children).filter(e=>e.open).map(e=>e.dataset.report));
    $('errors-list').replaceChildren(...reports.map(report=>{
      const entry = element('details','error-entry'); entry.dataset.report=report.id; entry.open=open.has(report.id);
      const heading = element('summary');
      const title = element('span','error-title');
      title.append(element('strong','',report.car_name || 'Car not identified'),element('span','error-excerpt',report.message));
      heading.append(title,element('span','helper',historyDate(report.created)));
      entry.append(heading,element('p','error-message',report.message));
      const meta = element('div','error-meta');
      for(const value of [report.error_name,report.action==='apply'?'Tune update':`${report.record_mode || ''} recording`,report.page || report.phase,report.changed?'Settings may have changed':'No tuning changes reported']) if(value) meta.append(element('span','',value));
      entry.append(meta);
      const evidence = element('div','error-evidence');
      for(const file of report.attachments || []) {
        if(!/\.(png|jpg)$/.test(file.name)) continue;
        const figure=element('figure'),link=element('a'),img=element('img');
        link.href=file.url; link.target='_blank'; link.rel='noopener'; img.src=file.url; img.alt=file.role; img.loading='lazy';
        link.append(img);figure.append(link,element('figcaption','',file.role));evidence.append(figure);
      }
      entry.append(evidence);
      if (report.evidence_expired) entry.append(element('p','helper','Screenshots expired under the storage limit. The diagnostic report is still saved.'));
      else if (!(report.attachments || []).some(f=>f.role.includes('failure') || f.role==='failed frame')) entry.append(element('p','helper','The failed frame was not retained for this report.'));
      const actions=element('div','error-actions'),download=element('a','button-link','Export report'),details=element('a','button-link','Diagnostic JSON');
      download.href=`/api/errors/${report.id}/export.zip`;download.download='';details.href=`/api/errors/${report.id}`;details.target='_blank';details.rel='noopener';actions.append(download,details);entry.append(actions);
      return entry;
    }));
  } catch(error) { $('errors-status').textContent=error.message; }
  finally { errorLoading=false; }
}
function settleCompletedLaunch() {
  if (macro?.busy || macro?.progress?.phase !== 'done' || !macro.applied_tune_id || lastCompletedApply === macro.applied_tune_id) return;
  lastCompletedApply = macro.applied_tune_id;
  version++; builtVersion = -1; dirty = false; tune = null; buildError = '';
  improveProblem = 'sliders'; awaitingChoice = true; driveAssessment = null;
  clearTimeout(timer); timer = null;
  if (macro.prepared) disarm();
  macro.prepared = null; macro.prepared_tune_id = null;
}
function captureSeconds() {
  if (!macro?.busy || !dashOnline || cancelRequested) return 0;
  const deadline = macro.paused ? macro.resume_pending && macro.resume_ends_at : macro.countdown_ends_at;
  return deadline ? Math.max(0, Math.ceil(deadline - Date.now() / 1000)) : 0;
}
function updateCaptureCountdown(active) {
  if (!active) {
    if (countdownFrame !== null) cancelAnimationFrame(countdownFrame);
    countdownFrame = null; countdownNumber = null; return;
  }
  const seconds = captureSeconds();
  if (seconds !== countdownNumber) {
    countdownNumber = seconds;
    $('capture-seconds').textContent = `Starting in ${seconds} ${seconds === 1 ? 'second' : 'seconds'}`;
  }
  if (countdownFrame === null) countdownFrame = requestAnimationFrame(()=>{
    countdownFrame = null;
    if (captureSeconds() > 0 && $('capture-overlay').open) updateCaptureCountdown(true);
    else renderCaptureOverlay();
  });
}
function openCaptureChoice(selected) {
  if (!captureModes[selected] || !macro?.supported || macro.busy || starting || building) return;
  captureChoice = selected; captureIntroError = ''; cancelRequested = false;
  dismissedOperation = operationResultKey();
  dismissAfterStop = false;
  renderCaptureOverlay();
  $('capture-start').focus();
}
async function startCapture() {
  if (!captureChoice || starting || macro?.busy || !dashOnline) return;
  const selected = captureChoice;
  captureIntroError = ''; dismissedOperation = ''; dismissAfterStop = false;
  starting = true; pendingAction = 'scan'; cancelRequested = false; cancelError = ''; version++; tune = null; render();
  try {
    await mutate(async () => {
      if (cancelRequested) return;
      if (!macro.enabled) await api('/api/macro/enable', {enabled:true});
      if (cancelRequested) return;
      await api('/api/macro/scan', {record_mode:selected});
      captureChoice = null;
      if (cancelRequested) await api('/api/macro/stop', {});
    });
    await refresh();
  } catch (error) {
    captureIntroError = error.message;
    try { await refresh(); } catch {}
    if (!macro?.busy && !cancelRequested) captureChoice = selected;
  } finally {
    if (cancelRequested) captureChoice = null;
    starting = false; pendingAction = ''; render();
  }
}
function operationResultKey() {
  return JSON.stringify([macro?.operation_id, macro?.active_action, macro?.progress?.phase, macro?.error, macro?.completion]);
}
function operationMatchesCar() {
  const identity = macro?.operation_car?.identity;
  return !identity || !state?.car || identity[0] === state.car.signature && identity[1] === state.generation;
}
function renderCaptureOverlay() {
  const dialog = $('capture-overlay');
  if (macro?.busy && !starting) captureChoice = null;
  const intro = !!captureChoice && !starting && !macro?.busy;
  const counting = captureSeconds() > 0;
  const scope = captureChoice || macro?.active_record_mode || macro?.record_mode || 'full';
  const instructions = captureModes[scope] || captureModes.full;
  $('capture-start').hidden = !intro;
  $('capture-start').disabled = !dashOnline;
  $('capture-countdown').hidden = !counting;
  $('capture-progress').hidden = intro || counting;
  $('capture-count').hidden = intro || counting;
  $('capture-current').hidden = intro && !captureIntroError || counting;
  $('capture-warning').hidden = counting;
  updateCaptureCountdown(counting);
  if (intro) {
    $('capture-title').textContent = instructions.title;
    $('capture-car').textContent = state?.car?.catalog_name || recordedForCurrentCar()?.car_name || state?.car?.game_short_name || '';
    $('capture-current').textContent = captureIntroError;
    $('capture-warning').textContent = 'Switch to FH6 during the five-second countdown.';
    $('capture-continue').hidden = true;
    $('capture-close').disabled = false;
    $('capture-close').setAttribute('aria-label','Close dialog');
    $('capture-close').title = 'Close dialog';
    if (!dialog.open) dialog.showModal();
    return;
  }
  const resultKey = operationResultKey();
  const terminal = !starting && !macro?.busy && operationMatchesCar() && ['error','stopped'].includes(macro?.progress?.phase);
  if (!starting && !macro?.busy && dismissAfterStop) { dismissedOperation = resultKey; dismissAfterStop = false; }
  if (!starting && !macro?.busy && (!terminal || dismissedOperation === resultKey)) {
    if (dialog.open) dialog.close();
    cancelRequested = false; cancelError = ''; resumeError = ''; return;
  }
  const paused = macro?.paused === true;
  const phase = starting ? 'starting' : paused ? macro.progress?.resume_phase : macro.progress?.phase;
  const action = pendingAction || macro.active_action || (['checking','applying','verifying'].includes(phase) ? 'apply' : 'scan');
  const names = {starting:'Switch back to FH6',parts:'Recording installed parts',opening_tune:'Opening Custom Tuning',
    scanning:'Recording tune settings',compiling:'Saving your base map',checking:'Checking current settings',applying:'Applying your tune',verifying:'Verifying your tune',ready:'Finishing recording',done:'Finishing update'};
  $('capture-title').textContent = terminal ? 'Stopped for review' : cancelRequested ? cancelError ? 'Cancel needs attention' : 'Canceling operation' : !dashOnline ? 'Reconnecting to APEX' : counting ? paused ? 'Switch back to FH6' : 'Switch to FH6' : starting && action === 'scan' ? 'Preparing recording' : paused ? macro.resume_pending ? 'Switch back to FH6' : action === 'apply' ? 'Launch paused' : 'Recording paused' : names[phase] || 'Reading your build';
  $('capture-car').textContent = macro.operation_car?.car_name || macro.installed_build?.car_name || macro.recording?.car_name || '';
  $('capture-current').textContent = terminal ? macro.error || macro.status : cancelError || resumeError || (cancelRequested ? 'Waiting for the operation to stop. This pass cannot be resumed.' : !dashOnline ? 'Checking the helper connection. You can retry Cancel & exit.' : macro.status || 'Return to FH6.');
  const parts = phase === 'parts', count = macro.progress?.current || 0;
  const progress = $('capture-progress');
  if (['scanning','checking','applying','verifying','compiling'].includes(phase)) progress.value = count;
  else progress.removeAttribute('value');
  $('capture-count').textContent = parts ? `${count} installed parts recorded` : ['scanning','checking','applying','verifying','compiling'].includes(phase) ? `${count} / 9 tuning tabs` : '';
  $('capture-close').disabled = cancelPending;
  $('capture-close').setAttribute('aria-label',terminal ? 'Close dialog' : cancelError ? 'Retry cancellation' : 'Cancel operation');
  $('capture-close').title = terminal ? 'Close dialog' : 'Cancel operation';
  $('capture-continue').hidden = !paused || cancelRequested || counting;
  $('capture-continue').disabled = resumePending || macro.resume_pending || !dashOnline;
  $('capture-continue').textContent = macro.resume_pending ? 'Returning to FH6…' : 'Continue';
  $('capture-warning').textContent = terminal ? (macro.error_log_error || 'Saved in Errors.') : counting ? 'Switch to FH6.' : paused ? 'Your progress is saved. Continue when ready.' : 'Switching apps pauses this operation.';
  if (!dialog.open) dialog.showModal();
}
async function continueCapture() {
  if (resumePending || macro?.resume_pending || !macro?.paused || !dashOnline || cancelRequested) return;
  resumePending = true; resumeError = ''; renderCaptureOverlay();
  try { await api('/api/macro/continue', {}); await refresh(); }
  catch (error) { resumeError = error.message; }
  finally { resumePending = false; renderCaptureOverlay(); }
}
async function cancelCapture() {
  if (captureChoice && !starting && !macro?.busy) {
    captureChoice = null; captureIntroError = ''; renderCaptureOverlay(); return;
  }
  if (!starting && !macro?.busy) {
    dismissedOperation = operationResultKey();
    renderCaptureOverlay(); return;
  }
  if (cancelPending) return;
  dismissAfterStop = true;
  cancelRequested = true; cancelPending = true; cancelError = ''; renderCaptureOverlay();
  try { await api('/api/macro/stop', {}); await refresh(); }
  catch (error) { cancelError = error.message; }
  finally { cancelPending = false; renderCaptureOverlay(); }
}
function renderConnection(demo) {
  const car = state?.car;
  const name = car?.catalog_name || car?.game_short_name || (car ? `Car #${car.car_id}` : '');
  const fresh = dashOnline && car && ['live', 'paused'].includes(state.status) && state.age !== null && state.age <= 3;
  let phase = 'waiting', label = 'Waiting for FH6', message = 'Drive in FH6 to send the first live data.';
  if (stopped || (state && !dashOnline)) {
    phase = 'disconnected'; label = 'APEX disconnected'; message = 'Open APEX to check the receiver.';
  } else if (state?.status === 'error') {
    phase = 'error'; label = 'Connection needs attention'; message = state.error || label;
  } else if (fresh) {
    phase = 'live'; label = 'Connected to FH6';
    message = `${label} · ${name}${state.status === 'paused' ? ' (paused)' : ''}.`;
  } else if (demo) {
    phase = 'demo'; label = 'Demo preview'; message = 'Demo preview. Live connection is unverified.';
  } else if (state?.status === 'disconnected' || car) {
    phase = 'stale'; label = 'FH6 signal stale'; message = `Resume driving to refresh telemetry${name ? ` for ${name}` : ''}.`;
  }
  const status = $('connection'), result = $('connection-result');
  status.dataset.state = result.dataset.state = phase;
  status.className = `status ${phase}`;
  if (status.textContent !== label) status.textContent = label;
  if (result.textContent !== message) result.textContent = message;
  $('udp-port').textContent = state?.udp_port ?? config?.default_udp_port ?? 'Checking…';
  $('udp-host').textContent = state?.udp_host || '127.0.0.1';
  if (config?.invite_beta) $('car-name').textContent = fresh ? name : demo ? 'Dashboard preview' : 'Waiting for your car';
}

function initConnectionGuide() {
  const toggle = $('connection-toggle'), guide = $('connection-details');
  const dismissal = 'apex.connection-guide-dismissed';
  function show(open, focus = true) {
    guide.hidden = !open;
    toggle.setAttribute('aria-expanded', String(open));
    if (!open) {
      try { localStorage.setItem(dismissal, 'yes'); } catch {}
    }
    if (focus) (open ? guide : toggle).focus();
  }
  let firstRun = true;
  try { firstRun = localStorage.getItem(dismissal) !== 'yes'; } catch {}
  if (firstRun) show(true, false);
  toggle.addEventListener('click', () => show(guide.hidden));
  $('close-connection-setup').addEventListener('click', () => show(false));
}

function render() {
  if (!config || !macro || !state) return;
  const record = macro.recording, car = state.car, busy = macro.busy || starting;
  const acknowledged = scanAcknowledged();
  // A saved build does not disappear when its live-input validation expires.
  // Keep identity recognition separate from the stricter Launch gate.
  const recordMatches = !!recordedForCurrentCar();
  for (const key of Object.keys(captureModes)) $('capture-' + key).disabled = !macro.supported || busy || building;
  $('restore-selection').hidden = !tune?.history_entry_id;
  $('restore-label').textContent = tune?.history_entry_id ? tune.label : '';
  $('cancel-restore').disabled = busy;
  renderImprovementOptions();
  $('improve-problem').disabled = busy || !acknowledged;
  $('improve-problem').value = improveProblem;
  renderImprove(acknowledged, busy);
  $('car-name').textContent = recordMatches ? record.car_name : car?.catalog_name || car?.game_short_name || (car ? `Car #${car.car_id}` : 'Waiting for your car');
  renderDashboard();
  $('apply-speed').disabled = busy;
  $('apply-speed').textContent = macro.fast_apply !== false ? 'Updates: Fast' : 'Updates: Precise';
  $('apply-speed').setAttribute('aria-pressed', String(macro.fast_apply !== false));
  $('capability-count').textContent = record ? `${record.count} read` : '';
  $('capabilities').replaceChildren(...(record?.capabilities || []).map(group => {
    const row = element('div', 'capability-row'); row.append(element('span', '', group.name), element('strong', '', `${group.available}/${group.total} readable`)); return row;
  }));
  $('feel-panel').dataset.synced = String(acknowledged);
  for (const button of $('modes').children) button.disabled = busy || !acknowledged;
  $('reset-dials').disabled = busy || !acknowledged;
  $('feel-controls').disabled = busy || !acknowledged;
  for (const d of config.drive_modes[mode].dials) {
    const available = tune?.slider_status?.[d.id]?.available !== false;
    $(`card-${d.id}`).dataset.available = String(available);
    $(`dial-${d.id}`).disabled = busy || !acknowledged || !available;
    $(`dial-${d.id}`).setAttribute('aria-description', available ? d.detail : 'This pass has no recorded adjustments for this slider.');
  }
  const count = updateCount(), preparing = building || dirty && !!record;
  $('change-count').hidden = !acknowledged;
  $('change-count').textContent = preparing ? 'Preparing…' : tune ? `${count} changes` : '';
  $('preview-detail').textContent = acknowledged ? buildError || (tune?.warnings?.length && !tune.can_apply ? 'Record this setup again before launching.' : '') : '';
  $('preview-detail').hidden = !$('preview-detail').textContent;
  $('apply').disabled = !acknowledged || busy || preparing || !tune?.can_apply || macro.prepared_tune_id !== tune?.tune_id || builtVersion !== version || count === 0;
  const intended = improveProblem !== 'sliders' || Object.values(dialValues()).some(value => value !== 50) || tune?.history_entry_id;
  $('launch-bar').hidden = !acknowledged || busy || !(count > 0 || buildError || preparing && intended);
  $('change-count').textContent = preparing ? 'Preparing tune…' : buildError ? 'Review needed' : `${count} ${count === 1 ? 'change' : 'changes'} staged`;
  $('launch-context').textContent = tune?.history_entry_id ? 'Saved tune restore' : `${config.drive_modes[mode].name} · ${improveProblem !== 'sliders' ? 'Current tune test' : 'Recorded base + feel sliders'}`;
  const visibleOperation = busy || operationMatchesCar();
  const phase = visibleOperation ? macro.progress?.phase || 'idle' : 'idle';
  const phaseNames = {idle: 'Ready to record', paused:'Recording paused', starting:'Switch back to FH6', parts: 'Recording installed parts', opening_tune:'Opening Custom Tuning', compiling:'Saving your base map', parts_done:'✓ Parts saved', ready: macro.prepared ? 'Update ready' : record?.fresh ? 'Recording complete' : 'Ready to record', scanning: 'Recording your setup', checking: 'Checking current settings', applying: 'Applying settings', verifying: 'Verifying the update', done: '✓ Done', error: 'Stopped for review', stopped: 'Stopped'};
  $('operation').dataset.phase = phase;
  $('operation').hidden = !busy && !['error','stopped'].includes(phase);
  $('operation-title').textContent = starting ? 'Switch back to FH6' : phaseNames[phase] || phase;
  const partProgress = macro.progress?.total === null;
  const finished = !busy && ['done','parts_done'].includes(phase);
  $('operation-count').textContent = partProgress ? `${macro.progress?.current || 0} parts` : macro.progress?.current ? `${macro.progress.current} / 9` : '';
  $('operation-count').hidden = finished;
  $('operation-bar').hidden = partProgress || finished;
  $('operation-bar').value = macro.progress?.current || 0;
  $('operation-status').textContent = finished || phase === 'idle' && !busy ? '' : macro.status;
  $('operation-status').hidden = !$('operation-status').textContent;
  $('stop').hidden = !busy;
  $('operation-error').textContent = visibleOperation ? macro.error || macro.recording_error || '' : '';
  $('operation-error').hidden = !$('operation-error').textContent;
  document.title = phase === 'done' ? 'Done · APEX' : busy ? `${phaseNames[phase] || 'Working'} · APEX` : `${config.drive_modes[mode].name} · APEX`;
  renderSettings();
  renderDialMarkers(acknowledged);
  renderGarage();
  renderSavedMods();
  renderCaptureOverlay();
}
async function refresh() {
  if (config.invite_beta) {
    state = await api('/api/state');
    token = state.csrf_token;
    dashLastSignal = performance.now(); dashOnline = true;
    setManualProfiles(state.profiles);
    renderDashboard();
    return;
  }
  [state, macro] = await Promise.all([api('/api/state'), api('/api/macro')]); token = state.csrf_token;
  dashLastSignal = performance.now(); dashOnline = true;
  await syncSavedCar();
  const preferencesChanged = syncFeelPreferences();
  const nextContext = JSON.stringify([state.car?.signature, state.generation, macro.recording?.id, macro.recording?.fresh]);
  if (context !== nextContext || preferencesChanged) {
    context = nextContext; improveProblem = 'sliders';
    if (macro.busy) { version++; dirty = true; tune = null; buildError = ''; }
    else changed();
  }
  if (completion !== null && macro.completion > completion) refreshGarage();
  if (!macro.busy && ['error','stopped'].includes(macro.progress?.phase)) {
    const review = JSON.stringify([macro.bundle?.id,macro.error,macro.completion,macro.evidence?.[0]?.url]);
    if (review !== reviewContext) { reviewContext = review; refreshErrors(); }
  }
  settleCompletedLaunch();
  completion = macro.completion;
  render();
  if (scanAcknowledged() && !macro.busy && !starting && !checkingDrive && Date.now() >= autoCheckAt) checkDrive();
  if (dirty && scanAcknowledged() && !building && !macro.busy && !starting && !timer) timer = setTimeout(buildPreview, 150);
}
async function poll() {
  if (stopped) return;
  try { await refresh(); }
  catch {
    dashOnline = false;
    if (config && macro && state) render(); else renderDashboard();
    for (const key of Object.keys(captureModes)) $('capture-' + key).disabled = true;
    $('apply').disabled = true;
    $('improve-problem').disabled = true;
    $('change-count').hidden = true;
    renderCaptureOverlay();
  }
  if (!stopped) setTimeout(poll, state?.status === 'live' && dashOnline ? 100 : 600);
}
async function init() {
  initDashboard();
  const dashboardOptions = $('dashboard-options');
  const closeDashboardOptions = (restoreFocus = false) => {
    dashboardOptions.open = false;
    if (restoreFocus) $('dashboard-options-toggle').focus();
  };
  dashboardOptions.addEventListener('click', event => {
    if (event.target.closest('button')) closeDashboardOptions(true);
  });
  document.addEventListener('click', event => {
    if (dashboardOptions.open && !dashboardOptions.contains(event.target)) closeDashboardOptions();
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && dashboardOptions.open) {
      event.preventDefault(); closeDashboardOptions(true);
    }
  });
  dashboardOptions.addEventListener('focusout', event => {
    if (dashboardOptions.open && event.relatedTarget && !dashboardOptions.contains(event.relatedTarget)) closeDashboardOptions();
  });
  config = await api('/api/config');
  document.body.dataset.edition = config.invite_beta ? 'beta' : 'source';
  initConnectionGuide();
  $('quit').addEventListener('click', async () => { try { await api('/api/quit', {}); stopped = true; clearTimeout(timer); renderDashboard(); announce('APEX stopped. Use the launcher to start again.'); for (const el of document.querySelectorAll('button,input,fieldset')) el.disabled = true; } catch (error) { announce(error.message, true); } });
  if (config.invite_beta) {
    initManual(api, config.styles);
    await refresh(); poll();
    return;
  }
  $('nav-drive').addEventListener('click',()=>showView('drive'));
  $('nav-cars').addEventListener('click',()=>{ showView('cars'); refreshGarage(); });
  $('nav-errors').addEventListener('click',()=>{ showView('errors'); refreshErrors(); });
  $('capture-close').addEventListener('click', cancelCapture);
  $('capture-continue').addEventListener('click', continueCapture);
  $('capture-start').addEventListener('click', startCapture);
  $('open-saved-mods').addEventListener('click',openSavedMods);
  $('saved-mods-close').addEventListener('click',()=>{ $('saved-mods-dialog').close(); });
  $('capture-overlay').addEventListener('cancel', event => { event.preventDefault(); cancelCapture(); });
  window.addEventListener('pagehide', () => {
    if ((starting || macro?.busy) && token) fetch('/api/macro/stop', {method:'POST',keepalive:true,
      headers:{'Content-Type':'application/json','X-Companion-Token':token},body:'{}'}).catch(()=>{});
  });
  for (const selected of Object.keys(captureModes)) $('capture-' + selected).addEventListener('click', () => openCaptureChoice(selected));
  $('close-tune-detail').addEventListener('click',()=>{ $('garage-detail').hidden = true; });
  $('cancel-restore').addEventListener('click',()=>changed());
  refreshGarage(); setInterval(refreshGarage,5000);
  $('apply-speed').addEventListener('click', async () => {
    $('apply-speed').disabled = true;
    try { macro = await api('/api/macro/settings', {fast_apply: macro.fast_apply === false}); render(); }
    catch (error) { announce(error.message, true); await refresh(); }
  });
  $('improve-problem').addEventListener('change', () => { if (!scanAcknowledged()) return; improveProblem = $('improve-problem').value; changed(); });
  $('check-drive').addEventListener('click', async () => { await syncSavedCar(true); await checkDrive(); });
  $('stage-drive-test').addEventListener('click', stageDriveTest);
  if (!config.drive_modes[mode]) mode = 'road';
  $('modes').replaceChildren(...Object.entries(config.drive_modes).map(([key, def]) => {
    const button = element('button', 'mode-button'); button.dataset.mode = key;
    const icon = element('span', 'mode-icon', modeIcons[key] || ''); icon.setAttribute('aria-hidden', 'true');
    button.append(icon, element('span', '', def.name));
    button.addEventListener('click', () => { if (mode === key || !scanAcknowledged() || macro.busy || starting) return; mode = key; improveProblem = 'sliders'; renderDials(); changed(); }); return button;
  }));
  renderDials();
  $('reset-dials').addEventListener('click', () => { if (!scanAcknowledged() || macro.busy || starting) return; preferences[mode] = {}; renderDials(); changed(); });
  $('apply').addEventListener('click', async () => {
    if (!scanAcknowledged() || !tune || builtVersion !== version || building || dirty || !tune.can_apply || macro.prepared_tune_id !== tune.tune_id) return;
    const launchTuneId = tune.tune_id;
    dismissedOperation = ''; dismissAfterStop = false;
    starting = true; pendingAction = 'apply'; cancelRequested = false; cancelError = ''; render();
    try { await mutate(async () => { if (!cancelRequested) await api('/api/macro/apply', {tune_id:launchTuneId}); if (cancelRequested) await api('/api/macro/stop', {}); }); await refresh(); }
    catch (error) { announce(error.message, true); }
    finally { starting = false; pendingAction = ''; render(); }
  });
  // Stop bypasses the preview queue so it never waits for an in-flight calculation.
  $('stop').addEventListener('click', cancelCapture);
  $('copy').addEventListener('click', async () => {
    if (!tune) return;
    const applied = macro.applied_tune_id && tune.can_apply && updateCount() === 0;
    const text = `${tune.history_entry_id ? tune.label : config.drive_modes[mode].name} / ${tune.profile.name}\n${applied ? 'Verified applied values' : 'Requested values; FH6 may require the nearest available step'}\n\n` + tune.settings.map(f => `${f.page} / ${f.label}: ${settledValue(f).toFixed(f.decimals)} ${f.unit}`).join('\n');
    try { await navigator.clipboard.writeText(text); announce('Setup copied.'); } catch { announce('Clipboard unavailable. View the settings below instead.', true); }
  });
  await refresh(); poll();
}
init().catch(error => announce(`Could not open Drive mode: ${error.message}`, true));
