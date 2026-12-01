// Tragaperras verificable. El resultado de cada giro es
//   SHA-256(semilla ‖ ronda de drand quicknet posterior a pulsar ‖ semilla del jugador ‖ nº de giro)
// traducido a tres rodillos con las reglas publicadas. "Verificar tirada"
// lo recalcula todo en el navegador y consulta Rekor, drand y Blockstream.
"use strict";

const REKOR = "https://rekor.sigstore.dev/api/v1/log/entries/";
const DRAND_MAIN = "https://api.drand.sh/public/";
const QUICK = "https://api.drand.sh/52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971/public/";
const QUICK_GENESIS = 1692803367, QUICK_PERIOD = 3;
const MAIN_GENESIS = 1595431050, MAIN_PERIOD = 30;
const BTC = "https://blockstream.info/api/block-height/";

// Reglas publicadas: un rodillo de 20 posiciones (igual para los tres) y la tabla de premios.
const STRIP = ["🍒","🍋","🔔","🍒","⭐","🍋","🍒","💎","🔔","🍋","🍒","⭐","🔔","🍋","🍒","7","🔔","⭐","🍋","🍒"];
const PAYS = [["7", 100], ["💎", 50], ["⭐", 20], ["🔔", 10], ["🍋", 5], ["🍒", 3]];

