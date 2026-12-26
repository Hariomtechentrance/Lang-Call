// /delete-account: delete a LangCall account without the app (Google Play's account-deletion policy).
// Sign in with Firebase the way the app does (mobile number + SMS code, Google, or email), swap the
// Firebase sign-in for a LangCall session (never creating an account), then DELETE /users/me.
// The page builds its DOM with textContent only, and keeps no sign-in after it closes.
const SDK = "https://www.gstatic.com/firebasejs/13.5.1";
const root = document.getElementById("delete-root");
const cfg = JSON.parse(document.querySelector("main").dataset.config || "{}");

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "onclick" || k === "onsubmit") el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid !== null && kid !== undefined) el.append(kid);
  return el;
}
function show(...nodes) { root.replaceChildren(...nodes); }
function alertBox(text) { return h("p", { class: "alert", role: "alert" }, text); }

let fb = null;
async function firebase() {
  if (fb) return fb;
  const [{ initializeApp }, A] = await Promise.all([import(`${SDK}/firebase-app.js`), import(`${SDK}/firebase-auth.js`)]);
  const app = initializeApp(cfg.firebase, "langcall-delete");
  const auth = A.initializeAuth(app, { persistence: A.inMemoryPersistence, popupRedirectResolver: A.browserPopupRedirectResolver });
  if (cfg.emulator) A.connectAuthEmulator(auth, cfg.emulator, { disableWarnings: true });
  fb = { auth, A };
  return fb;
}

function friendly(e) {
  const code = (e && e.code) || "";
  if (code === "auth/popup-closed-by-user" || code === "auth/cancelled-popup-request") return null;
  if (code === "auth/invalid-verification-code") return "That code is wrong. Check the SMS and try again.";
  if (code === "auth/code-expired") return "That code has expired. Ask for a new one.";
  if (code === "auth/invalid-phone-number") return "That mobile number doesn't look right.";
  if (code === "auth/too-many-requests") return "Too many attempts. Wait a while and try again.";
  if (code === "auth/invalid-credential" || code === "auth/wrong-password" || code === "auth/user-not-found") return "Wrong email or password.";
  if (code === "auth/unauthorized-domain") return "Sign-in isn't set up for this website yet. Use the request form below instead.";
  if (code === "auth/network-request-failed") return "Can't connect. Check your internet and try again.";
  return (e && e.message) || "Something went wrong. Please try again.";
}

async function api(path, options) {
  const resp = await fetch(path, options);
  let body = null;
  try { body = await resp.json(); } catch (_) { /* 204 */ }
  if (!resp.ok) {
    const detail = body && body.detail;
    throw new Error(typeof detail === "string" ? detail : "Something went wrong. Please try again.");
  }
  return body;
}

// ── step 1: sign in ──
function signInStep(message) {
  const phone = h("input", { type: "tel", inputmode: "numeric", maxlength: "16", placeholder: "10-digit mobile number", autocomplete: "tel", "aria-label": "Mobile number" });
  const send = h("button", { type: "submit" }, "Send code");
  const recaptcha = h("div", { id: "recaptcha" });
  const phoneForm = h("form", { class: "stack", onsubmit: (e) => { e.preventDefault(); sendCode(phone.value, send); } },
    h("label", null, h("strong", null, "Mobile number"), phone), recaptcha, send);

  const email = h("input", { type: "email", placeholder: "Email", autocomplete: "email", "aria-label": "Email" });
  const pass = h("input", { type: "password", placeholder: "Password", autocomplete: "current-password", "aria-label": "Password" });
  const emailForm = h("form", { class: "stack", onsubmit: async (e) => {
      e.preventDefault();
      try {
        const { auth, A } = await firebase();
        const cred = await A.signInWithEmailAndPassword(auth, email.value.trim(), pass.value);
        await afterFirebase(cred.user);
      } catch (err) { const m = friendly(err); if (m) signInStep(m); }
    } }, email, pass, h("button", { type: "submit", class: "secondary" }, "Sign in with email"));

  const google = h("button", { type: "button", class: "secondary", onclick: async () => {
    try {
      const { auth, A } = await firebase();
      const cred = await A.signInWithPopup(auth, new A.GoogleAuthProvider());
      await afterFirebase(cred.user);
    } catch (err) { const m = friendly(err); if (m) signInStep(m); }
  } }, "Sign in with Google");

  show(message ? alertBox(message) : null, phoneForm,
    h("p", { class: "small" }, "Or, if you signed in to the app another way:"),
    google, h("details", null, h("summary", null, "Sign in with email and password"), emailForm));
}

