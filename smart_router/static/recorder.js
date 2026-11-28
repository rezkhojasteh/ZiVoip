(() => {
  const tr = (text) => window.ZiI18n?.t(text) || text;
  const tabIds = ["test", "routes", "knowledge", "prompts", "accounts", "calls", "requests", "ratings", "notes", "reports"];
  const showTab = (id) => {
    const fallback = document.querySelector(".side-link[href^='#']")?.getAttribute("href")?.slice(1) || "test";
    const active = tabIds.includes(id) && document.getElementById(id) ? id : fallback;
    tabIds.forEach((tabId) => {
      const section = document.getElementById(tabId);
      if (section) section.hidden = tabId !== active;
    });
    document.querySelectorAll(".side-link[href^='#']").forEach((link) => {
      link.classList.toggle("active", link.getAttribute("href") === `#${active}`);
    });
  };
  if (document.querySelector(".layout")) {
    document.querySelectorAll(".side-link[href^='#']").forEach((link) => {
      link.addEventListener("click", (event) => {
        event.preventDefault();
        const id = link.getAttribute("href").slice(1);
        history.replaceState(null, "", `#${id}`);
        showTab(id);
      });
    });
    showTab(location.hash.replace("#", "") || "test");
    window.addEventListener("hashchange", () => showTab(location.hash.replace("#", "")));
  }
})();

(() => {
  let activeKeywordBox = null;
  document.querySelectorAll("#knowledge textarea").forEach((textarea) => {
    textarea.addEventListener("focus", () => { activeKeywordBox = textarea; });
  });
  document.querySelectorAll(".keyword-suggestion").forEach((button) => {
    button.addEventListener("click", () => {
      const target = activeKeywordBox || document.querySelector("#knowledge textarea");
      if (!target) return;
      const word = button.dataset.word || button.textContent.trim();
      const current = target.value.trim();
      target.value = current ? `${current}, ${word}` : word;
      target.focus();
    });
  });
})();

(() => {
  const tr = (text) => window.ZiI18n?.t(text) || text;
  const form = document.getElementById("voice-form");
  if (!form) return;
  const start = document.getElementById("record-start");
  const stop = document.getElementById("record-stop");
  const preview = document.getElementById("record-preview");
  const state = document.getElementById("record-state");
  const fileInput = form.querySelector('input[type="file"][name="audio"]');
  let recorder = null;
  let chunks = [];
  let timer = null;
  let startedAt = 0;

  const setState = (text) => { if (state) state.textContent = tr(text); };

  start?.addEventListener("click", async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      chunks = [];
      recorder = new MediaRecorder(stream, { mimeType: MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : undefined });
      recorder.ondataavailable = (event) => {
        if (event.data && event.data.size) chunks.push(event.data);
      };
      recorder.onstop = () => {
        const blob = new Blob(chunks, { type: recorder.mimeType || "audio/webm" });
        const file = new File([blob], "microphone.webm", { type: blob.type });
        const transfer = new DataTransfer();
        transfer.items.add(file);
        fileInput.files = transfer.files;
        preview.src = URL.createObjectURL(blob);
        preview.hidden = false;
        stream.getTracks().forEach((track) => track.stop());
        setState("ضبط آماده ارسال است.");
      };
      recorder.start();
      startedAt = Date.now();
      form.classList.add("is-recording");
      timer = window.setInterval(() => {
        const seconds = Math.floor((Date.now() - startedAt) / 1000);
        const label = tr("در حال ضبط... {seconds} ثانیه").replace("{seconds}", seconds);
        setState(label);
      }, 500);
      start.disabled = true;
      stop.disabled = false;
      setState("در حال ضبط...");
    } catch (error) {
      setState(`${tr("دسترسی به میکروفون ممکن نشد:")} ${error.message}`);
    }
  });

  stop?.addEventListener("click", () => {
    if (recorder && recorder.state !== "inactive") recorder.stop();
    window.clearInterval(timer);
    form.classList.remove("is-recording");
    start.disabled = false;
    stop.disabled = true;
  });
})();