const $ = (s) => document.querySelector(s);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const hex = (buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
const fromHex = (h) => new Uint8Array(h.match(/../g).map((x) => parseInt(x, 16)));
const utf8 = (s) => new TextEncoder().encode(s);
const sha = async (algo, bytes) => new Uint8Array(await crypto.subtle.digest(algo, bytes));
const short = (h, n = 12) => h.slice(0, n) + "…";
const hhmmss = (d) => d.toISOString().slice(11, 19) + " UTC";

function pyStr(s) { return JSON.stringify(s).replace(/[\u0080-￿]/g, (c) => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0")); }
function canon(v) {
  if (v === null) return "null";
  if (Array.isArray(v)) return "[" + v.map(canon).join(",") + "]";
  if (typeof v === "object") return "{" + Object.keys(v).sort().map((k) => pyStr(k) + ":" + canon(v[k])).join(",") + "}";
  if (typeof v === "string") return pyStr(v);
  return String(v);
}

let DATA = null, n = 0, credits = 100, last = null;

// ----------------------------------------------------------------- resultado
async function outcome(seedHex, drandRandomness, playerSeed, spin) {
  const m = await sha("SHA-256", utf8(`${seedHex}|${drandRandomness}|${playerSeed}|giro:${spin}`));
  const dv = new DataView(m.buffer);
  return { material: hex(m), idx: [0, 1, 2].map((i) => dv.getUint32(4 * i) % STRIP.length) };
}
const symbols = (idx) => idx.map((i) => STRIP[i]);
function payout(sy) {
  if (sy[0] === sy[1] && sy[1] === sy[2]) return PAYS.find(([s]) => s === sy[0])[1];
  if (sy.filter((s) => s === "🍒").length === 2) return 1;
  return 0;
}

// ----------------------------------------------------------------- drand
async function quickRound(r) {
  const wait = quickTime(r).getTime() - Date.now() + 400;   // no pedirla antes de que exista
  if (wait > 0) await sleep(wait);
  for (let i = 0; i < 20; i++) {
    const res = await fetch(QUICK + r, { cache: "no-store" });
    if (res.ok) return res.json();
    await sleep(700);
  }
  throw new Error("drand no respondió");
}
const quickTime = (r) => new Date((QUICK_GENESIS + (r - 1) * QUICK_PERIOD) * 1000);

// ----------------------------------------------------------------- rodillos
const symHtml = (s) => `<div class="sym${s === "7" ? " seven" : ""}">${s}</div>`;
function reelsSpin() {
  document.querySelectorAll(".reel").forEach((r, i) => {
    r.classList.remove("stopped"); r.classList.add("spinning");
    r.querySelector(".strip").innerHTML = [...STRIP.slice(i * 3), ...STRIP.slice(0, 6)].slice(0, 6).map(symHtml).join("");
  });
}
async function reelsStop(sy) {
  const reels = document.querySelectorAll(".reel");
  for (let i = 0; i < 3; i++) {
    await sleep(450);
    reels[i].classList.remove("spinning"); reels[i].classList.add("stopped");
    reels[i].querySelector(".strip").innerHTML = symHtml(sy[i]);
  }
}

// ----------------------------------------------------------------- girar
async function spin() {
  const btn = $("#btn-spin");
  btn.disabled = true; $("#btn-verify").disabled = true;
  $("#checks").innerHTML = ""; $("#verdict").hidden = true; $("#win").textContent = " "; $("#win").className = "win";
  const seed = DATA.seeds[n % DATA.seeds.length];
  const player = $("#player-seed").value.trim() || "jugador";
  const cheat = $("#cheat").checked;
  credits -= 1; $("#credits").textContent = credits;
  reelsSpin();
  const t0 = new Date();
  const target = Math.floor((t0.getTime() / 1000 - QUICK_GENESIS) / QUICK_PERIOD) + 2;   // primera ronda posterior a pulsar
  $("#status").textContent = `Esperando la ronda ${target} de drand (sale cada 3 s)…`;
  try {
    const d = await quickRound(target);
    const real = await outcome(seed.seed_bits_hex, d.randomness, player, n);
    let shown = real.idx.slice();
    if (cheat) {   // el casino tramposo te enseña otro símbolo en el tercer rodillo
      let k = (shown[2] + 1) % STRIP.length;
      while (STRIP[k] === STRIP[shown[2]]) k = (k + 1) % STRIP.length;
      shown[2] = k;
    }
    const sy = symbols(shown);
    await reelsStop(sy);
    const pay = payout(sy);
    credits += pay; $("#credits").textContent = credits;
    $("#win").textContent = pay ? `¡Premio! +${pay} créditos` : "Sin premio";
    $("#win").className = "win " + (pay ? "yes" : "no");
    last = { spin: n, t0, seed, player, drand_round: target, drand_randomness: d.randomness, shown, cheat };
    $("#spin-data").textContent = [
      `giro: ${n + 1}`, `pulsado: ${t0.toISOString()}`,
      `semilla revelada: ${seed.seed_id} (posición ${seed.position} del orden publicado)`,
      `ronda drand quicknet: ${target} · ${d.randomness}`,
      `tu semilla de jugador: ${player}`, `material = SHA-256(semilla|drand|jugador|giro:${n}) = ${real.material}`,
      `rodillos mostrados: ${shown.join(", ")} → ${sy.join(" ")}`].join("\n");
    $("#status").textContent = `Ronda ${target} de drand recibida. Ya puedes verificar.`;
    $("#btn-verify").disabled = false;
    n += 1; $("#spin-no").textContent = `Giro ${n + 1}`;
  } catch (e) {
    $("#status").textContent = "No se pudo obtener la ronda de drand. Vuelve a girar.";
    document.querySelectorAll(".reel").forEach((r) => r.classList.remove("spinning"));
  }
  btn.disabled = false;
}

// ----------------------------------------------------------------- verificar
async function rekorEntry(uuid) {
  const j = await (await fetch(REKOR + uuid)).json();
  const e = Object.values(j)[0];
  return { hash: JSON.parse(atob(e.body)).spec.data.hash.value, index: e.logIndex, time: new Date(e.integratedTime * 1000) };
}

const CHECKS = [
  ["La semilla estaba comprometida en un registro público antes de jugar", async (L) => {
    const a = L.seed.audit_record;
    const payload = utf8(canon({ version: DATA.commitment_version, counts: Object.fromEntries(Object.entries(a.counts).sort()),
      job_id: a.job_id, circuit_seed: a.circuit_seed, block_hash: a.block_hash, backend_name: a.backend_name,
      num_qubits: a.num_qubits, depth: a.depth, shots: a.shots, salt: a.salt }));
    const c = hex(await sha("SHA-256", payload));
    const e = await rekorEntry(L.seed.rekor.uuid);
    const ok = c === a.commitment_sha256 && e.hash === c && e.time < L.t0;
    return [ok, `Rekor #${e.index}, ${e.time.toISOString().slice(0, 10)} ${hhmmss(e.time)}: antes de tu giro`];
  }],
  ["La semilla sale del ordenador cuántico de IBM y de dos balizas públicas", async (L) => {
    const a = L.seed.audit_record;
    const [dm, bh] = await Promise.all([(await fetch(DRAND_MAIN + a.drand_round)).json(), (await fetch(BTC + a.block_height)).text()]);
    const counts = Object.entries(a.counts).sort().map(([b, c]) => `${b}:${c}`).join("|");
    const inp = new Uint8Array([...utf8(counts), ...fromHex(dm.randomness), ...fromHex(bh.trim())]);
    const s = hex(await sha("SHA-512", inp));
    const ok = dm.randomness === a.drand_randomness_hex && bh.trim() === a.block_hash && s === L.seed.seed_bits_hex;
    return [ok, `${a.backend_name}, XEB ${a.xeb_score.toFixed(2)} · SHA-512(resultados ‖ drand ‖ Bitcoin) = ${short(s)}`];
  }],
  ["Era la siguiente semilla del orden publicado", async (L) => {
    const exp = DATA.seeds[L.spin % DATA.seeds.length];
    return [exp.seed_id === L.seed.seed_id, `posición ${L.seed.position} de la lista publicada · giro ${L.spin + 1}`];
  }],
  ["La ronda de drand es posterior a pulsar «Girar» y su valor es el publicado", async (L) => {
    const d = await (await fetch(QUICK + L.drand_round, { cache: "no-store" })).json();
    const t = quickTime(L.drand_round);
    return [d.randomness === L.drand_randomness && t > L.t0, `ronda ${L.drand_round} a las ${hhmmss(t)}; pulsaste a las ${hhmmss(L.t0)}`];
  }],
  ["Recalculando con las reglas publicadas sale exactamente tu resultado", async (L) => {
    const r = await outcome(L.seed.seed_bits_hex, L.drand_randomness, L.player, L.spin);
    const ok = r.idx.every((v, i) => v === L.shown[i]);
    return [ok, ok ? `${symbols(r.idx).join(" ")} · coincide con lo que viste`
                   : `te mostraron ${symbols(L.shown).join(" ")}, pero los datos dan ${symbols(r.idx).join(" ")}`];
  }],
];

async function verify() {
  if (!last) return;
  const b = $("#btn-verify"); b.disabled = true;
  const ul = $("#checks"); ul.innerHTML = "";
  const results = [];
  for (const [label, fn] of CHECKS) {
    const li = document.createElement("li");
    li.innerHTML = `<span class="ic wait">●</span><div><div class="t">${label}</div><div class="d">comprobando…</div></div>`;
    ul.appendChild(li);
    let ok, detail;
    try { [ok, detail] = await fn(last); } catch (e) { ok = null; detail = `no se pudo consultar: ${e.message}`; }
    li.querySelector(".ic").className = "ic " + (ok ? "ok" : ok === false ? "ko" : "wait");
    li.querySelector(".ic").textContent = ok ? "✓" : ok === false ? "✗" : "?";
    li.querySelector(".d").textContent = detail;
    results.push(ok);
    await sleep(160);
  }
  const v = $("#verdict"); v.hidden = false;
  if (results.every((r) => r === true)) {
    v.className = "verdict good";
    v.innerHTML = "<b>✓ Tirada limpia.</b> El resultado estaba fijado antes de jugar y nadie pudo cambiarlo.";
  } else if (results.some((r) => r === false)) {
    v.className = "verdict bad";
    v.innerHTML = "<b>✗ Manipulación detectada.</b> Lo que te mostró el casino no coincide con los registros públicos.";
  } else {
    v.className = "verdict";
    v.innerHTML = "<b>Algún servicio no respondió.</b> Vuelve a verificar en unos segundos.";
  }
  b.disabled = false;
}

// ----------------------------------------------------------------- inicio
function rules() {
  const pays = PAYS.map(([s, p]) => `<tr><td>${s} ${s} ${s}</td><td>${p} créditos</td></tr>`).join("") +
    `<tr><td>dos 🍒</td><td>1 crédito</td></tr>`;
  $("#rules").innerHTML = `<p class="note">Cada rodillo usa 4 bytes del material: posición = número mod 20.</p>
    <div class="strips">${STRIP.join(" ")}</div><table class="rules-table">${pays}</table>`;
}

async function init() {
  DATA = await (await fetch("data/casino_seeds.json")).json();
  const rnd = crypto.getRandomValues(new Uint8Array(8));
  $("#player-seed").value = "jugador-" + hex(rnd);
  document.querySelectorAll(".reel .strip").forEach((s, i) => (s.innerHTML = symHtml(["7", "💎", "7"][i])));
  rules();
  $("#btn-spin").onclick = spin;
  $("#btn-verify").onclick = verify;
}
init();
