// Demo interactiva. La auditoría corre en el navegador: recalcula hashes
// con WebCrypto y consulta en directo Rekor (Sigstore), drand y Blockstream.
// Los cálculos replican los del repo (seed_management/): mismas
// serializaciones canónicas, mismos hashes.
"use strict";

const REKOR = "https://rekor.sigstore.dev/api/v1/log/entries/";
const DRAND = "https://api.drand.sh/public/";
const BTC = "https://blockstream.info/api/block-height/";
const DRAND_GENESIS = 1595431050, DRAND_PERIOD = 30;

let DATA = null;
const $ = (s, el = document) => el.querySelector(s);
const pct = (x, d = 1) => (x * 100).toLocaleString("es-ES", { minimumFractionDigits: d, maximumFractionDigits: d }) + " %";
const short = (h, n = 16) => h.slice(0, n) + "…";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ---------------------------------------------------------------- hashes
const hex = (buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
const fromHex = (h) => new Uint8Array(h.match(/../g).map((x) => parseInt(x, 16)));
const sha = async (algo, bytes) => hex(await crypto.subtle.digest(algo, bytes));
const utf8 = (s) => new TextEncoder().encode(s);

// json.dumps(obj, sort_keys=True, separators=(",", ":")) de Python.
function pyStr(s) {
  return JSON.stringify(s).replace(/[\u0080-￿]/g, (c) => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0"));
}
function canon(v) {
  if (v === null) return "null";
  if (Array.isArray(v)) return "[" + v.map(canon).join(",") + "]";
  if (typeof v === "object") return "{" + Object.keys(v).sort().map((k) => pyStr(k) + ":" + canon(v[k])).join(",") + "}";
  if (typeof v === "string") return pyStr(v);
  return String(v);
}
const recordDigest = (rec) => sha("SHA-256", utf8(canon(rec)));

function commitmentPayload(a) {
  const counts = Object.fromEntries(Object.entries(a.counts).sort());
  return utf8(canon({
    version: DATA.commitment_version, counts, job_id: a.job_id, circuit_seed: a.circuit_seed,
    block_hash: a.block_hash, backend_name: a.backend_name, num_qubits: a.num_qubits,
    depth: a.depth, shots: a.shots, salt: a.salt,
  }));
}
function seedInput(a) {
  const counts = Object.entries(a.counts).sort().map(([bs, c]) => `${bs}:${c}`).join("|");
  const c = utf8(counts), d = fromHex(a.drand_randomness_hex), b = fromHex(a.block_hash);
  const out = new Uint8Array(c.length + d.length + b.length);
  out.set(c, 0); out.set(d, c.length); out.set(b, c.length + d.length);
  return out;
}

// ------------------------------------------------------------- servicios
async function rekorEntry(uuid) {
  const r = await fetch(REKOR + uuid);
  if (!r.ok) throw new Error(`Rekor respondió ${r.status}`);
  const j = await r.json();
  const e = Object.values(j)[0];
  const body = JSON.parse(atob(e.body));
  return { hash: body.spec.data.hash.value, index: e.logIndex, time: new Date(e.integratedTime * 1000) };
}

// ------------------------------------------------------------ comprobaciones
// Cada una devuelve [ok, detalle]. Las que dependen del registro reciben
// el registro y su hash, para poder auditar también una copia manipulada.
const CHECKS = {
  async integrity(rec, digest) {
    const d = await recordDigest(rec);
    return [d === digest, `SHA-256 recalculado ${short(d)}`];
  },
  async rekorDecision(rec, digest) {
    const e = await rekorEntry(DATA.entry.rekor.uuid);
    const delay = (e.time - new Date(rec.decided_at)) / 1000;
    if (e.hash !== digest) return [false, `Rekor #${e.index} sella otro hash (${short(e.hash)})`];
    if (delay < -2 || delay > 120) return [false, `publicado ${Math.round(delay)} s después de la hora declarada`];
    return [true, `Rekor de producción #${e.index}, ${Math.max(0, Math.round(delay))} s después de decidir`];
  },
  async commitment() {
    const a = DATA.seed.audit_record;
    const d = await sha("SHA-256", commitmentPayload(a));
    return [d === a.commitment_sha256, `compromiso recalculado ${short(d)}`];
  },
  async rekorSeed() {
    const e = await rekorEntry(DATA.seed.rekor.uuid);
    return [e.hash === DATA.seed.audit_record.commitment_sha256, `Rekor #${e.index}, ${e.time.toISOString().slice(11, 19)} UTC`];
  },
  async bitcoin() {
    const a = DATA.seed.audit_record;
    const r = await fetch(BTC + a.block_height);
    const h = (await r.text()).trim();
    return [h === a.block_hash, `bloque #${a.block_height} · ${short(h)}`];
  },
  async drand() {
    const a = DATA.seed.audit_record;
    const r = await fetch(DRAND + a.drand_round);
    const j = await r.json();
    return [j.randomness === a.drand_randomness_hex, `ronda #${a.drand_round} · ${short(j.randomness)}`];
  },
  async order() {
    const a = DATA.seed.audit_record;
    const drandTime = new Date((DRAND_GENESIS + (a.drand_round - 1) * DRAND_PERIOD) * 1000);
    const seals = [...DATA.seed.tsa.map((t) => new Date(t.gen_time)), new Date(DATA.seed.rekor.integrated_time)];
    const last = new Date(Math.max(...seals));
    const t = (d) => d.toISOString().slice(11, 19);
    return [drandTime > last, `último sello ${t(last)} UTC · drand ${t(drandTime)} UTC`];
  },
  async seed() {
    const d = await sha("SHA-512", seedInput(DATA.seed.audit_record));
    return [d === DATA.seed.seed_bits_hex, `SHA-512(counts ‖ drand ‖ Bitcoin) = ${short(d)}`];
  },
  async sameSeed(rec) {
    const ok = rec.seed_id === DATA.seed.seed_id && rec.seed_commitment_sha256 === DATA.seed.audit_record.commitment_sha256;
    return [ok, ok ? `semilla ${rec.seed_id.slice(0, 8)}…` : `el registro declara la semilla ${rec.seed_id.slice(0, 8)}…, cuyo compromiso no es el sellado`];
  },
};

const AUDIT = [
  ["integrity", "El registro es coherente consigo mismo"],
  ["rekorDecision", "Se publicó en un registro público en el momento de decidir"],
  ["commitment", "El resultado cuántico es el que se comprometió"],
  ["rekorSeed", "Ese compromiso está en el registro público"],
  ["bitcoin", "Un bloque de Bitcoin eligió el circuito"],
  ["drand", "La baliza drand dio ese valor"],
  ["order", "Se selló antes de que existiera la ronda de drand"],
  ["seed", "La semilla sale de mezclar las tres fuentes"],
  ["sameSeed", "La decisión usó esa semilla"],
];
const FAIL = {
  integrity: "el registro no es coherente",
  rekorDecision: "no coincide con lo publicado en el registro público",
  sameSeed: "la semilla no es la sellada",
};

async function runChecks(list, ul, rec, digest) {
  ul.innerHTML = "";
  const results = [];
  for (const [key, label] of list) {
    const li = document.createElement("li");
    li.innerHTML = `<span class="ic wait">●</span><div><div class="t">${label}</div><div class="d">comprobando…</div></div>`;
    ul.appendChild(li);
    let ok, detail;
    try { [ok, detail] = await CHECKS[key](rec, digest); }
    catch (e) { ok = null; detail = `no se pudo consultar: ${e.message}`; }
    $(".ic", li).className = "ic " + (ok ? "ok" : ok === false ? "ko" : "wait");
    $(".ic", li).textContent = ok ? "✓" : ok === false ? "✗" : "?";
    $(".d", li).textContent = detail;
    results.push([key, ok]);
    await sleep(180);
  }
  return results;
}

// ------------------------------------------------------------------- UI
function tabs() {
  document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => show(b.dataset.step)));
}
function show(step) {
  document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("on", b.dataset.step === String(step)));
  document.querySelectorAll(".panel").forEach((p) => (p.hidden = p.dataset.panel !== String(step)));
}

