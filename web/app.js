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

function attack() {
  const c = DATA.case;
  $("#attack-conf").textContent = `${pct(c.attacked_conf)} de confianza`;
  $('[data-panel="1"]').classList.add("attacked");
  const b = $("#btn-attack");
  b.textContent = "Siguiente: la defensa →";
  b.onclick = () => show(2);
}

function defend() {
  const c = DATA.case, s = DATA.seed;
  const th = $("#thumbs");
  th.innerHTML = "";
  for (let i = 0; i < c.num_thumbs; i++) {
    const img = document.createElement("img");
    img.src = `assets/noisy_${String(i).padStart(2, "0")}.png`;
    img.alt = "Copia con ruido";
    img.style.animationDelay = `${i * 0.07}s`;
    th.appendChild(img);
  }
  const votes = c.votes;
  const rows = [[c.source, "Alice", "la real", "var(--good)"], [c.target, "Bob", "la que busca el atacante", "var(--bad)"]];
  $("#bars").innerHTML = rows.map(([id, n, role, col]) => `
    <div class="row"><div class="top"><span><b>${n}</b> (#${id}) · ${role}</span><b>${votes[id] || 0}</b></div>
    <div class="track"><div class="fill" style="background:${col}" data-w="${Math.max(((votes[id] || 0) / c.num_samples) * 100, 1)}"></div></div></div>`).join("");
  requestAnimationFrame(() => setTimeout(() => document.querySelectorAll(".fill").forEach((f) => (f.style.width = f.dataset.w + "%")), 600));
  const xeb = s.xeb.toLocaleString("es-ES", { maximumFractionDigits: 2 });
  $("#seed-card").innerHTML = `<b>Azar de origen cuántico</b><br>semilla <code>${s.seed_id.slice(0, 8)}…</code> · ${s.audit_record.backend_name} · XEB ${xeb}<br>sellada en dos TSA y en Rekor #${s.rekor.log_index}`;
  const v = $("#defense-verdict");
  v.hidden = false;
  v.innerHTML = `<b>✓ La defensa recupera a Alice.</b> ${votes[c.source]} de ${c.num_samples} copias votan por ella. ¿Y si alguien hubiera trucado ese azar?`;
  const b = $("#btn-defend");
  b.textContent = "Siguiente: auditarlo →";
  b.onclick = () => show(3);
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