async function sendCode(raw, button) {
  const digits = raw.replace(/[^\d+]/g, "");
  const number = digits.startsWith("+") ? digits : `+91${digits.replace(/^0+/, "").slice(-10)}`;
  if (!/^\+\d{10,15}$/.test(number)) { signInStep("Enter your 10-digit mobile number."); return; }
  button.disabled = true;
  try {
    const { auth, A } = await firebase();
    const verifier = new A.RecaptchaVerifier(auth, "recaptcha", { size: "invisible" });
    const confirmation = await A.signInWithPhoneNumber(auth, number, verifier);
    codeStep(confirmation, number);
  } catch (err) {
    const m = friendly(err);
    signInStep(m || undefined);
  }
}

function codeStep(confirmation, number, message) {
  const code = h("input", { inputmode: "numeric", maxlength: "6", autocomplete: "one-time-code", placeholder: "6-digit code", "aria-label": "Code from SMS" });
  const go = h("button", { type: "submit" }, "Continue");
  show(message ? alertBox(message) : null,
    h("p", null, `We sent a code by SMS to ${number}.`),
    h("form", { class: "stack", onsubmit: async (e) => {
        e.preventDefault();
        go.disabled = true;
        try {
          const cred = await confirmation.confirm(code.value.trim());
          await afterFirebase(cred.user);
        } catch (err) { codeStep(confirmation, number, friendly(err) || undefined); }
      } }, code, go),
    h("button", { type: "button", class: "secondary", onclick: () => signInStep() }, "Use another number"));
  code.focus();
}

// ── step 2: find the LangCall account ──
async function afterFirebase(user) {
  show(h("p", { class: "small" }, "Checking your account…"));
  try {
    const idToken = await user.getIdToken();
    const session = await api("/auth/firebase", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id_token: idToken, existing_only: true }),
    });
    confirmStep(session, user);
  } catch (err) {
    signInStep(err.message || "Couldn't find your account.");
  }
}

// ── step 3: confirm and delete ──
function confirmStep(session, fbUser) {
  const u = session.user;
  const tick = h("input", { type: "checkbox", id: "sure" });
  const del = h("button", { type: "button", class: "danger", disabled: true, onclick: async () => {
    del.disabled = true;
    try {
      await api("/users/me", { method: "DELETE", headers: { Authorization: `Bearer ${session.access_token}` } });
      try { await fbUser.delete(); } catch (_) { /* the LangCall account is gone either way */ }
      show(h("p", { class: "ok", role: "status" }, "Your LangCall account has been deleted."),
        h("p", null, "You can now uninstall the app to remove the text of your calls from your phone."));
    } catch (err) {
      del.disabled = false;
      show(alertBox(err.message), h("button", { type: "button", onclick: () => confirmStep(session, fbUser) }, "Try again"));
    }
  } }, "Delete my account permanently");
  tick.addEventListener("change", () => { del.disabled = !tick.checked; });
  const who = [u.name, u.phone, u.email].filter(Boolean).join(" · ");
  const minutes = Math.floor((u.balance_seconds || 0) / 60);
  show(
    h("p", null, "Signed in as ", h("strong", null, who)),
    minutes > 0 ? h("p", null, `You have ${minutes} minute${minutes === 1 ? "" : "s"} left. They will be lost.`) : null,
    h("label", { class: "row" }, tick, " I understand this can't be undone."),
    del,
    h("button", { type: "button", class: "secondary", onclick: () => signInStep() }, "Cancel"),
  );
}

if (!cfg.ready) {
  show(h("p", null, "Signing in on this website isn't available right now. Use the request form below instead."));
} else {
  signInStep();
}