// Vuela una copia de `fromImg` hasta encima de `toEl` (técnica FLIP).
function fly(fromImg, toEl, ms = 800) {
  return new Promise((done) => {
    const a = fromImg.getBoundingClientRect(), b = toEl.getBoundingClientRect();
    const f = document.createElement("img");
    f.src = fromImg.src;
    f.className = "flyer";
    Object.assign(f.style, { left: `${a.left}px`, top: `${a.top}px`, width: `${a.width}px`, height: `${a.height}px`, transition: "none" });
    document.body.appendChild(f);
    f.offsetHeight;
    f.style.transition = "";
    f.style.transitionDuration = `${ms}ms`;
    f.style.transform = `translate(${b.left - a.left}px, ${b.top - a.top}px) scale(${b.width / a.width})`;
    f.style.transformOrigin = "top left";
    setTimeout(() => { f.remove(); done(); }, REDUCED ? 0 : ms + 30);
  });
}

async function attack() {
  const c = DATA.case;
  const btn = $("#btn-attack");
  btn.disabled = true;
  btn.textContent = "Atacando…";
  $("#attack-conf").textContent = `· ${pct(c.attacked_conf)}`;
  const panel = $('[data-panel="1"]');
  panel.classList.add("attacked");
  const wait = (ms) => new Promise((r) => setTimeout(r, REDUCED ? 0 : ms));
  const showEl = (id) => $(id).classList.add("show");

  // 1. Aparece el patrón de ruido junto a Alice.
  showEl("#op-plus"); await wait(250);
  showEl("#fig-noise"); await wait(700);

  // 2. La foto de Alice se mueve al hueco del resultado.
  showEl("#op-eq");
  const inf = $("#fig-inf"), stack = $("#fig-inf .stack");
  inf.classList.add("show");
  inf.style.opacity = "0";
  await fly($("#fig-alice img"), stack);
  inf.style.opacity = "";

  // 3. El ruido vuela y se coloca encima de la foto, y se integra.
  await wait(200);
  await fly($("#fig-noise img"), stack);
  $("#inf-noise").classList.add("on");
  await wait(900);
  $("#inf-base").src = "assets/attacked.png";
  $("#inf-noise").classList.remove("on");
  await wait(600);

  // 4. El escáner analiza la foto infectada.
  $("#fig-inf .fscan").classList.add("on");
  await wait(1300);
  $("#fig-inf .fscan").classList.remove("on");

  // 5. Aparece Bob.
  showEl("#op-arrow"); await wait(250);
  showEl("#fig-bob"); await wait(1100);
  $("#attack-verdict").hidden = false;
  btn.disabled = false;
  btn.textContent = "Siguiente: la defensa →";
  btn.onclick = () => show(2);
}

