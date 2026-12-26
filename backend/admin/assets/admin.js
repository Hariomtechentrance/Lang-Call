// LangCall admin panel. Plain JavaScript, no build step. Every piece of data is put on the page
// with textContent (never innerHTML), because names, reasons and log lines come from users.

const SDK = "https://www.gstatic.com/firebasejs/13.5.1";
const state = { config: null, admin: null, fb: null, openReports: 0, openGrievances: 0, overdueGrievances: 0 };
const app = document.getElementById("app");

// ───────────────────────── small helpers ─────────────────────────

function h(tag, props, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  append(el, children);
  return el;
}

function append(el, children) {
  for (const c of children.flat(Infinity)) {
    if (c == null || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

const SVGNS = "http://www.w3.org/2000/svg";
function s(tag, attrs, ...children) {
  const el = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs || {})) if (v != null) el.setAttribute(k, v);
  return append(el, children);
}

class ApiError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

async function api(path, { method = "GET", body } = {}) {
  const headers = { "X-LangCall-Admin": "1" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let res;
  try {
    res = await fetch(`/admin/api${path}`, {
      method, headers, credentials: "same-origin",
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Can't reach the server. Check your connection and try again.");
  }
  let data = null;
  try { data = await res.json(); } catch { /* empty body */ }
  if (!res.ok) {
    let msg = `Something went wrong (HTTP ${res.status}).`;
    if (data && typeof data.detail === "string") msg = data.detail;
    else if (data && Array.isArray(data.detail)) msg = data.detail.map((d) => d.msg).join("; ");
    if (res.status === 401 && path !== "/session" && state.admin) {
      state.admin = null;
      showLogin(msg);
    }
    throw new ApiError(res.status, msg);
  }
  return data;
}

function toast(message, bad = false) {
  const t = document.getElementById("toast");
  t.textContent = message;
  t.className = "show" + (bad ? " bad" : "");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { t.className = ""; }, 4200);
}

const LANG = (l) => (l ? l.charAt(0).toUpperCase() + l.slice(1) : "—");
const PROVIDERS = { "phone": "Mobile OTP", "google.com": "Google", "password": "Email", "legacy": "Old password login" };
const REASONS = {
  abuse: "Abusive or threatening", hate: "Hate speech", spam: "Spam or unwanted calls", scam: "Scam or fraud",
  sexual: "Sexual or inappropriate", other: "Something else",
};
const ACTIONS = {
  sign_in: "Signed in", suspend: "Suspended account", unsuspend: "Restored account",
  minutes: "Changed minutes", delete: "Deleted account", end_call: "Ended a live call",
  report_resolved: "Resolved a report", report_dismissed: "Dismissed a report",
  export: "Exported account data", grievance_open: "Reopened a complaint", grievance_in_progress: "Took up a complaint",
  grievance_resolved: "Resolved a complaint", grievance_rejected: "Closed a complaint",
};
const GRIEVANCE_STATUS = { open: ["New", "warn"], in_progress: ["Being handled", "accent"], resolved: ["Resolved", "good"], rejected: ["Closed, no action", "plain"] };
const CALL_STATUS = { completed: ["Completed", "good"], missed: ["Missed", "warn"], timeout: ["No answer", "warn"], declined: ["Declined", "warn"] };
const WALLET_KINDS = { free: "Free", purchase: "Bought", call: "Call", test: "Test", adjustment: "Admin" };

const fmt = {
  num: (n) => (n == null ? "—" : Number(n).toLocaleString("en-IN")),
  date: (iso) => (iso ? new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "—"),
  short(iso) {   // for tables: "26 Dec, 08:37 pm" (the year only when it isn't this year)
    if (!iso) return "—";
    const d = new Date(iso);
    const opts = { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" };
    if (d.getFullYear() !== new Date().getFullYear()) opts.year = "numeric";
    return d.toLocaleString("en-IN", opts);
  },
  day: (iso) => new Date(iso + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short" }),
  ago(iso) {
    if (!iso) return "never";
    const sec = (Date.now() - new Date(iso).getTime()) / 1000;
    if (sec < 60) return "just now";
    if (sec < 3600) return `${Math.floor(sec / 60)} min ago`;
    if (sec < 86400) return `${Math.floor(sec / 3600)} h ago`;
    if (sec < 86400 * 30) return `${Math.floor(sec / 86400)} days ago`;
    return fmt.date(iso);
  },
  dur(sec) {
    sec = Math.max(0, Math.round(sec || 0));
    const hh = Math.floor(sec / 3600), mm = Math.floor((sec % 3600) / 60), ss = sec % 60;
    const pad = (n) => String(n).padStart(2, "0");
    return hh ? `${hh}:${pad(mm)}:${pad(ss)}` : `${mm}:${pad(ss)}`;
  },
  minutes(sec) {
    const m = Math.floor((sec || 0) / 60);
    return `${fmt.num(m)} min`;
  },
  uptime(sec) {
    const d = Math.floor(sec / 86400), hh = Math.floor((sec % 86400) / 3600), mm = Math.floor((sec % 3600) / 60);
    return d ? `${d} d ${hh} h` : hh ? `${hh} h ${mm} min` : `${mm} min`;
  },
  pct: (part, whole) => (whole ? `${Math.round((part / whole) * 100)}%` : "—"),
  secs: (v) => (v == null ? "—" : `${v.toFixed(2)} s`),
};

const badge = (text, kind = "") => h("span", { class: `badge ${kind}` }, text);
const userLink = (p) => (!p ? h("span", { class: "muted" }, "—")
  : p.deleted || !p.id ? h("span", { class: "muted" }, p.name || "Deleted account")
  : h("a", { href: `#/users/${p.id}` }, p.name));

function statusBadges(u) {
  return h("span", { class: "badges" },
    u.suspended ? badge("Suspended", "bad") : null,
    u.in_call ? badge("In a call", "accent") : u.online ? badge("Online", "good") : null,
    u.open_reports ? badge(`${u.open_reports} open report${u.open_reports > 1 ? "s" : ""}`, "warn") : null);
}

function table(columns, rows, { onRow, empty = "Nothing here yet." } = {}) {
  if (!rows.length) return h("div", { class: "empty" }, empty);
  return h("div", { class: "table-wrap" }, h("table", null,
    h("thead", null, h("tr", null, columns.map((c) => h("th", { class: c.right ? "right" : null }, c.label)))),
    h("tbody", null, rows.map((r) => {
      const tr = h("tr", { class: onRow ? "link" : null },
        columns.map((c) => h("td", { class: [c.right ? "right" : "", c.num ? "num" : "", c.nowrap ? "nowrap" : ""].join(" ").trim() || null }, c.cell(r))));
      if (onRow) tr.addEventListener("click", (e) => { if (!e.target.closest("a,button")) onRow(r); });
      return tr;
    }))));
}

function pager(data, makeHref) {
  const pages = Math.max(1, Math.ceil(data.total / data.per_page));
  if (pages <= 1) return null;
  return h("div", { class: "pager" },
    `Page ${data.page} of ${pages}`,
    data.page > 1 ? h("a", { class: "button", href: makeHref(data.page - 1) }, "← Newer") : null,
    data.page < pages ? h("a", { class: "button", href: makeHref(data.page + 1) }, "Older →") : null);
}

function pageHead(title, subtitle, ...right) {
  return h("div", { class: "page-head" },
    h("div", null, h("h1", null, title), subtitle ? h("p", null, subtitle) : null),
    right.length ? h("div", { class: "actions" }, right) : null);
}

function card(title, subtitle, ...body) {
  return h("section", { class: "card" },
    title ? h("div", { class: "card-head" }, h("div", null, h("h2", null, title), subtitle ? h("p", null, subtitle) : null)) : null,
    body);
}

function hashFor(path, params) {
  const q = new URLSearchParams(Object.entries(params).filter(([k, v]) => v !== "" && v != null && !(k === "page" && Number(v) === 1)));
  const qs = q.toString();
  return `#${path}${qs ? "?" + qs : ""}`;
}

// A form in a modal: resolves with the field values, or null when cancelled.
function ask({ title, message, confirm = "Confirm", danger = false, fields = [] }) {
  const dlg = document.getElementById("dialog");
  return new Promise((resolve) => {
    const inputs = {};
    const err = h("div", { class: "error", hidden: true });
    const form = h("form", { method: "dialog" },
      h("h2", null, title),
      message ? h("p", null, message) : null,
      err,
      fields.map((f) => {
        const id = `f_${f.name}`;
        const input = f.type === "textarea"
          ? h("textarea", { id, name: f.name, required: f.required, maxlength: f.max || 300, placeholder: f.placeholder, rows: f.rows })
          : f.type === "select"
          ? h("select", { id, name: f.name }, f.options.map(([v, label]) => h("option", { value: v }, label)))
          : h("input", { id, name: f.name, type: f.type || "text", required: f.required, placeholder: f.placeholder, min: f.min, max: f.maxValue, step: f.step, autocomplete: "off" });
        if (f.value != null) input.value = f.value;
        inputs[f.name] = input;
        return h("div", { class: "field" }, h("label", { for: id }, f.label), input, f.hint ? h("div", { class: "hint" }, f.hint) : null);
      }),
      h("div", { class: "actions" },
        h("button", { type: "button", value: "cancel", onclick: () => dlg.close("cancel") }, "Cancel"),
        h("button", { type: "submit", value: "ok", class: danger ? "danger" : "primary" }, confirm)));
    form.addEventListener("submit", (e) => {
      const values = Object.fromEntries(Object.entries(inputs).map(([k, el]) => [k, el.value.trim()]));
      for (const f of fields) {
        if (f.match && values[f.name] !== f.match) {
          e.preventDefault();
          err.textContent = `Type ${f.match} to confirm.`;
          err.hidden = false;
          return;
        }
        if (f.required && values[f.name].length < (f.minLength || 1)) {
          e.preventDefault();
          err.textContent = `${f.label}: please write at least ${f.minLength || 1} characters.`;
          err.hidden = false;
          return;
        }
      }
      dlg.returnValue = "ok";
      dlg._values = values;
    });
    dlg.replaceChildren(form);
    dlg.onclose = () => resolve(dlg.returnValue === "ok" ? dlg._values : null);
    dlg.returnValue = "";
    dlg.showModal();
    const first = form.querySelector("input,textarea");
    if (first) first.focus();
  });
}

// Runs an admin action with a busy button, a toast, and a refresh of the page.
async function act(button, fn, done) {
  if (button) button.disabled = true;
  try {
    const result = await fn();
    if (done) toast(typeof done === "function" ? done(result) : done);
    await refreshReportsBadge();
    await refreshGrievancesBadge();
    route();
  } catch (e) {
    toast(e.message, true);
  } finally {
    if (button) button.disabled = false;
  }
}

// ───────────────────────── chart ─────────────────────────

function niceStep(max) {
  const raw = max / 4;
  const mag = 10 ** Math.floor(Math.log10(raw || 1));
  const n = raw / mag;
  return Math.max(1, (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * mag);
}

// One series over days: columns from one baseline, a tooltip per column, and a table view.
function columnChart({ data, key, label, format = fmt.num }) {
  const W = 560, H = 210, L = 40, R = 10, T = 18, B = 26;
  const values = data.map((d) => d[key]);
  const step = niceStep(Math.max(1, ...values));
  const top = Math.max(step, Math.ceil(Math.max(...values, 1) / step) * step);
  const plotW = W - L - R, plotH = H - T - B;
  const slot = plotW / data.length;
  const bw = Math.min(24, slot - 2);
  const y = (v) => T + plotH - (v / top) * plotH;
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `${label}: ${values.join(", ")}` });
  for (let v = 0; v <= top + 1e-9; v += step) {
    svg.append(s("line", { class: v === 0 ? "baseline" : "gridline", x1: L, x2: W - R, y1: y(v), y2: y(v) }));
    svg.append(s("text", { class: "tick", x: L - 8, y: y(v) + 4, "text-anchor": "end" }, format(v)));
  }
  const wrap = h("div", { class: "chart" });
  const tip = h("div", { class: "tooltip", hidden: true });
  data.forEach((d, i) => {
    const v = d[key];
    const x = L + i * slot + (slot - bw) / 2;
    const y0 = y(0), y1 = y(v), hgt = y0 - y1;
    const hit = s("rect", { class: "hit", x: L + i * slot, y: T, width: slot, height: plotH + 4, tabindex: 0, "aria-label": `${fmt.day(d.date)}: ${format(v)} ${label}` });
    let bar = null;
    if (hgt > 0.5) {
      const r = Math.min(4, hgt, bw / 2);
      bar = s("path", { class: "bar", d: `M${x},${y0} V${y1 + r} Q${x},${y1} ${x + r},${y1} H${x + bw - r} Q${x + bw},${y1} ${x + bw},${y1 + r} V${y0} Z` });
    }
    const show = () => {
      bar && bar.classList.add("lift");
      tip.replaceChildren(h("strong", null, format(v)), h("span", null, `${label} · ${fmt.day(d.date)}`));
      tip.hidden = false;
      const box = svg.getBoundingClientRect(), scale = box.width / W;
      tip.style.left = `${(x + bw / 2) * scale}px`;
      tip.style.top = `${Math.min(y1, y0 - 2) * scale}px`;
    };
    const hide = () => { bar && bar.classList.remove("lift"); tip.hidden = true; };
    hit.addEventListener("pointerenter", show);
    hit.addEventListener("pointerleave", hide);
    hit.addEventListener("focus", show);
    hit.addEventListener("blur", hide);
    svg.append(hit);
    if (bar) svg.append(bar);
    const lastDay = i === data.length - 1;
    if ((data.length - 1 - i) % 3 === 0) {   // every third day, counted back from today, so labels never collide
      svg.append(s("text", { class: "tick", x: L + i * slot + slot / 2, y: H - 6, "text-anchor": "middle" }, lastDay ? "Today" : fmt.day(d.date)));
    }
    if (lastDay && v > 0) {   // label only the latest day, on its cap
      svg.append(s("text", { class: "cap", x: x + bw / 2, y: y1 - 6, "text-anchor": "middle" }, format(v)));
    }
  });
  wrap.append(svg, tip,
    h("details", { class: "table-view" }, h("summary", null, "Show as table"),
      h("table", null, h("thead", null, h("tr", null, h("th", null, "Day"), h("th", { class: "right" }, label))),
        h("tbody", null, data.map((d) => h("tr", null, h("td", null, fmt.day(d.date)), h("td", { class: "right num" }, format(d[key]))))))));
  return wrap;
}

// ───────────────────────── sign-in ─────────────────────────

async function firebase() {
  if (state.fb) return state.fb;
  const [{ initializeApp }, A] = await Promise.all([import(`${SDK}/firebase-app.js`), import(`${SDK}/firebase-auth.js`)]);
  const fbApp = initializeApp(state.config.firebase, "langcall-admin");
  // In memory only: the browser keeps no Firebase sign-in, just the server's admin cookie
  const auth = A.initializeAuth(fbApp, { persistence: A.inMemoryPersistence, popupRedirectResolver: A.browserPopupRedirectResolver });
  if (state.config.emulator) A.connectAuthEmulator(auth, state.config.emulator, { disableWarnings: true });
  state.fb = { auth, A };
  return state.fb;
}

function signInError(e) {
  const code = e && e.code;
  if (code === "auth/popup-closed-by-user" || code === "auth/cancelled-popup-request") return null;
  if (code === "auth/unauthorized-domain") return `This address (${location.hostname}) isn't allowed to sign in yet. In Firebase → Authentication → Settings → Authorized domains, add it.`;
  if (code === "auth/popup-blocked") return "The browser blocked the sign-in window. Allow pop-ups for this site and try again.";
  if (code === "auth/invalid-credential" || code === "auth/wrong-password" || code === "auth/user-not-found" || code === "auth/invalid-email") return "Wrong email or password.";
  if (code === "auth/too-many-requests") return "Too many attempts. Wait a few minutes and try again.";
  if (code === "auth/network-request-failed") return "Can't reach Google sign-in. Check your connection.";
  return e && e.message ? e.message : "Sign-in failed. Please try again.";
}

async function finishSignIn(user) {
  const idToken = await user.getIdToken();
  const res = await api("/session", { method: "POST", body: { id_token: idToken } });
  await state.fb.A.signOut(state.fb.auth);
  state.admin = res.email;
  startApp();
}

function showLogin(message) {
  const cfg = state.config || {};
  const error = h("div", { class: "error", hidden: !message }, message || "");
  const fail = (msg) => { if (msg) { error.textContent = msg; error.hidden = false; } };
  const busy = (on) => app.querySelectorAll(".login button, .login input").forEach((el) => { el.disabled = on; });

  const google = h("button", { class: "google", type: "button" }, h("img", { src: "data:image/svg+xml," + encodeURIComponent(GOOGLE_G), alt: "", width: 18, height: 18 }), "Continue with Google");
  google.addEventListener("click", async () => {
    error.hidden = true; busy(true);
    try {
      const { auth, A } = await firebase();
      const cred = await A.signInWithPopup(auth, new A.GoogleAuthProvider());
      await finishSignIn(cred.user);
    } catch (e) {
      fail(e instanceof ApiError ? e.message : signInError(e));
    } finally { busy(false); }
  });

  const email = h("input", { type: "email", id: "email", autocomplete: "username", required: true });
  const password = h("input", { type: "password", id: "password", autocomplete: "current-password", required: true });
  const form = h("form", null,
    h("div", { class: "field" }, h("label", { for: "email" }, "Email"), email),
    h("div", { class: "field" }, h("label", { for: "password" }, "Password"), password),
    h("button", { type: "submit" }, "Sign in with email"));
  form.addEventListener("submit", async (e) => {
    e.preventDefault(); error.hidden = true; busy(true);
    try {
      const { auth, A } = await firebase();
      const cred = await A.signInWithEmailAndPassword(auth, email.value.trim(), password.value);
      if (!cred.user.emailVerified) {
        await A.signOut(auth);
        fail("Verify this email address first: open the link Firebase emailed you, then sign in again.");
        return;
      }
      await finishSignIn(cred.user);
    } catch (e2) {
      fail(e2 instanceof ApiError ? e2.message : signInError(e2));
    } finally { busy(false); }
  });

  let body;
  if (!cfg.enabled) {
    body = h("div", { class: "note" }, "The admin panel is turned off. To turn it on, set ADMIN_EMAILS on the server (Render → langcall-api → Environment) to the email addresses of the people who may sign in.");
  } else if (!cfg.ready) {
    body = h("div", { class: "note" }, "Sign-in isn't set up yet: set FIREBASE_WEB_API_KEY on the server (Firebase → Project settings → General → Web API key).");
  } else {
    body = h("div", null, error, google, h("div", { class: "or" }, "or"), form,
      cfg.emulator ? h("p", { class: "muted small" }, `Development: signing in through the local Firebase emulator (${cfg.emulator}).`) : null);
  }
  app.replaceChildren(h("div", { class: "login" }, h("div", { class: "card" },
    h("div", { class: "brand" }, h("img", { src: "/admin/assets/icon.svg", alt: "" }), h("div", null, "LangCall", h("small", null, "Admin panel"))),
    h("h1", null, "Sign in"),
    h("p", { class: "muted" }, "Only LangCall admins can sign in here."),
    body)));
}

const GOOGLE_G = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48"><path fill="#EA4335" d="M24 9.5c3.5 0 6.6 1.2 9 3.6l6.7-6.7C35.6 2.4 30.2 0 24 0 14.6 0 6.6 5.4 2.6 13.3l7.8 6C12.3 13.6 17.7 9.5 24 9.5z"/><path fill="#4285F4" d="M46.1 24.6c0-1.6-.1-3.1-.4-4.6H24v9h12.4c-.5 2.9-2.2 5.3-4.6 6.9l7.4 5.7c4.3-4 6.9-9.9 6.9-17z"/><path fill="#FBBC05" d="M10.4 28.7c-.5-1.4-.8-3-.8-4.7s.3-3.3.8-4.7l-7.8-6C.9 16.6 0 20.2 0 24s.9 7.4 2.6 10.7l7.8-6z"/><path fill="#34A853" d="M24 48c6.5 0 11.9-2.1 15.9-5.8l-7.4-5.7c-2.1 1.4-4.8 2.3-8.5 2.3-6.3 0-11.7-4.1-13.6-9.8l-7.8 6C6.6 42.6 14.6 48 24 48z"/></svg>';

async function signOut() {
  try { await api("/session", { method: "DELETE" }); } catch { /* signed out anyway */ }
  state.admin = null;
  location.hash = "";
  showLogin();
}

// ───────────────────────── shell & routing ─────────────────────────

const NAV = [
  ["overview", "#/", "Overview"],
  ["users", "#/users", "Users"],
  ["live", "#/live", "Live calls"],
  ["calls", "#/calls", "Call history"],
  ["reports", "#/reports", "Reports"],
  ["grievances", "#/grievances", "Complaints"],
  ["audit", "#/audit", "Audit log"],
  ["server", "#/server", "Server"],
];

let shellMain = null;
function shell(active) {
  if (!shellMain || !document.body.contains(shellMain)) {
    shellMain = h("main", { id: "main" });
    app.replaceChildren(h("div", { class: "layout" },
      h("nav", { class: "nav", "aria-label": "Admin sections" },
        h("div", { class: "brand" }, h("img", { src: "/admin/assets/icon.svg", alt: "" }), h("div", null, "LangCall", h("small", null, "Admin panel"))),
        NAV.map(([id, href, label]) => h("a", { href, "data-nav": id }, label, id === "reports" || id === "grievances" ? h("span", { class: "count", hidden: true }) : null)),
        h("div", { class: "nav-foot" }, h("div", { class: "who" }, state.admin), h("button", { type: "button", onclick: signOut }, "Sign out"))),
      shellMain));
  }
  app.querySelectorAll("[data-nav]").forEach((a) => a.classList.toggle("active", a.dataset.nav === active));
  paintReportsBadge();
  paintGrievancesBadge();
  return shellMain;
}

function paintGrievancesBadge() {
  const el = app.querySelector('[data-nav="grievances"] .count');
  if (!el) return;
  el.textContent = state.openGrievances;
  el.hidden = !state.openGrievances;
  el.classList.toggle("overdue", state.overdueGrievances > 0);
  el.title = state.overdueGrievances ? `${state.overdueGrievances} past the deadline` : "";
}

async function refreshGrievancesBadge() {
  try {
    const r = await api("/grievances?status=active&per_page=1");
    state.openGrievances = r.counts.open + r.counts.in_progress;
    state.overdueGrievances = r.counts.overdue;
    paintGrievancesBadge();
  } catch { /* the page shows its own errors */ }
}

function paintReportsBadge() {
  const el = app.querySelector('[data-nav="reports"] .count');
  if (!el) return;
  el.textContent = state.openReports;
  el.hidden = !state.openReports;
}

async function refreshReportsBadge() {
  try {
    const r = await api("/reports?status=open&per_page=1");
    state.openReports = r.counts.open;
    paintReportsBadge();
  } catch { /* the page shows its own errors */ }
}

const ROUTES = [
  { re: /^\/?$/, nav: "overview", view: viewOverview, every: 30000 },
  { re: /^\/users$/, nav: "users", view: viewUsers },
  { re: /^\/users\/(\d+)$/, nav: "users", view: viewUser },
  { re: /^\/live$/, nav: "live", view: viewLive, every: 5000 },
  { re: /^\/calls$/, nav: "calls", view: viewCalls },
  { re: /^\/reports$/, nav: "reports", view: viewReports },
  { re: /^\/grievances$/, nav: "grievances", view: viewGrievances, every: 60000 },
  { re: /^\/deleted$/, nav: "users", view: viewDeleted },
  { re: /^\/audit$/, nav: "audit", view: viewAudit },
  { re: /^\/server$/, nav: "server", view: viewServer, every: 15000 },
];

const nav = { token: 0, timer: null };
async function route() {
  clearInterval(nav.timer);
  if (!state.admin) return showLogin();
  const token = ++nav.token;
  const [path, qs] = location.hash.replace(/^#/, "").split("?");
  const r = ROUTES.find((x) => x.re.test(path || "/")) || ROUTES[0];
  const params = (path || "/").match(r.re)?.slice(1) || [];
  const query = new URLSearchParams(qs || "");
  const main = shell(r.nav);
  const render = async (quiet) => {
    if (!quiet) main.classList.add("loading");
    try {
      const node = await r.view(params, query);
      if (token === nav.token) main.replaceChildren(node);
    } catch (e) {
      if (token === nav.token && e.status !== 401) main.replaceChildren(h("div", { class: "card" }, h("div", { class: "error" }, e.message), h("button", { onclick: () => render() }, "Try again")));
    } finally {
      main.classList.remove("loading");
    }
  };
  await render();
  if (r.every) nav.timer = setInterval(() => { if (!document.hidden && !document.getElementById("dialog").open) render(true); }, r.every);
}

function startApp() {
  refreshReportsBadge();
  refreshGrievancesBadge();
  route();
}

window.addEventListener("hashchange", () => { if (state.admin) route(); });

// ───────────────────────── Overview ─────────────────────────

function tile(label, value, sub, href, alert = false) {
  return h(href ? "a" : "div", { class: `card tile${alert ? " alert" : ""}`, href },
    h("div", { class: "label" }, label), h("div", { class: "value" }, value), sub ? h("div", { class: "sub" }, sub) : null);
}

async function viewOverview() {
  const d = await api("/overview");
  state.openReports = d.reports_open;
  state.openGrievances = d.grievances_open;
  state.overdueGrievances = d.grievances_overdue;
  paintReportsBadge();
  paintGrievancesBadge();
  const p = d.pipeline;
  return h("div", null,
    pageHead("Overview", `Updated ${new Date().toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })} · refreshes every 30 seconds`),
    h("div", { class: "grid tiles" },
      tile("Users", fmt.num(d.users.total), `+${fmt.num(d.users.new_today)} today · +${fmt.num(d.users.new_7d)} this week`, "#/users"),
      tile("Online now", fmt.num(d.live.online), "phones ready for calls", "#/users?status=online"),
      tile("Live calls", fmt.num(d.live.calls), `${fmt.num(d.live.ringing)} ringing`, "#/live"),
      tile("Calls today", fmt.num(d.today.calls), `${fmt.num(d.today.completed)} completed · ${fmt.num(d.today.not_answered)} not answered`, "#/calls"),
      tile("Talk time today", `${fmt.num(d.today.talk_minutes)} min`, "across all calls"),
      tile("Open reports", fmt.num(d.reports_open), d.reports_open ? "waiting for a decision" : "nothing waiting", "#/reports", d.reports_open > 0),
      tile("Open complaints", fmt.num(d.grievances_open), d.grievances_overdue ? `${fmt.num(d.grievances_overdue)} past the legal deadline` : d.grievances_open ? "all within their deadline" : "nothing waiting", "#/grievances", d.grievances_overdue > 0),
      tile("Minutes bought", fmt.num(d.minutes.bought), `${fmt.num(d.minutes.purchases)} purchases · ${fmt.num(d.minutes.bought_today)} min today`),
      tile("Active this week", fmt.num(d.users.active_7d), `${fmt.num(d.users.suspended)} suspended · ${fmt.num(d.users.with_number)} with a verified number`)),
    h("div", { class: "grid two" },
      card("Sign-ups", "New accounts per day, last 14 days (India time)", columnChart({ data: d.series, key: "signups", label: "sign-ups" })),
      card("Calls", "Calls per day, last 14 days", columnChart({ data: d.series, key: "calls", label: "calls" }))),
    h("div", { class: "grid two" },
      card("Translation quality", `Sentences since the server started ${fmt.ago(p.since)}`, pipelineStats(p)),
      card("Minutes", "All time, in minutes",
        h("div", { class: "stats" },
          stat("Given free", fmt.num(d.minutes.free_given)), stat("Bought", fmt.num(d.minutes.bought)),
          stat("Used on calls", fmt.num(d.minutes.used)), stat("Left in accounts", fmt.num(d.minutes.left))),
        h("p", { class: "muted small" }, d.health.billing ? (d.health.purchases ? "Calls use minutes. Buying minutes on Google Play is on." : "Calls use minutes. Buying on Google Play isn't set up yet (GOOGLE_PLAY_SERVICE_ACCOUNT).") : "Billing is off: every call is free."))));
}

function stat(label, value, extra) {
  return h("div", { class: "stat" }, h("div", { class: "label" }, label), h("div", { class: "value num" }, value), extra || null);
}

function rateMeter(part, whole, goodAbove = 0.9, warnAbove = 0.75) {
  const share = whole ? part / whole : 1;
  const kind = share >= goodAbove ? "" : share >= warnAbove ? "warn" : "bad";
  const fill = h("i");
  fill.style.width = `${Math.round(share * 100)}%`;   // set through the DOM: the page's CSP forbids inline style attributes
  return h("div", { class: `meter ${kind}`, role: "img", "aria-label": fmt.pct(part, whole) }, fill);
}

function pipelineStats(p) {
  if (!p.sentences) return h("div", { class: "empty" }, "No sentences translated since the server started.");
  const t = p.timings;
  return h("div", null,
    h("div", { class: "stats" },
      stat("Translated and spoken", fmt.pct(p.delivered, p.sentences), rateMeter(p.delivered, p.sentences)),
      stat("Sentences", fmt.num(p.sentences)),
      stat("Not understood", fmt.num(p.not_understood)),
      stat("Translation failed", fmt.num(p.translation_failed)),
      stat("Voice failed", fmt.num(p.voice_failed))),
    h("p", { class: "muted small" },
      `Typical time per sentence: recognition ${fmt.secs(t.stt.p50)}, translation ${fmt.secs(t.translate.p50)}, voice ${fmt.secs(t.tts.p50)}. ` +
      `Slowest 5%: ${fmt.secs(t.total.p95)} in all.`));
}

// ───────────────────────── Users ─────────────────────────

async function viewUsers(_, query) {
  const q = query.get("q") || "", status = query.get("status") || "all", page = Number(query.get("page") || 1);
  const d = await api(`/users?${new URLSearchParams({ q, status, page })}`);
  const search = h("input", { type: "search", name: "q", value: q, placeholder: "Search name, phone, email or #id", "aria-label": "Search users" });
  const form = h("form", null, search, h("button", { type: "submit", class: "primary" }, "Search"));
  form.addEventListener("submit", (e) => { e.preventDefault(); location.hash = hashFor("/users", { q: search.value.trim(), status }); });
  const filters = [["all", "All"], ["online", "Online"], ["reported", "Reported"], ["suspended", "Suspended"]];
  return h("div", null,
    pageHead("Users", `${fmt.num(d.total)} account${d.total === 1 ? "" : "s"}${q ? ` matching “${q}”` : ""}`,
      h("a", { class: "button", href: "#/deleted" }, "Deleted accounts (180 days)")),
    h("div", { class: "toolbar" }, form,
      h("div", { class: "segmented", role: "tablist" }, filters.map(([k, label]) =>
        h("a", { href: hashFor("/users", { q, status: k }), class: status === k ? "on" : null, role: "tab", "aria-selected": String(status === k) }, label)))),
    h("div", { class: "card" },
      table([
        { label: "Name", nowrap: true, cell: (u) => h("div", null, h("a", { href: `#/users/${u.id}` }, u.name), h("div", { class: "muted small" }, `#${u.id} · ${LANG(u.language)}`)) },
        { label: "Mobile", nowrap: true, cell: (u) => u.phone ? h("div", null, h("span", { class: "num" }, u.phone), u.phone_verified ? null : h("div", { class: "muted small" }, "not verified")) : h("span", { class: "muted" }, "none") },
        { label: "Email", cell: (u) => u.email || h("span", { class: "muted" }, "—") },
        { label: "Sign-in", nowrap: true, cell: (u) => PROVIDERS[u.provider] || u.provider },
        { label: "Minutes left", right: true, num: true, nowrap: true, cell: (u) => fmt.minutes(u.balance_seconds) },
        { label: "Joined", nowrap: true, cell: (u) => fmt.short(u.created_at) },
        { label: "Last seen", nowrap: true, cell: (u) => u.in_call ? "in a call now" : u.online ? "online now" : fmt.ago(u.last_seen_at) },
        { label: "Status", cell: (u) => statusBadges(u) },
      ], d.users, { onRow: (u) => { location.hash = `#/users/${u.id}`; }, empty: q ? "No account matches that search." : "No accounts yet." }),
      pager(d, (n) => hashFor("/users", { q, status, page: n }))));
}

async function viewUser([id]) {
  const d = await api(`/users/${id}`);
  const u = d.user, st = d.stats;

  const suspendBtn = u.suspended
    ? h("button", { onclick: async (e) => {
        const v = await ask({ title: `Restore ${u.name}?`, message: "They can sign in and make calls again.", confirm: "Restore account",
          fields: [{ name: "reason", label: "Reason (only admins see this)", type: "textarea", required: true, minLength: 3 }] });
        if (v) act(e.target, () => api(`/users/${u.id}/unsuspend`, { method: "POST", body: v }), `${u.name} can use LangCall again`);
      } }, "Restore account")
    : h("button", { class: "danger", onclick: async (e) => {
        const v = await ask({ title: `Suspend ${u.name}?`, danger: true, confirm: "Suspend",
          message: "They are signed out at once, any call they are on ends, and they can't sign in, call or be called. Their mobile number can't be used for a new account either. You can restore them later.",
          fields: [{ name: "reason", label: "Reason (only admins see this)", type: "textarea", required: true, minLength: 3, placeholder: "e.g. Threatened two people (reports #12, #15)" }] });
        if (v) act(e.target, () => api(`/users/${u.id}/suspend`, { method: "POST", body: v }), `${u.name} is suspended`);
      } }, "Suspend");

  const minutesBtn = (sign) => h("button", { onclick: async (e) => {
    const v = await ask({
      title: sign > 0 ? `Give minutes to ${u.name}` : `Take minutes from ${u.name}`,
      message: sign > 0 ? "They see “N minutes from LangCall” in their Minutes history." : `They have ${fmt.minutes(u.balance_seconds)} now. It never goes below zero.`,
      confirm: sign > 0 ? "Give minutes" : "Take away",
      fields: [
        { name: "minutes", label: "Minutes", type: "number", required: true, min: 1, maxValue: 100000, step: 1, value: sign > 0 ? 10 : "" },
        { name: "reason", label: "Reason (only admins see this)", type: "textarea", required: true, minLength: 3 },
      ] });
    if (!v) return;
    const minutes = Math.round(Number(v.minutes)) * sign;
    if (!minutes) return toast("Enter a number of minutes.", true);
    act(e.target, () => api(`/users/${u.id}/minutes`, { method: "POST", body: { minutes, reason: v.reason } }),
      (r) => `${u.name} now has ${fmt.minutes(r.balance_seconds)}`);
  } }, sign > 0 ? "Give minutes" : "Take minutes");

  const deleteBtn = h("button", { class: "danger-outline", onclick: async (e) => {
    const v = await ask({ title: `Delete ${u.name}'s account?`, danger: true, confirm: "Delete for good",
      message: "Their profile, minutes, blocks and history are deleted, and can't be brought back. They could sign up again. To keep someone out, suspend them instead.",
      fields: [
        { name: "reason", label: "Reason (only admins see this)", type: "textarea", required: true, minLength: 3 },
        { name: "confirm", label: "Type DELETE to confirm", required: true, match: "DELETE" },
      ] });
    if (v) act(e.target, () => api(`/users/${u.id}/delete`, { method: "POST", body: { reason: v.reason } }).then((r) => { location.hash = "#/users"; return r; }), "Account deleted");
  } }, "Delete account");

  return h("div", null,
    h("p", null, h("a", { href: "#/users" }, "← All users")),
    h("section", { class: "card" },
      h("div", { class: "person-head" },
        h("div", null,
          h("div", { class: "title" }, h("h1", null, u.name), statusBadges(u)),
          h("p", { class: "muted" }, `#${u.id} · joined ${fmt.date(u.created_at)}${u.app_info ? ` · app ${u.app_info}` : ""}`)),
        h("div", { class: "actions" }, suspendBtn, minutesBtn(1), minutesBtn(-1), exportBtn(u), deleteBtn)),
      u.suspended ? h("div", { class: "banner" }, `Suspended ${fmt.date(u.suspended_at)}${u.suspended_reason ? `: ${u.suspended_reason}` : ""}`) : null),
    h("section", { class: "card" },
      h("dl", { class: "facts" },
        fact("Mobile", u.phone ? `${u.phone}${u.phone_verified ? " (verified by OTP)" : " (not verified)"}` : "none"),
        fact("Email", u.email || "—"),
        fact("Signs in with", PROVIDERS[u.provider] || u.provider),
        fact("Language", LANG(u.language)),
        fact("Minutes left", fmt.minutes(u.balance_seconds)),
        fact("Free minutes given", d.free_minutes_at ? fmt.date(d.free_minutes_at) : "not yet (needs a verified number)"),
        fact("Last seen", u.in_call ? "in a call now" : u.online ? "online now" : fmt.ago(u.last_seen_at)),
        fact("App and phone", u.app_info || "unknown (app older than 1.4)"),
        fact("Terms and privacy", d.consent.version ? `Accepted version ${d.consent.version} on ${fmt.date(d.consent.at)}${d.consent.current ? "" : " (older version)"}` : badge("Not accepted yet", "warn")),
        fact("Push notifications", d.push_registered ? "Registered" : "Not registered (gets calls only while the app is connected)"),
        fact("Firebase user id", h("span", { class: "mono" }, d.firebase_uid || "— (old password account)")))),
    h("section", { class: "card" },
      h("div", { class: "stats" },
        stat("Calls", fmt.num(st.calls), h("div", { class: "muted small" }, `${fmt.num(st.calls_made)} made`)),
        stat("Talk time", fmt.dur(st.talk_seconds)),
        stat("Missed incoming", fmt.num(st.not_answered)),
        stat("Blocked by", `${fmt.num(st.blocked_by)} ${st.blocked_by === 1 ? "person" : "people"}`),
        stat("Reports about them", fmt.num(st.reports_against), h("div", { class: "muted small" }, `from ${fmt.num(st.reporters)} ${st.reporters === 1 ? "person" : "people"}`)),
        stat("Reports they filed", fmt.num(st.reports_filed)))),
    card("Reports about this person", null, reportList(d.reports_against, "Nobody has reported this person.")),
    card("Calls", "Latest 50. What was said is never stored.",
      table([
        { label: "When", nowrap: true, cell: (c) => fmt.short(c.started_at) },
        { label: "With", cell: (c) => h("span", null, c.direction === "outgoing" ? "→ " : "← ", userLink(c.other)) },
        { label: "Languages", cell: (c) => `${LANG(c.my_language)} ↔ ${LANG(c.other_language)}` },
        { label: "Length", right: true, num: true, cell: (c) => fmt.dur(c.duration_seconds) },
        { label: "Result", cell: (c) => badge(...(CALL_STATUS[c.status] || [c.status])) },
      ], d.calls, { empty: "No calls yet." }),
      d.stats.calls > 50 ? h("p", null, h("a", { href: hashFor("/calls", { user: u.id }) }, "All calls of this person →")) : null),
    card("Minutes history", "Latest 50 changes",
      table([
        { label: "When", nowrap: true, cell: (w) => fmt.short(w.at) },
        { label: "What", cell: (w) => h("span", null, badge(WALLET_KINDS[w.kind] || w.kind, "plain"), " ", w.label) },
        { label: "Change", right: true, num: true, cell: (w) => `${w.seconds > 0 ? "+" : "−"}${fmt.dur(Math.abs(w.seconds))}` },
      ], d.wallet, { empty: "No changes yet." })),
    card("Reports this person filed", null, reportList(d.reports_filed, "They haven't reported anyone.", true)),
    card("Complaints from this person", null, grievanceList(d.grievances, "No complaints from this account.", true)),
    card("Admin actions on this account", null,
      table([
        { label: "When", nowrap: true, cell: (a) => fmt.short(a.at) },
        { label: "Admin", cell: (a) => a.admin },
        { label: "Action", cell: (a) => ACTIONS[a.action] || a.action },
        { label: "Details", cell: (a) => a.details || "—" },
      ], d.admin_actions, { empty: "No admin has changed this account." })));
}

function fact(label, value) {
  return h("div", null, h("dt", null, label), h("dd", null, value));
}

// ───────────────────────── Reports ─────────────────────────

function reportList(rows, empty, compact = false) {
  if (!rows.length) return h("div", { class: "empty" }, empty);
  return h("div", null, rows.map((r) => reportCard(r, compact)));
}

function reportCard(r, compact = false) {
  const statusKind = r.status === "open" ? "warn" : r.status === "dismissed" ? "plain" : "good";
  const reported = r.reported;
  const note = h("input", { type: "text", placeholder: "Note for the audit log (optional)", maxlength: 500, "aria-label": "Note" });
  const decide = (status, suspend) => async (e) => {
    if (suspend) {
      const ok = await ask({ title: `Suspend ${reported.name}?`, danger: true, confirm: "Suspend and close",
        message: `They are signed out at once and can't use LangCall. This closes all ${reported.open_reports || 1} open report(s) about them.` });
      if (!ok) return;
    }
    act(e.target, () => api(`/reports/${r.id}`, { method: "POST", body: { status, suspend, note: note.value.trim() || null } }),
      suspend ? `${reported.name} is suspended` : status === "dismissed" ? "Report dismissed" : "Report closed");
  };
  return h("article", { class: "report" },
    h("div", { class: "top" },
      h("div", { class: "badges" }, badge(REASONS[r.reason] || r.reason, r.reason === "other" ? "plain" : r.reason === "spam" ? "warn" : "bad"), badge(r.status === "open" ? "Open" : r.status === "dismissed" ? "Dismissed" : "Resolved", statusKind)),
      h("span", { class: "muted small" }, `#${r.id} · ${fmt.date(r.created_at)}`)),
    h("div", { class: "who" }, userLink(r.reporter), h("span", { class: "muted" }, " reported "), userLink(reported),
      reported && reported.suspended ? h("span", null, " ", badge("Suspended", "bad")) : null,
      !compact && reported && reported.open_reports > 1 ? h("span", null, " ", badge(`${reported.open_reports} open reports`, "warn")) : null),
    r.details ? h("blockquote", null, r.details) : h("p", { class: "muted small" }, "No details given."),
    r.call ? h("p", { class: "muted small" }, `About a call on ${fmt.date(r.call.started_at)}, ${fmt.dur(r.call.duration_seconds)} long (${(CALL_STATUS[r.call.status] || [r.call.status])[0].toLowerCase()}).`) : null,
    r.status === "open" && !compact
      ? h("div", { class: "decide" }, note,
          reported && !reported.deleted && !reported.suspended ? h("button", { class: "danger small", onclick: decide("resolved", true) }, `Suspend ${reported.name}`) : null,
          h("button", { class: "small", onclick: decide("resolved", false) }, "Resolve, no action"),
          h("button", { class: "small", onclick: decide("dismissed", false) }, "Dismiss"))
      : r.status !== "open"
        ? h("p", { class: "muted small" }, `${r.status === "dismissed" ? "Dismissed" : "Resolved"} by ${r.handled_by || "an admin"} ${fmt.ago(r.handled_at)}` +
            (r.action && r.action !== "none" ? ` · account ${r.action}` : "") + (r.admin_note ? ` · “${r.admin_note}”` : ""))
        : null);
}

async function viewReports(_, query) {
  const status = query.get("status") || "open", page = Number(query.get("page") || 1);
  const d = await api(`/reports?${new URLSearchParams({ status, page })}`);
  state.openReports = d.counts.open;
  paintReportsBadge();
  const tabs = [["open", `Open (${d.counts.open})`], ["resolved", `Resolved (${d.counts.resolved})`], ["dismissed", `Dismissed (${d.counts.dismissed})`], ["all", "All"]];
  return h("div", null,
    pageHead("Reports", "People report someone from their call history or during a call. Look at who reported, how often, and their calls before you act."),
    h("div", { class: "toolbar" }, h("div", { class: "segmented", role: "tablist" }, tabs.map(([k, label]) =>
      h("a", { href: hashFor("/reports", { status: k === "open" ? "" : k }), class: status === k ? "on" : null, role: "tab", "aria-selected": String(status === k) }, label)))),
    reportList(d.reports, status === "open" ? "No open reports. 🎉" : "No reports here."),
    pager(d, (n) => hashFor("/reports", { status, page: n })));
}

// ───────────────────────── Complaints (Grievance Officer) ─────────────────────────

function exportBtn(u) {
  return h("button", { onclick: async (e) => {
    const v = await ask({ title: `Export ${u.name}'s data`,
      message: "Downloads everything LangCall holds about this account as a file (never call content). Use it for a police or court request, or when the person asks for their data. The reason is kept in the audit log.",
      confirm: "Download",
      fields: [{ name: "reason", label: "Reason", type: "textarea", required: true, minLength: 3, placeholder: "e.g. Bengaluru cyber police notice no. 123/2027, dated 2 Jan" }] });
    if (!v) return;
    act(e.target, async () => {
      const data = await api(`/users/${u.id}/export`, { method: "POST", body: v });
      const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
      const a = h("a", { href: url, download: `langcall-user-${u.id}.json` });
      document.body.append(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
    }, "Downloaded. The export is in the audit log");
  } }, "Export data");
}

function dueText(g) {
  if (g.status === "resolved" || g.status === "rejected") return `Closed ${fmt.ago(g.resolved_at)}`;
  const secs = g.seconds_left;
  const abs = Math.abs(secs);
  const span = abs >= 86400 ? `${Math.round(abs / 86400)} day${Math.round(abs / 86400) === 1 ? "" : "s"}` : abs >= 3600 ? `${Math.round(abs / 3600)} h` : `${Math.max(1, Math.round(abs / 60))} min`;
  return secs < 0 ? `${span} past the deadline` : `Due in ${span}`;
}

function grievanceList(rows, empty, compact = false) {
  if (!rows.length) return h("div", { class: "empty" }, empty);
  return h("div", null, rows.map((g) => grievanceCard(g, compact)));
}

function grievanceCard(g, compact = false) {
  const closed = g.status === "resolved" || g.status === "rejected";
  const respond = async (e) => {
    const v = await ask({ title: `Answer ${g.ticket}`,
      message: "The person sees your answer on the complaint status page (with their ticket number). Write it for them: plain words, what you did.",
      confirm: "Save",
      fields: [
        { name: "status", label: "Status", type: "select", options: [["resolved", "Resolved"], ["in_progress", "Being handled (not closed yet)"], ["rejected", "Closed, no action"]] },
        { name: "response", label: "Answer to the person", type: "textarea", max: 3000, rows: 6, value: g.response || "" },
      ] });
    if (!v) return;
    act(e.target, () => api(`/grievances/${g.id}`, { method: "POST", body: { status: v.status, response: v.response || null } }), "Saved");
  };
  const takeUp = (e) => act(e.target, () => api(`/grievances/${g.id}`, { method: "POST", body: { status: "in_progress", response: null } }), "Marked as being handled");
  const reopen = (e) => act(e.target, () => api(`/grievances/${g.id}`, { method: "POST", body: { status: "open", response: null } }), "Reopened");
  return h("article", { class: `report${g.overdue ? " overdue" : ""}` },
    h("div", { class: "top" },
      h("div", { class: "badges" }, badge(g.category_label, g.category === "intimate" || g.category === "content" ? "bad" : "plain"),
        badge(...(GRIEVANCE_STATUS[g.status] || [g.status])), g.overdue ? badge("Overdue", "bad") : null),
      h("span", { class: "muted small" }, `${g.ticket} · ${fmt.date(g.created_at)} · ${dueText(g)}`)),
    h("div", { class: "who" }, h("strong", null, g.name), " ",
      h("span", { class: "muted" }, [g.phone, g.email].filter(Boolean).join(" · ")), " ",
      g.user_id ? h("a", { href: `#/users/${g.user_id}` }, `account #${g.user_id}`) : h("span", { class: "muted small" }, "(not signed in)"),
      h("span", { class: "muted small" }, ` · from ${g.source === "web" ? "the website" : "the app"}`)),
    h("blockquote", null, g.description),
    g.response ? h("p", { class: "small" }, h("strong", null, "Answer: "), g.response) : null,
    compact ? null : h("div", { class: "decide" },
      closed ? h("button", { class: "small", onclick: reopen }, "Reopen")
        : [g.status === "open" ? h("button", { class: "small", onclick: takeUp }, "Take it up") : null,
           h("button", { class: "small primary", onclick: respond }, "Answer and close")],
      closed ? h("span", { class: "muted small" }, `by ${g.handled_by || "an admin"}`) : null));
}

async function viewGrievances(_, query) {
  const status = query.get("status") || "active", q = query.get("q") || "", page = Number(query.get("page") || 1);
  const d = await api(`/grievances?${new URLSearchParams({ status, q, page })}`);
  state.openGrievances = d.counts.open + d.counts.in_progress;
  state.overdueGrievances = d.counts.overdue;
  paintGrievancesBadge();
  const search = h("input", { type: "search", value: q, placeholder: "Ticket, name, phone or email", "aria-label": "Search complaints" });
  const form = h("form", null, search, h("button", { type: "submit", class: "primary" }, "Search"));
  form.addEventListener("submit", (e) => { e.preventDefault(); location.hash = hashFor("/grievances", { status, q: search.value.trim() }); });
  const tabs = [["active", `To do (${d.counts.open + d.counts.in_progress})`], ["overdue", `Overdue (${d.counts.overdue})`],
    ["resolved", `Resolved (${d.counts.resolved})`], ["rejected", `Closed (${d.counts.rejected})`], ["all", "All"]];
  return h("div", null,
    pageHead("Complaints", "To the Grievance Officer, from the website and the app. The law sets the deadlines: 24 hours for sexual content or impersonation, 72 hours for unlawful content, 15 days for everything else. Oldest deadline first."),
    h("div", { class: "toolbar" }, form, h("div", { class: "segmented", role: "tablist" }, tabs.map(([k, label]) =>
      h("a", { href: hashFor("/grievances", { status: k === "active" ? "" : k, q }), class: status === k ? "on" : null, role: "tab", "aria-selected": String(status === k) }, label)))),
    grievanceList(d.grievances, status === "active" ? "No complaints waiting. 🎉" : "No complaints here."),
    pager(d, (n) => hashFor("/grievances", { status, q, page: n })));
}

async function viewDeleted(_, query) {
  const q = query.get("q") || "";
  const d = await api(`/deleted?${new URLSearchParams({ q })}`);
  const search = h("input", { type: "search", value: q, placeholder: "Name, phone or email", "aria-label": "Search deleted accounts" });
  const form = h("form", null, search, h("button", { type: "submit", class: "primary" }, "Search"));
  form.addEventListener("submit", (e) => { e.preventDefault(); location.hash = hashFor("/deleted", { q: search.value.trim() }); });
  return h("div", null,
    h("p", null, h("a", { href: "#/users" }, "← All users")),
    pageHead("Deleted accounts", "Registration details are kept for 180 days after an account is deleted (IT Rules 2021, rule 3(1)(h)), then removed automatically. Use them only for a lawful request."),
    h("div", { class: "toolbar" }, form),
    h("div", { class: "card" }, table([
      { label: "Name", cell: (a) => h("div", null, a.name || "—", h("div", { class: "muted small" }, `was #${a.user_id}`)) },
      { label: "Mobile", nowrap: true, cell: (a) => a.phone || "—" },
      { label: "Email", cell: (a) => a.email || "—" },
      { label: "Joined", nowrap: true, cell: (a) => fmt.short(a.registered_at) },
      { label: "Deleted", nowrap: true, cell: (a) => h("div", null, fmt.short(a.deleted_at), h("div", { class: "muted small" }, a.deleted_by === "user" ? "by the person" : `by ${a.deleted_by.replace(/^admin:/, "")}`)) },
      { label: "Removed on", nowrap: true, cell: (a) => fmt.short(a.purge_after) },
    ], d.accounts, { empty: q ? "No deleted account matches." : "No accounts deleted in the last 180 days." })));
}

// ───────────────────────── Calls ─────────────────────────

async function viewLive() {
  const d = await api("/calls/live");
  const states = { in_call: ["Talking", "good"], ringing: ["Ringing", "warn"], reconnecting: ["Reconnecting", "warn"] };
  return h("div", null,
    pageHead("Live calls", `${fmt.num(d.calls.length)} call${d.calls.length === 1 ? "" : "s"} right now · ${fmt.num(d.online)} phones online · refreshes every 5 seconds`),
    h("div", { class: "card" },
      table([
        { label: "Started", cell: (c) => fmt.ago(c.started_at) },
        { label: "Caller", cell: (c) => h("span", null, userLink(c.caller), h("div", { class: "muted small" }, LANG(c.caller.language), c.caller.connected ? "" : " · not connected")) },
        { label: "Called", cell: (c) => h("span", null, userLink(c.callee), h("div", { class: "muted small" }, c.callee.language ? LANG(c.callee.language) : "—", c.callee.connected ? "" : " · not connected")) },
        { label: "State", cell: (c) => badge(...states[c.state]) },
        { label: "Talking for", right: true, num: true, cell: (c) => (c.talk_seconds ? fmt.dur(c.talk_seconds) : "—") },
        { label: "", right: true, cell: (c) => h("button", { class: "danger-outline small", onclick: async (e) => {
            const v = await ask({ title: "End this call?", danger: true, confirm: "End call",
              message: `${c.caller.name} and ${c.callee.name || "the other person"} both hear “This call was ended by LangCall.”`,
              fields: [{ name: "reason", label: "Reason (only admins see this)", type: "textarea", required: true, minLength: 3 }] });
            if (v) act(e.target, () => api(`/calls/live/${encodeURIComponent(c.room_id)}/end`, { method: "POST", body: v }), "Call ended");
          } }, "End call") },
      ], d.calls, { empty: "No calls right now." })));
}

async function viewCalls(_, query) {
  const status = query.get("status") || "all", page = Number(query.get("page") || 1), user = query.get("user") || "";
  const params = { status, page };
  if (user) params.user_id = user;
  const d = await api(`/calls?${new URLSearchParams(params)}`);
  const filters = [["all", "All"], ["completed", "Completed"], ["not_answered", "Not answered"]];
  return h("div", null,
    pageHead("Call history", `${fmt.num(d.total)} call${d.total === 1 ? "" : "s"}${user ? ` of account #${user}` : ""}. What was said is never stored.`),
    h("div", { class: "toolbar" },
      h("div", { class: "segmented", role: "tablist" }, filters.map(([k, label]) =>
        h("a", { href: hashFor("/calls", { status: k, user }), class: status === k ? "on" : null, role: "tab", "aria-selected": String(status === k) }, label))),
      user ? h("a", { href: hashFor("/calls", { status }) }, "Show everyone's calls") : null),
    h("div", { class: "card" },
      table([
        { label: "When", nowrap: true, cell: (c) => fmt.short(c.started_at) },
        { label: "Caller", cell: (c) => h("span", null, userLink(c.caller), h("div", { class: "muted small" }, LANG(c.caller.language))) },
        { label: "Called", cell: (c) => h("span", null, userLink(c.callee), h("div", { class: "muted small" }, LANG(c.callee.language))) },
        { label: "Length", right: true, num: true, cell: (c) => fmt.dur(c.duration_seconds) },
        { label: "Result", cell: (c) => badge(...(CALL_STATUS[c.status] || [c.status])) },
      ], d.calls, { empty: "No calls yet." }),
      pager(d, (n) => hashFor("/calls", { status, user, page: n }))));
}

// ───────────────────────── Audit log ─────────────────────────

async function viewAudit(_, query) {
  const page = Number(query.get("page") || 1);
  const d = await api(`/audit?page=${page}`);
  return h("div", null,
    pageHead("Audit log", "Every change an admin made, with who did it and why."),
    h("div", { class: "card" },
      table([
        { label: "When", nowrap: true, cell: (a) => fmt.short(a.at) },
        { label: "Admin", cell: (a) => a.admin },
        { label: "Action", cell: (a) => ACTIONS[a.action] || a.action },
        { label: "Account", cell: (a) => (a.target ? userLink(a.target) : h("span", { class: "muted" }, "—")) },
        { label: "Details", cell: (a) => a.details || "—" },
      ], d.actions, { empty: "No admin actions yet." }),
      pager(d, (n) => hashFor("/audit", { page: n }))));
}

// ───────────────────────── Server ─────────────────────────

async function viewServer() {
  const d = await api("/server");
  const hl = d.health, p = d.pipeline, set = d.settings, t = p.timings;
  const yes = (v, good = "On", bad = "Off", warn = false) => badge(v ? good : bad, v ? "good" : warn ? "warn" : "plain");
  return h("div", null,
    pageHead("Server", `Running for ${fmt.uptime(hl.uptime_seconds)} · refreshes every 15 seconds`),
    card("Launch checklist", "What still stands between this server and a public launch in India",
      h("ul", { class: "checklist" }, d.checklist.map((c) => h("li", { class: c.ok ? "ok" : "todo" },
        h("span", { class: "mark", "aria-hidden": "true" }, c.ok ? "✓" : "!"),
        h("div", null, h("strong", null, c.item), h("div", { class: "muted small" }, c.detail)),
        h("span", { class: "sr-only" }, c.ok ? "done" : "to do"))))),
    h("div", { class: "grid two" },
      card("Health", null, h("dl", { class: "facts" },
        fact("Environment", hl.env),
        fact("Database", hl.database === "postgresql" ? badge("PostgreSQL", "good") : badge(hl.database, "warn")),
        fact("Redis (rate limits)", hl.redis === null ? badge("Not configured", "warn") : hl.redis ? badge("Connected", "good") : badge("Unreachable", "bad")),
        fact("Calls use minutes", yes(hl.billing)),
        fact("Buying minutes", yes(hl.purchases, "Set up", "Not set up", true)),
        fact("Error reports (Sentry)", yes(set.error_reports, "On", "Off", true)),
        fact("Old password login", yes(set.legacy_password_login)),
        fact("Call text in logs", set.logs_call_text ? badge("On", "warn") : badge("Off", "good")),
        fact("Free minutes per number", fmt.num(set.free_minutes)),
        fact("Longest call", `${set.max_call_minutes} min`),
        fact("Admins", set.admins.join(", ")))),
      card("Translation pipeline", `Since ${fmt.date(p.since)}`,
        pipelineStats(p),
        p.sentences ? table([
          { label: "Step", cell: (r) => r[0] },
          { label: "Typical", right: true, num: true, cell: (r) => fmt.secs(r[1].p50) },
          { label: "Slowest 5%", right: true, num: true, cell: (r) => fmt.secs(r[1].p95) },
        ], [["Recognition", t.stt], ["Translation", t.translate], ["Voice", t.tts], ["Whole sentence", t.total]]) : null)),
    card("By language pair", "Speaker's language → listener's language",
      table([
        { label: "Languages", cell: (r) => r.pair.split("→").map(LANG).join(" → ") },
        { label: "Sentences", right: true, num: true, cell: (r) => fmt.num(r.sentences) },
        { label: "Failed", right: true, num: true, cell: (r) => fmt.num(r.failed) },
        { label: "Success", right: true, num: true, cell: (r) => fmt.pct(r.sentences - r.failed, r.sentences) },
      ], p.pairs, { empty: "No calls since the server started." })),
    card("Calls since start", null, h("div", { class: "stats" },
      stat("Connected", fmt.num(p.calls.connected || 0)),
      stat("Ended: out of minutes", fmt.num(p.calls["ended:out_of_minutes"] || 0)),
      stat("Ended: time limit", fmt.num(p.calls["ended:time_limit"] || 0)))),
    card("Recent warnings and errors", "Latest 100, newest first. Full logs: Render → langcall-api → Logs.",
      h("div", { class: "log" }, table([
        { label: "When", nowrap: true, cell: (l) => fmt.short(l.at) },
        { label: "Level", cell: (l) => badge(l.level, l.level === "WARNING" ? "warn" : "bad") },
        { label: "Message", cell: (l) => l.message },
      ], d.logs, { empty: "No warnings or errors since the server started." }))));
}

// ───────────────────────── start ─────────────────────────

(async function boot() {
  try {
    state.config = await api("/config");
  } catch (e) {
    app.replaceChildren(h("p", { class: "boot" }, e.message));
    return;
  }
  if (!state.config.enabled) return showLogin();
  try {
    const me = await api("/me");
    state.admin = me.email;
    startApp();
  } catch {
    showLogin();
  }
})();