(() => {
  const tr = (text) => window.ZiI18n?.t(text) || text;
  document.querySelectorAll(".prompt-recorder").forEach((box) => {
    const start = box.querySelector(".prompt-start");
    const stop = box.querySelector(".prompt-stop");
    const input = box.querySelector('input[type="file"]');
    const preview = box.querySelector(".prompt-preview");
    let recorder = null;
    let chunks = [];
    let timer = null;

    start?.addEventListener("click", async () => {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        chunks = [];
        recorder = new MediaRecorder(stream, { mimeType: MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : undefined });
        recorder.ondataavailable = (event) => {
          if (event.data && event.data.size) chunks.push(event.data);
        };
        recorder.onstop = () => {
          const blob = new Blob(chunks, { type: recorder.mimeType || "audio/webm" });
          const file = new File([blob], `${box.dataset.prompt || "prompt"}.webm`, { type: blob.type });
          const transfer = new DataTransfer();
          transfer.items.add(file);
          input.files = transfer.files;
          preview.src = URL.createObjectURL(blob);
          preview.hidden = false;
          stream.getTracks().forEach((track) => track.stop());
        };
        recorder.start();
        const startedAt = Date.now();
        box.classList.add("is-recording");
        timer = window.setInterval(() => {
          start.textContent = `${tr("در حال ضبط")} ${Math.floor((Date.now() - startedAt) / 1000)}s`;
        }, 500);
        start.disabled = true;
        stop.disabled = false;
      } catch (error) {
        alert(`${tr("دسترسی به میکروفون ممکن نشد:")} ${error.message}`);
      }
    });

    stop?.addEventListener("click", () => {
      if (recorder && recorder.state !== "inactive") recorder.stop();
      window.clearInterval(timer);
      box.classList.remove("is-recording");
      start.textContent = tr("ضبط");
      start.disabled = false;
      stop.disabled = true;
    });
  });
})();