// --------------------------------------------------------------- defensa
const loadImg = (src) => new Promise((ok, ko) => { const i = new Image(); i.onload = () => ok(i); i.onerror = ko; i.src = src; });
const REDUCED = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

// Patrón de ruido REAL de cada copia: (copia con ruido) − (foto infectada),
// a la resolución original de 64×64 y amplificado para que se vea.
async function noisePattern(base64px, noisySrc) {
  const img = await loadImg(noisySrc);
  const cv = document.createElement("canvas");
  cv.width = cv.height = 64;
  const ctx = cv.getContext("2d", { willReadFrequently: true });
  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(img, 0, 0, 64, 64);
  const noisy = ctx.getImageData(0, 0, 64, 64);
  const out = ctx.createImageData(64, 64);
  for (let p = 0; p < 64 * 64; p++) {
    const d = noisy.data[p * 4] - base64px[p];
    const k = Math.min(1, Math.abs(d) / 22);                    // intensidad del ruido en ese píxel
    const [r, g, b] = d >= 0 ? [34, 211, 238] : [139, 124, 246]; // cian aclara, violeta oscurece
    const mix = (from, to) => Math.round(from + (to - from) * k);
    out.data.set([mix(11, r), mix(15, g), mix(25, b), 165], p * 4);
  }
  ctx.putImageData(out, 0, 0);
  return cv;
}

