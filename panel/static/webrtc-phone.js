(() => {
if (window.__ziVoipPhoneLoaded) {
  if (window.__ziVoipResume) window.__ziVoipResume();
  return;
}
window.__ziVoipPhoneLoaded = true;
let ziVoipUa = null;
let ziVoipSession = null;
let ziVoipRemoteAudio = null;
let ziVoipLocalStream = null;
let ziVoipMicEnabled = true;
let ziVoipConfigPromise = null;
let ziVoipRegistrationPromise = null;
let ziVoipRingback = null;
let ziVoipSilentContext = null;
let ziVoipRemoteAudioContext = null;
let ziVoipRemoteAudioSource = null;
let ziVoipRemoteAudioGain = null;
let ziVoipSpeakerEnabled = false;
let ziVoipCallWatchdog = null;
let ziVoipActiveContactId = "";
let ziVoipLookupTimer = null;
let ziVoipIdleTimer = null;
let ziVoipStoppedForIdle = false;
const ZI_VOIP_IDLE_MS = 5 * 60 * 1000;

const ziVoipDigitMap = {"۰":"0","۱":"1","۲":"2","۳":"3","۴":"4","۵":"5","۶":"6","۷":"7","۸":"8","۹":"9","٠":"0","١":"1","٢":"2","٣":"3","٤":"4","٥":"5","٦":"6","٧":"7","٨":"8","٩":"9"};
const byId = (id) => document.getElementById(id);

function normalizeDigits(value) { return String(value || "").replace(/[۰-۹٠-٩]/g, (digit) => ziVoipDigitMap[digit] || digit); }
function sanitizeDialString(value) { const normalized = normalizeDigits(value).replace(/\s+/g, ""); const keepPlus = normalized.startsWith("+"); const digitsOnly = normalized.replace(/[^0-9*#]/g, ""); return keepPlus ? `+${digitsOnly}` : digitsOnly; }
function normalizeDialInput(input) { if (!input) return ""; const normalized = sanitizeDialString(input.value); if (input.value !== normalized) input.value = normalized; return normalized; }
function setStatus(text, tone = "idle") { const status = byId("call-status"); if (!status) return; status.textContent = text; status.dataset.tone = tone; }
function setConnectionBadge(text, tone = "idle") { const badge = byId("connection-badge"); if (!badge) return; badge.textContent = text; badge.dataset.tone = tone; }

function setReconnectVisible(visible) {
  const button = byId("reconnect-button");
  if (button) button.hidden = !visible;
}

function markVoipReady() {
  setConnectionBadge("متصل", "success");
  setStatus("آماده تماس و متصل به مرکز تماس!", "success");
  setButtons({ canCall: true, canMute: false, activeCall: false });
  setReconnectVisible(false);
}

function updateCallButton(activeCall) {
  const callButton = byId("dial-submit");
  if (!callButton) return;
  callButton.disabled = !ziVoipUa;
  if (activeCall) {
    callButton.classList.remove("primary");
    callButton.classList.add("danger-soft", "is-hangup");
    callButton.title = "قطع تماس";
    callButton.setAttribute("aria-label", "قطع تماس");
    callButton.innerHTML = "📴<span class='sr-only'>قطع تماس</span>";
  } else {
    callButton.classList.remove("danger-soft", "is-hangup");
    callButton.classList.add("primary");
    callButton.title = "برقراری تماس";
    callButton.setAttribute("aria-label", "برقراری تماس");
    callButton.innerHTML = "📞<span class='sr-only'>تماس</span>";
  }
}

function setButtons({ canCall = false, canMute = false, activeCall = false } = {}) {
  const muteButton = byId("mute-button");
  if (muteButton) muteButton.disabled = !canMute;
  if (byId("dial-submit")) byId("dial-submit").disabled = !canCall && !activeCall;
  updateCallButton(activeCall);
}

function updateMuteButton() {
  const muteButton = byId("mute-button");
  if (!muteButton) return;
  muteButton.title = ziVoipMicEnabled ? "بی صدا کردن میکروفون" : "وصل کردن میکروفون";
  muteButton.setAttribute("aria-label", muteButton.title);
  muteButton.classList.toggle("muted-state", !ziVoipMicEnabled);
  muteButton.innerHTML = ziVoipMicEnabled ? "🎙️<span class='sr-only'>میکروفون روشن</span>" : "🔇<span class='sr-only'>میکروفون خاموش</span>";
}

function createRingbackController() {
  const AudioContextClass = window.AudioContext || window.webkitAudioContext;
  if (!AudioContextClass) return null;
  const context = new AudioContextClass();
  let nodes = []; let timer = null;
  const clearNodes = () => { if (timer) { window.clearTimeout(timer); timer = null; } nodes.forEach((node) => { try { if (node.stop) node.stop(); } catch {} try { if (node.disconnect) node.disconnect(); } catch {} }); nodes = []; };
  const stop = async () => { clearNodes(); if (context.state !== "closed") { try { await context.suspend(); } catch {} } };
  const playBurst = () => { const gain = context.createGain(); gain.gain.value = 0.08; gain.connect(context.destination); const toneA = context.createOscillator(); toneA.type = "sine"; toneA.frequency.value = 440; toneA.connect(gain); const toneB = context.createOscillator(); toneB.type = "sine"; toneB.frequency.value = 480; toneB.connect(gain); toneA.start(); toneB.start(); toneA.stop(context.currentTime + 0.55); toneB.stop(context.currentTime + 0.55); nodes.push(toneA, toneB, gain); };
  return { async start() { clearNodes(); await context.resume(); const loop = () => { playBurst(); timer = window.setTimeout(loop, 2500); }; loop(); }, stop };
}

function ensureRemoteAudioElement() { if (!ziVoipRemoteAudio) ziVoipRemoteAudio = byId("remote-audio"); if (ziVoipRemoteAudio) { ziVoipRemoteAudio.autoplay = true; ziVoipRemoteAudio.playsInline = true; ziVoipRemoteAudio.muted = false; ziVoipRemoteAudio.volume = 1; } return ziVoipRemoteAudio; }
function disconnectRemoteAudioSource() { if (ziVoipRemoteAudioSource) { try { ziVoipRemoteAudioSource.disconnect(); } catch {} ziVoipRemoteAudioSource = null; } if (ziVoipRemoteAudioGain) { try { ziVoipRemoteAudioGain.disconnect(); } catch {} ziVoipRemoteAudioGain = null; } }
async function applySpeakerMode() {
  const audio = ensureRemoteAudioElement();
  if (!audio) return;
  audio.volume = 1;
  if (typeof audio.setSinkId === "function") {
    try { await audio.setSinkId("default"); } catch {}
  }
  disconnectRemoteAudioSource();
  if (ziVoipSpeakerEnabled && audio.srcObject) {
    const context = await unlockRemoteAudioContext();
    if (context) {
      try {
        ziVoipRemoteAudioSource = context.createMediaStreamSource(audio.srcObject);
        ziVoipRemoteAudioGain = context.createGain();
        ziVoipRemoteAudioGain.gain.value = 1.8;
        ziVoipRemoteAudioSource.connect(ziVoipRemoteAudioGain);
        ziVoipRemoteAudioGain.connect(context.destination);
        audio.muted = true;
      } catch { audio.muted = false; }
    }
  } else {
    audio.muted = false;
  }
  const button = byId("speaker-button");
  if (button) {
    button.classList.toggle("muted-state", ziVoipSpeakerEnabled);
    button.title = ziVoipSpeakerEnabled ? "صدای تقویت‌شده روشن است" : "تقویت صدای تماس";
    button.setAttribute("aria-label", button.title);
  }
}
function bindRemoteAudioStream(remoteStream) { const audio = ensureRemoteAudioElement(); if (!audio || !remoteStream) return; disconnectRemoteAudioSource(); audio.srcObject = remoteStream; audio.play().catch(() => {}); applySpeakerMode(); }
function syncRemoteAudioFromConnection(pc) { if (!pc || typeof pc.getReceivers !== "function") return false; const audioTracks = pc.getReceivers().map((receiver) => receiver && receiver.track).filter((track) => track && track.kind === "audio" && track.readyState !== "ended"); if (!audioTracks.length) return false; bindRemoteAudioStream(new MediaStream(audioTracks)); return true; }

async function unlockRemoteAudioContext() { const AudioContextClass = window.AudioContext || window.webkitAudioContext; if (!AudioContextClass) return null; if (!ziVoipRemoteAudioContext) ziVoipRemoteAudioContext = new AudioContextClass(); if (ziVoipRemoteAudioContext.state === "suspended") { try { await ziVoipRemoteAudioContext.resume(); } catch {} } return ziVoipRemoteAudioContext; }
async function startRingback() { if (!ziVoipRingback) ziVoipRingback = createRingbackController(); if (ziVoipRingback && ziVoipRingback.start) await ziVoipRingback.start(); }
async function stopRingback() { if (ziVoipRingback && ziVoipRingback.stop) await ziVoipRingback.stop(); }

function buildSilentStream() { const AudioContextClass = window.AudioContext || window.webkitAudioContext; if (!AudioContextClass) return new MediaStream(); const context = new AudioContextClass(); const oscillator = context.createOscillator(); const gain = context.createGain(); const destination = context.createMediaStreamDestination(); gain.gain.value = 0.0001; oscillator.connect(gain); gain.connect(destination); oscillator.start(); ziVoipSilentContext = context; return destination.stream; }

function hasLiveAudioTrack(stream) { return !!stream && stream.getAudioTracks().some((track) => track.readyState === "live"); }
function setLocalTracksEnabled(enabled) { if (ziVoipLocalStream) ziVoipLocalStream.getAudioTracks().forEach((track) => { track.enabled = enabled; }); }

async function getMedia() {
  // A cached stream whose mic track has ended (device unplugged, permission revoked) or the
  // silent placeholder from an earlier denied permission would send silence for the whole call.
  if (ziVoipLocalStream && (ziVoipLocalStream.ziVoipSilent || !hasLiveAudioTrack(ziVoipLocalStream))) {
    ziVoipLocalStream.getTracks().forEach((track) => { try { track.stop(); } catch {} });
    ziVoipLocalStream = null;
    if (ziVoipSilentContext) { ziVoipSilentContext.close().catch(() => {}); ziVoipSilentContext = null; }
  }
  if (!ziVoipLocalStream) {
    try { ziVoipLocalStream = await navigator.mediaDevices.getUserMedia({ audio: true, video: false }); }
    catch (error) {
      if (error && (error.name === "NotAllowedError" || error.name === "PermissionDeniedError")) { ziVoipLocalStream = buildSilentStream(); ziVoipLocalStream.ziVoipSilent = true; setStatus("مجوز میکروفون داده نشد. تماس در حالت فقط شنیدن ادامه پیدا می کند.", "warning"); }
      else { throw error; }
    }
  }
  // A mute left over from the previous call must not carry into this one.
  setLocalTracksEnabled(ziVoipMicEnabled);
  return ziVoipLocalStream;
}

async function loadConfig() { if (!ziVoipConfigPromise) ziVoipConfigPromise = fetch("/panel/webrtc-config", { credentials: "same-origin" }).then(async (response) => { if (!response.ok) throw new Error("دریافت تنظیمات تماس ناموفق بود."); return response.json(); }); return ziVoipConfigPromise; }

function createSessionEventHandlers(getSession) {
  return {
    progress: async (event) => {
      const session = getSession();
      const statusCode = event && event.response && event.response.status_code;
      setStatus("در حال زنگ خوردن...", "warning");
      if (statusCode === 183 || statusCode === 180) {
        syncRemoteAudioFromConnection(session && session.connection);
      }
      if (statusCode === 183) await stopRingback();
      else await startRingback();
      updateCallButton(true);
    },
    accepted: async () => { const session = getSession(); await stopRingback(); setStatus("تماس پاسخ داده شد. در حال برقراری صدا...", "success"); syncRemoteAudioFromConnection(session && session.connection); updateCallButton(true); },
    confirmed: async () => { await stopRingback(); setStatus("تماس برقرار است.", "success"); setButtons({ canCall: true, canMute: true, activeCall: true }); },
    ended: async () => { await stopRingback(); finishSession("تماس پایان یافت.", "idle", { keepAudioMs: 1800 }); },
    failed: async (event) => { await stopRingback(); finishSession(`خطا: ${(event && event.cause) || "تماس برقرار نشد."}`, "danger", { keepAudioMs: 4500 }); },
    peerconnection: (event) => { const pc = event.peerconnection; pc.ontrack = (trackEvent) => { const remoteStream = (trackEvent.streams && trackEvent.streams[0]) || new MediaStream([trackEvent.track]); bindRemoteAudioStream(remoteStream); }; },
  };
}

function attachSessionEvents(session) {
  const handlers = createSessionEventHandlers(() => session);
  Object.entries(handlers).forEach(([eventName, handler]) => session.on(eventName, handler));
}

function startCallWatchdog() {
  if (ziVoipCallWatchdog) window.clearTimeout(ziVoipCallWatchdog);
  ziVoipCallWatchdog = window.setTimeout(() => {
    if (!ziVoipSession) return;
    const stillConnecting = !(ziVoipSession.isEstablished && ziVoipSession.isEstablished()) && !(ziVoipSession.isEnded && ziVoipSession.isEnded());
    if (!stillConnecting) return;
    try { ziVoipSession.terminate(); } catch {}
    finishSession("پاسخی از تماس دریافت نشد. دوباره تلاش کنید.", "danger");
  }, 75000);
}

function finishSession(message, tone = "idle", options = {}) {
  if (ziVoipCallWatchdog) { window.clearTimeout(ziVoipCallWatchdog); ziVoipCallWatchdog = null; }
  ziVoipSession = null; ziVoipMicEnabled = true; setLocalTracksEnabled(true); updateMuteButton(); setStatus(message, tone);
  const clearRemoteAudio = () => {
    disconnectRemoteAudioSource();
    if (ziVoipRemoteAudio) ziVoipRemoteAudio.srcObject = null;
  };
  if (options.keepAudioMs) window.setTimeout(clearRemoteAudio, options.keepAudioMs);
  else clearRemoteAudio();
  setButtons({ canCall: !!ziVoipUa, canMute: false, activeCall: false });
}

async function ensureRegistered() {
  ziVoipStoppedForIdle = false;
  setReconnectVisible(false);
  if (ziVoipUa) return ziVoipUa;
  if (ziVoipRegistrationPromise) return ziVoipRegistrationPromise;
  ziVoipRegistrationPromise = (async () => {
    const config = await loadConfig();
    setConnectionBadge("در حال اتصال", "warning");
    setStatus("در حال اتصال خودکار به مرکز تماس...", "warning");
    const socket = new JsSIP.WebSocketInterface(config.ws_url);
    ziVoipUa = new JsSIP.UA({ sockets: [socket], uri: `sip:${config.username}@${config.domain}`, password: config.password, display_name: config.display_name, session_timers: false, register: true });
    ziVoipUa.on("connected", () => { setConnectionBadge("لینک برقرار شد", "warning"); setStatus("ارتباط امن با سرور برقرار شد. آماده رجیستر شدن...", "warning"); });
    ziVoipUa.on("registered", markVoipReady);
    ziVoipUa.on("registrationFailed", (event) => { setConnectionBadge("خطا در اتصال", "danger"); setStatus(`ثبت مرورگر ناموفق بود: ${(event && event.cause) || "نامشخص"}`, "danger"); setButtons({ canCall: false, canMute: false, activeCall: false }); ziVoipRegistrationPromise = null; });
    ziVoipUa.on("disconnected", () => {
      ziVoipUa = null;
      ziVoipRegistrationPromise = null;
      setButtons({ canCall: false, canMute: false, activeCall: false });
      if (ziVoipStoppedForIdle) {
        setConnectionBadge("آماده اتصال", "warning");
        setStatus("برای صرفه‌جویی، اتصال تماس بعد از غیرفعال بودن بسته شد.", "warning");
        setReconnectVisible(true);
        return;
      }
      setConnectionBadge("قطع شد", "danger");
      setStatus("اتصال مرورگر با سرور قطع شد. در حال تلاش دوباره...", "danger");
      window.setTimeout(() => { ensureRegistered().catch((error) => setStatus(error.message || "اتصال دوباره ناموفق بود.", "danger")); }, 1500);
    });
    ziVoipUa.start();
    return ziVoipUa;
  })();
  return ziVoipRegistrationPromise;
}

function stopVoipForIdle() {
  if (ziVoipSession) return;
  ziVoipStoppedForIdle = true;
  try { if (ziVoipUa && ziVoipUa.stop) ziVoipUa.stop(); } catch {}
  ziVoipUa = null;
  ziVoipRegistrationPromise = null;
  setButtons({ canCall: false, canMute: false, activeCall: false });
  setConnectionBadge("آماده اتصال", "warning");
  setStatus("برای ادامه تماس، اتصال مجدد را بزنید.", "warning");
  setReconnectVisible(true);
}

function scheduleVoipIdleStop() {
  if (ziVoipIdleTimer) window.clearTimeout(ziVoipIdleTimer);
  ziVoipIdleTimer = window.setTimeout(stopVoipForIdle, ZI_VOIP_IDLE_MS);
}

function cancelVoipIdleStop() {
  if (ziVoipIdleTimer) {
    window.clearTimeout(ziVoipIdleTimer);
    ziVoipIdleTimer = null;
  }
}

async function placeCall() {
  const destinationInput = byId("destination-input");
  const destination = sanitizeDialString((destinationInput && destinationInput.value) || "").trim();
  if (!destination) { setStatus("اول شماره مقصد را وارد کنید.", "danger"); return; }
  if (ziVoipSession) {
    try { ziVoipSession.terminate(); } catch {}
    finishSession("تماس قبلی بسته شد.");
  }
  setStatus("در حال آماده سازی تماس...", "warning");
  setButtons({ canCall: true, canMute: true, activeCall: true });
  await startRingback();
  const ua = await ensureRegistered();
  const stream = await getMedia();
  await unlockRemoteAudioContext();
  ziVoipSession = ua.call(`sip:${destination}@${window.location.hostname}`, {
    eventHandlers: createSessionEventHandlers(() => ziVoipSession),
    mediaStream: stream,
    mediaConstraints: { audio: true, video: false },
    pcConfig: { iceServers: [], bundlePolicy: "max-bundle", rtcpMuxPolicy: "require" },
    rtcOfferConstraints: { offerToReceiveAudio: true, offerToReceiveVideo: false },
  });
  startCallWatchdog();
  setStatus("در حال برقراری تماس...", "warning");
  setButtons({ canCall: true, canMute: true, activeCall: true });
}

function hangupActiveCall() {
  if (!ziVoipSession) return;
  stopRingback();
  try { ziVoipSession.terminate(); } catch {}
  finishSession("تماس قطع شد.");
}

function sendDtmf(value) { if (ziVoipSession && ziVoipSession.isEstablished()) ziVoipSession.sendDTMF(value); }

function showContactNotes({ id = "", name = "", phone = "", notes = "" } = {}) {
  const panel = byId("contact-note-panel");
  if (!panel || !id) return;
  ziVoipActiveContactId = String(id);
  byId("active-contact-name").textContent = name || phone;
  byId("active-contact-phone").textContent = phone || "";
  byId("active-contact-notes").value = notes || "";
  panel.hidden = false;
}

function hideContactNotes() {
  const panel = byId("contact-note-panel");
  ziVoipActiveContactId = "";
  if (byId("active-contact-name")) byId("active-contact-name").textContent = "";
  if (byId("active-contact-phone")) byId("active-contact-phone").textContent = "";
  if (byId("active-contact-notes")) byId("active-contact-notes").value = "";
  if (panel) panel.hidden = true;
}

async function lookupContactForNumber(phone) {
  const normalized = sanitizeDialString(phone || "");
  const panel = byId("contact-note-panel");
  if (!normalized || normalized.length < 4 || !panel) {
    if (!normalized) hideContactNotes();
    return;
  }
  try {
    const response = await fetch(`/panel/contact-lookup?phone=${encodeURIComponent(normalized)}`, { credentials: "same-origin" });
    if (!response.ok) return;
    const data = await response.json();
    if (data.found) showContactNotes(data);
  } catch {}
}

function scheduleContactLookup(phone) {
  if (ziVoipLookupTimer) window.clearTimeout(ziVoipLookupTimer);
  ziVoipLookupTimer = window.setTimeout(() => lookupContactForNumber(phone), 300);
}

async function saveActiveContactNotes() {
  if (!ziVoipActiveContactId) return;
  const notesEl = byId("active-contact-notes");
  const notes = (notesEl && notesEl.value) || "";
  const body = new URLSearchParams();
  body.set("contact_id", ziVoipActiveContactId);
  body.set("notes", notes);
  try {
    await fetch("/panel/contact-notes", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body,
    });
    setStatus("یادداشت مخاطب ذخیره شد.", "success");
  } catch {
    setStatus("ذخیره یادداشت ناموفق بود.", "danger");
  }
}

function setupDialer() {
  const destinationInput = byId("destination-input");
  const isMobile = window.matchMedia("(max-width: 980px)").matches;
  if (isMobile && destinationInput) {
    destinationInput.setAttribute("readonly", "readonly");
    destinationInput.setAttribute("inputmode", "none");
    destinationInput.addEventListener("focus", () => destinationInput.blur());
    destinationInput.addEventListener("touchstart", (event) => {
      event.preventDefault();
      destinationInput.blur();
    }, { passive: false });
  }
  normalizeDialInput(destinationInput);
  if (destinationInput) destinationInput.addEventListener("input", () => {
    const value = normalizeDialInput(destinationInput);
    if (!value) hideContactNotes();
    scheduleContactLookup(value);
  });
  if (destinationInput) destinationInput.addEventListener("keydown", async (event) => {
    if (event.key !== "Enter") return;
    event.preventDefault();
    try {
      if (ziVoipSession) hangupActiveCall();
      else await placeCall();
    } catch (error) {
      finishSession(error.message || "برقراری تماس ناموفق بود.", "danger");
    }
  });
  if (destinationInput) destinationInput.addEventListener("paste", () => window.setTimeout(() => normalizeDialInput(destinationInput), 0));
  document.querySelectorAll(".dial-key").forEach((button) => {
    button.addEventListener("click", () => {
      if (!destinationInput) return;
      destinationInput.value = normalizeDialInput(destinationInput) + button.dataset.value;
      normalizeDialInput(destinationInput);
      scheduleContactLookup(destinationInput.value);
      destinationInput.focus();
      sendDtmf(button.dataset.value);
    });
  });
  if (byId("clear-button")) byId("clear-button").addEventListener("click", () => { if (!destinationInput) return; destinationInput.value = ""; hideContactNotes(); destinationInput.focus(); });
  if (byId("dial-submit")) byId("dial-submit").addEventListener("click", async () => {
    try {
      if (ziVoipSession) {
        hangupActiveCall();
      } else {
        await placeCall();
      }
    } catch (error) {
      finishSession(error.message || "برقراری تماس ناموفق بود.", "danger");
    }
  });
  if (byId("mute-button")) byId("mute-button").addEventListener("click", () => {
    if (!ziVoipLocalStream) return;
    ziVoipMicEnabled = !ziVoipMicEnabled;
    ziVoipLocalStream.getAudioTracks().forEach((track) => { track.enabled = ziVoipMicEnabled; });
    updateMuteButton();
  });
  if (byId("speaker-button")) byId("speaker-button").addEventListener("click", async () => {
    ziVoipSpeakerEnabled = !ziVoipSpeakerEnabled;
    await applySpeakerMode();
    setStatus(ziVoipSpeakerEnabled ? "صدای تماس تقویت شد." : "تقویت صدا خاموش شد.", "success");
  });
  if (byId("save-contact-notes")) byId("save-contact-notes").addEventListener("click", saveActiveContactNotes);
  if (byId("close-contact-notes")) byId("close-contact-notes").addEventListener("click", hideContactNotes);
  if (byId("reconnect-button")) byId("reconnect-button").addEventListener("click", () => {
    if (ziVoipUa && !ziVoipStoppedForIdle) {
      markVoipReady();
      return;
    }
    setConnectionBadge("در حال اتصال", "warning");
    setStatus("در حال اتصال مجدد...", "warning");
    setReconnectVisible(false);
    ensureRegistered()
      .then(() => { if (ziVoipUa) markVoipReady(); })
      .catch((error) => { setReconnectVisible(true); setStatus(error.message || "اتصال مجدد ناموفق بود.", "danger"); });
  });
  if (!document.documentElement.dataset.ziContactPickBound) {
    document.documentElement.dataset.ziContactPickBound = "1";
    document.addEventListener("click", (event) => {
      const button = event.target.closest(".contact-pick");
      const input = byId("destination-input");
      if (!button || !input) return;
      input.value = button.dataset.phone || "";
      showContactNotes({
        id: button.dataset.contactId || "",
        name: button.dataset.name || "",
        phone: button.dataset.phone || "",
        notes: button.dataset.notes || "",
      });
      input.focus();
    });
    document.addEventListener("click", async (event) => {
      const button = event.target.closest(".contact-call-button");
      const input = byId("destination-input");
      if (!button || !input) return;
      event.preventDefault();
      input.value = button.dataset.phone || "";
      showContactNotes({
        id: button.dataset.contactId || "",
        name: button.dataset.name || "",
        phone: button.dataset.phone || "",
        notes: button.dataset.notes || "",
      });
      input.focus();
      try {
        if (ziVoipSession) hangupActiveCall();
        await placeCall();
      } catch (error) {
        finishSession(error.message || "برقراری تماس ناموفق بود.", "danger");
      }
    });
  }
  scheduleContactLookup((destinationInput && destinationInput.value) || "");
}

function initZiVoipPhone() {
  if (!byId("destination-input")) return;
  cancelVoipIdleStop();
  ziVoipRemoteAudio = byId("remote-audio");
  ensureRemoteAudioElement();
  setupDialer();
  updateMuteButton();
  if (ziVoipUa) {
    markVoipReady();
  } else if (ziVoipStoppedForIdle) {
    setConnectionBadge("آماده اتصال", "warning");
    setStatus("برای ادامه تماس، اتصال مجدد را بزنید.", "warning");
    setButtons({ canCall: false, canMute: false, activeCall: false });
    setReconnectVisible(true);
  } else {
    setButtons({ canCall: false, canMute: false, activeCall: false });
    setConnectionBadge("در حال اتصال", "warning");
    setStatus("در حال اتصال خودکار به مرکز تماس...", "warning");
    ensureRegistered().catch((error) => { setConnectionBadge("خطا در اتصال", "danger"); setStatus(error.message || "اتصال اولیه ناموفق بود.", "danger"); });
  }
}

if (document.readyState === "loading") {
  window.addEventListener("load", initZiVoipPhone);
} else {
  initZiVoipPhone();
}
window.__ziVoipResume = initZiVoipPhone;
window.__ziVoipCleanup = () => {
  scheduleVoipIdleStop();
};
})();