(() => {
  const tr = (text) => window.ZiI18n?.t(text) || text;
  const root = document.getElementById("call-test");
  if (!root) return;
  const start = document.getElementById("call-start");
  const hangup = document.getElementById("call-hangup");
  const status = document.getElementById("call-status");
  const detail = document.getElementById("call-detail");
  const resultBox = document.getElementById("call-result");
  const confirmBox = document.getElementById("call-confirm");
  const led = document.getElementById("call-led");
  const audio = document.getElementById("call-audio");
  const silenceMs = Math.max(1500, Number(root.dataset.silence || 4) * 1000);
  const maxMs = Math.max(8000, Number(root.dataset.max || 25) * 1000);
  let recorder = null;
  let stream = null;
  let chunks = [];
  let monitorTimer = null;
  let maxTimer = null;
  let latestResult = null;
  let ended = false;

  const setStatus = (text, subtext = "") => {
    status.textContent = tr(text);
    detail.textContent = tr(subtext);
  };

  const resetUi = () => {
    ended = false;
    latestResult = null;
    resultBox.hidden = true;
    resultBox.textContent = "";
    confirmBox.hidden = true;
    led.classList.remove("active", "recording");
    start.disabled = false;
    hangup.disabled = true;
  };

  const stopStream = () => {
    if (stream) stream.getTracks().forEach((track) => track.stop());
    stream = null;
    window.clearInterval(monitorTimer);
    window.clearTimeout(maxTimer);
  };

  const playPrompt = (url) => new Promise((resolve) => {
    if (!url || ended) {
      resolve(false);
      return;
    }
    let settled = false;
    const finish = (played) => {
      if (settled) return;
      settled = true;
      resolve(played);
    };
    audio.src = url;
    audio.onended = () => finish(true);
    audio.onerror = () => finish(false);
    audio.onpause = () => finish(false);
    audio.play().catch(() => finish(false));
  });

  const showResult = (data) => {
    const service = data.service_label || data.service || "-";
    const department = data.department_label || data.department || "-";
    const confidence = typeof data.confidence === "number" ? data.confidence.toFixed(2) : "-";
    resultBox.hidden = false;
    resultBox.innerHTML = `
      <span>${tr("متن")}: ${data.text || data.asr?.text || "-"}</span>
      <span>${tr("تشخیص")}: ${service} / ${department}</span>
      <span>${tr("اطمینان")}: ${confidence}</span>
    `;
  };

  const finishAction = async (data) => {
    if (ended) return;
    confirmBox.hidden = true;
    if (data.register_request) {
      setStatus("ثبت درخواست", "صوت ثبت درخواست پخش می‌شود و تماس آزمایشی پایان می‌یابد.");
      await playPrompt(data.request_registered_prompt_url || data.global_request_prompt_url);
      setStatus("درخواست ثبت شد", "این تست بدون ارسال پیامک انجام شد.");
      led.classList.remove("active", "recording");
      hangup.disabled = true;
      start.disabled = false;
      return;
    }
    if (data.should_route) {
      setStatus("انتقال به اپراتور", `${tr("مقصد شبیه‌سازی‌شده:")} ${data.destination || "-"}`);
      led.classList.remove("recording");
      hangup.disabled = true;
      start.disabled = false;
      return;
    }
    setStatus("بازگشت به IVR", "اطمینان کافی نبود یا کاربر تایید نکرد.");
    led.classList.remove("active", "recording");
    hangup.disabled = true;
    start.disabled = false;
  };

  const sendAudio = async (blob) => {
    const body = new FormData();
    body.append("audio", new File([blob], "browser-call.webm", { type: blob.type || "audio/webm" }));
    setStatus("در حال پردازش", "صدا به همان مسیر تشخیص تماس ارسال شد.");
    const csrf = document.querySelector('meta[name="csrf-token"]')?.content || "";
    const response = await fetch("/smart-router/api/test-call", { method: "POST", body, headers: { "X-CSRF-Token": csrf } });
    if (!response.ok) throw new Error("پردازش صوت ناموفق بود.");
    const data = await response.json();
    latestResult = data;
    showResult(data);
    if (data.confirm_prompt_url) {
      setStatus("نیاز به تایید", "صوت تایید مقصد پخش شد. کلید ۱ یا ۰ را انتخاب کنید.");
      await playPrompt(data.confirm_prompt_url);
      confirmBox.hidden = false;
      return;
    }
    await finishAction(data);
  };

  const stopRecording = () => {
    if (recorder && recorder.state !== "inactive") recorder.stop();
  };

  const startRecording = async () => {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    chunks = [];
    recorder = new MediaRecorder(stream, { mimeType: MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : undefined });
    recorder.ondataavailable = (event) => {
      if (event.data && event.data.size) chunks.push(event.data);
    };
    recorder.onstop = async () => {
      stopStream();
      led.classList.remove("recording");
      if (ended) return;
      try {
        await sendAudio(new Blob(chunks, { type: recorder.mimeType || "audio/webm" }));
      } catch (error) {
        setStatus("خطا در تست تماس", error.message);
        start.disabled = false;
        hangup.disabled = true;
      }
    };

    const context = new (window.AudioContext || window.webkitAudioContext)();
    const source = context.createMediaStreamSource(stream);
    const analyser = context.createAnalyser();
    analyser.fftSize = 512;
    source.connect(analyser);
    const data = new Uint8Array(analyser.frequencyBinCount);
    let heardVoice = false;
    let lastVoice = Date.now();
    recorder.start();
    led.classList.add("recording");
    setStatus("در حال ضبط پاسخ", "با سکوت طولانی یا قطع تماس، ضبط متوقف می‌شود.");

    monitorTimer = window.setInterval(() => {
      analyser.getByteFrequencyData(data);
      const volume = data.reduce((sum, value) => sum + value, 0) / data.length;
      if (volume > 14) {
        heardVoice = true;
        lastVoice = Date.now();
        if (!audio.paused) {
          audio.pause();
          setStatus("در حال ضبط پاسخ", "صحبت کاربر تشخیص داده شد و پخش خوش‌آمد متوقف شد.");
        }
      }
      if (heardVoice && Date.now() - lastVoice > silenceMs) {
        stopRecording();
        context.close();
      }
    }, 250);
    maxTimer = window.setTimeout(() => {
      stopRecording();
      context.close();
    }, maxMs);
  };

  start?.addEventListener("click", async () => {
    resetUi();
    ended = false;
    start.disabled = true;
    hangup.disabled = false;
    led.classList.add("active");
    try {
      await startRecording();
      setStatus("پخش خوش‌آمد", "اگر حین خوش‌آمد صحبت کنید، پخش قطع و ضبط ادامه پیدا می‌کند.");
      await playPrompt("/smart-router/sound/global/welcome");
      if (!ended && recorder && recorder.state !== "inactive") {
        setStatus("در حال ضبط پاسخ", "با سکوت طولانی یا قطع تماس، ضبط متوقف می‌شود.");
      }
    } catch (error) {
      setStatus("خطا در شروع تست", error.message);
      resetUi();
      stopStream();
    }
  });

  hangup?.addEventListener("click", () => {
    ended = true;
    audio.pause();
    stopRecording();
    stopStream();
    setStatus("تماس آزمایشی قطع شد", "هیچ پیامکی برای تست تماس ارسال نمی‌شود.");
    resetUi();
  });

  confirmBox.querySelectorAll("button[data-digit]").forEach((button) => {
    button.addEventListener("click", async () => {
      if (!latestResult) return;
      if (button.dataset.digit === "1") {
        await finishAction(latestResult);
      } else {
        latestResult.should_route = false;
        latestResult.register_request = false;
        await finishAction(latestResult);
      }
    });
  });
})();