function countUp(el, from, to, ms) {
  if (REDUCED) { el.textContent = to; return; }
  const t0 = performance.now();
  const step = (t) => {
    const k = Math.min(1, (t - t0) / ms);
    el.textContent = Math.round(from + (to - from) * (1 - Math.pow(1 - k, 3)));
    if (k < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

async function defend() {
  const c = DATA.case, s = DATA.seed, votes = c.votes;
  const btn = $("#btn-defend");
  btn.disabled = true;
  btn.textContent = "Aplicando el azar cuántico…";

  // Foto infectada a 64×64 en gris, base para extraer cada patrón.
  const base = await loadImg("assets/attacked.png");
  const bc = document.createElement("canvas");
  bc.width = bc.height = 64;
  const bctx = bc.getContext("2d", { willReadFrequently: true });
  bctx.imageSmoothingEnabled = false;
  bctx.drawImage(base, 0, 0, 64, 64);
  const bd = bctx.getImageData(0, 0, 64, 64).data;
  const basePx = new Uint8ClampedArray(64 * 64);
  for (let p = 0; p < 64 * 64; p++) basePx[p] = bd[p * 4];

  const th = $("#thumbs");
  th.innerHTML = "";
  const cells = [], cards = [], patterns = [];
  for (let i = 0; i < c.num_thumbs; i++) {
    const src = `assets/noisy_${String(i).padStart(2, "0")}.png`;
    const cell = document.createElement("div");
    cell.className = "cell";
    cell.innerHTML = `<img src="assets/attacked.png" alt=""><img class="res" src="${src}" alt="Copia ${i + 1} con ruido"><span class="vote">Alice</span>`;
    const pattern = await noisePattern(basePx, src);
    const card = new Image();
    card.src = pattern.toDataURL();
    card.alt = "";
    card.className = "ncard";
    patterns.push(pattern);
    cell.insertBefore(card, cell.querySelector(".vote"));
    th.appendChild(cell);
    cells.push(cell); cards.push(card);
  }
  const bar = document.createElement("div");
  bar.className = "scanbar";
  th.appendChild(bar);
  // El mazo muestra un patrón de ruido: de ahí salen las cartas.
  const deckCv = $("#noise-deck");
  deckCv.getContext("2d").drawImage(patterns[0], 0, 0);
  $("#noise-legend").hidden = false;

  const rows = [[c.source, "Alice", "la real", "var(--good)"], [c.target, "Bob", "la que busca el atacante", "var(--bad)"]];
  $("#bars").innerHTML = rows.map(([id, n, role, col]) => `
    <div class="row"><div class="top"><span><b>${n}</b> (#${id}) · ${role}</span><b class="num" data-to="${votes[id] || 0}">0</b></div>
    <div class="track"><div class="fill" style="background:${col}" data-w="${Math.max(((votes[id] || 0) / c.num_samples) * 100, 1)}"></div></div></div>`).join("");

  const at = (ms, fn) => setTimeout(fn, REDUCED ? 0 : ms);
  const copies = $("#copies");

  // 1. Aparecen las copias de la foto infectada.
  cells.forEach((cell, i) => at(i * 60, () => cell.classList.add("shown")));

  // 2. Se reparten las cartas de ruido desde el mazo, una sobre cada copia;
  //    al llegar, el ruido se funde con la foto.
  const DEAL0 = 1000, GAP = 190;
  at(DEAL0 - 50, () => {
    const deck = deckCv.getBoundingClientRect();
    cards.forEach((card, i) => {
      const r = card.getBoundingClientRect();
      const dx = deck.left + deck.width / 2 - (r.left + r.width / 2);
      const dy = deck.top + deck.height / 2 - (r.top + r.height / 2);
      const rot = (i % 2 ? 1 : -1) * (6 + (i * 5) % 8);
      card.style.transition = "none";
      card.style.transform = `translate(${dx}px, ${dy}px) scale(${deck.width / r.width}) rotate(${rot}deg)`;
    });
    th.offsetHeight;
    cards.forEach((card) => (card.style.transition = ""));
  });
  cards.forEach((card, i) => {
    at(DEAL0 + i * GAP, () => { cells[i].style.zIndex = String(200 + i); card.classList.add("flying", "dealt"); card.style.transform = "none"; });
    at(DEAL0 + i * GAP + 650, () => { card.classList.remove("flying"); cells[i].style.zIndex = ""; });
    at(DEAL0 + i * GAP + 850, () => cells[i].classList.add("done"));   // se funde
  });

  // 3. El escáner analiza las copias de una en una; cada una vota.
  const SCAN0 = DEAL0 + (c.num_thumbs - 1) * GAP + 1900, STEP = 330;
  bar.remove();
  let voted = 0;
  cells.forEach((cell, i) => {
    const sc = document.createElement("div");
    sc.className = "cscan";
    cell.appendChild(sc);
    at(SCAN0 + i * STEP, () => cell.classList.add("scanning"));
    at(SCAN0 + i * STEP + 420, () => { cell.classList.remove("scanning"); cell.classList.add("voted"); copies.textContent = ++voted; });
  });
  const SCAN_MS = (c.num_thumbs - 1) * STEP + 420;
  const end = SCAN0 + SCAN_MS + 350;
  at(end, () => { bar.classList.remove("on"); countUp(copies, c.num_thumbs, c.num_samples, 1100); });
  at(end + 200, () => {
    document.querySelectorAll(".fill").forEach((f) => (f.style.width = f.dataset.w + "%"));
    document.querySelectorAll(".num").forEach((n) => countUp(n, 0, +n.dataset.to, 1300));
  });
  at(end + 1500, () => {
    const xeb = s.xeb.toLocaleString("es-ES", { maximumFractionDigits: 2 });
    $("#seed-card").innerHTML = `<b>Azar de origen cuántico</b><br>semilla <code>${s.seed_id.slice(0, 8)}…</code> · ${s.audit_record.backend_name} · XEB ${xeb}<br>sellada en dos TSA y en Rekor #${s.rekor.log_index}`;
    const v = $("#defense-verdict");
    v.hidden = false;
    v.innerHTML = `<b>✓ El escáner recupera a Alice.</b> ${votes[c.source]} de ${c.num_samples} copias con ruido votan por ella. ¿Y si alguien hubiera trucado ese azar?`;
    btn.disabled = false;
    btn.textContent = "Siguiente: auditarlo →";
    btn.onclick = () => show(3);
  });
}

async function audit() {
  const b = $("#btn-audit");
  b.disabled = true;
  const res = await runChecks(AUDIT, $("#checks"), DATA.entry.record, DATA.entry.record_sha256);
  b.disabled = false;
  const v = $("#audit-verdict");
  const ok = res.every(([, r]) => r === true);
  const unknown = res.some(([, r]) => r === null);
  v.hidden = false;
  v.className = "verdict " + (ok ? "good" : unknown ? "" : "bad");
  v.innerHTML = ok ? "<b>✓ Auditoría superada.</b> Todo estaba sellado en público antes de usarse, y el azar sale de donde se dice."
    : unknown ? "<b>Algún servicio no respondió.</b> Vuelve a intentarlo en unos segundos." : "<b>✗ La auditoría falla.</b>";
  $("#audit-note").hidden = false;
}

async function tamper() {
  const kind = $('input[name="tamper"]:checked').value;
  const rec = structuredClone(DATA.entry.record);
  if (kind === "result") {
    rec.winning_label = DATA.case.target;
    rec.votes_per_label = { [DATA.case.target]: rec.num_samples };
  } else if (kind === "seed") {
    rec.seed_id = DATA.other_seed.seed_id;
    rec.seed_commitment_sha256 = DATA.other_seed.commitment_sha256;
  } else {
    rec.decided_at = new Date(new Date(rec.decided_at).getTime() - 3600e3).toISOString().replace("Z", "+00:00");
  }
  const digest = await recordDigest(rec); // el insider recalcula el hash para disimular
  const b = $("#btn-tamper");
  b.disabled = true;
  const list = AUDIT.filter(([k]) => ["integrity", "rekorDecision", "sameSeed"].includes(k));
  const res = await runChecks(list, $("#tamper-checks"), rec, digest);
  b.disabled = false;
  const failed = res.filter(([, r]) => r === false).map(([k]) => FAIL[k]);
  const v = $("#tamper-verdict");
  v.hidden = false;
  v.innerHTML = failed.length ? `<b>✗ Manipulación detectada.</b> Lo delata: ${failed.join("; ")}. El hash recalculado no sirve: el registro público selló el original en el momento de decidir.`
    : "<b>No se pudo completar la comprobación.</b> Vuelve a intentarlo.";
}

async function init() {
  DATA = await (await fetch("data/demo.json")).json();
  tabs();
  $("#btn-attack").onclick = attack;
  $("#btn-defend").onclick = defend;
  $("#btn-audit").onclick = audit;
  $("#btn-tamper").onclick = tamper;
}
init();
