from __future__ import annotations

WEB_UI_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>DEN Voice Synth — Local Kizagan-TTS v1.0</title>
  <style>
    :root { color-scheme: dark; font-family: ui-sans-serif, system-ui, sans-serif; }
    body { margin: 0; padding: 2rem; background: #0b1020; color: #e2e8f0; }
    main { max-width: 760px; margin: 0 auto; background: #131b31; padding: 1.75rem; border-radius: 12px; border: 1px solid #263457; }
    h1 { margin-top: 0; font-size: 1.4rem; }
    .badge { display: inline-block; padding: 0.2rem 0.6rem; border-radius: 999px; font-size: 0.78rem; background: #16324f; color: #7dd3fc; margin-bottom: 1rem; }
    label { display: block; margin-top: 0.9rem; font-size: 0.9rem; color: #cbd5e1; }
    input, select, textarea { width: 100%; margin-top: 0.35rem; padding: 0.6rem; border-radius: 8px; border: 1px solid #334155; background: #0f172a; color: #f8fafc; box-sizing: border-box; }
    .row { display: grid; grid-template-columns: repeat(3, 1fr); gap: 0.75rem; }
    button { margin-top: 1.1rem; padding: 0.7rem 1.2rem; border-radius: 8px; border: 0; background: #2563eb; color: #fff; font-weight: 600; cursor: pointer; }
    button:disabled { opacity: 0.5; cursor: progress; }
    .player { margin-top: 1.25rem; padding-top: 1rem; border-top: 1px solid #263457; }
    a { color: #7dd3fc; }
    pre { background: #090e1a; padding: 0.75rem; border-radius: 8px; overflow-x: auto; font-size: 0.8rem; }
  </style>
</head>
<body>
  <main>
    <h1>DEN Voice Synth (Local Kizagan-TTS v1.0)</h1>
    <div class="badge">Apache-2.0 • openbmb/VoxCPM2 • Revision a22aac87 • 48 kHz Local-Only</div>
    <label>Operator Bearer Token
      <input id="token" type="password" placeholder="DEN_VOICE_SYNTH_TOKEN" />
    </label>
    <label>Utterance (EN / TR)
      <textarea id="text" rows="3">Merhaba, bugun birlikte yeni elektrikli arac haberlerini ozetleyecegiz.</textarea>
    </label>
    <div class="row">
      <label>Locale
        <select id="locale">
          <option value="tr">Turkish (tr)</option>
          <option value="en">English (en)</option>
        </select>
      </label>
      <label>Voice Preset
        <select id="voiceId">
          <option value="kizagan-quickstart">Kizagan Quickstart Ref</option>
          <option value="kizagan-default">Kizagan Default</option>
        </select>
      </label>
      <label>Steps
        <input id="steps" type="number" min="4" max="64" value="16" />
      </label>
    </div>
    <div class="row">
      <label>CFG
        <input id="cfg" type="number" step="0.1" min="0.5" max="5.0" value="2.0" />
      </label>
      <label>Seed
        <input id="seed" type="number" min="0" value="42" />
      </label>
      <label>Mandate ID (optional)
        <input id="mandateId" type="text" value="local-ui" />
      </label>
    </div>
    <button id="go">Synthesize Local WAV</button>
    <div class="player" id="result" hidden>
      <audio id="audio" controls style="width: 100%;"></audio>
      <p><a id="download" download="kizagan-output.wav">Download 48 kHz WAV</a></p>
      <pre id="meta"></pre>
    </div>
  </main>
  <script>
    function randHex(bytes) {
      const arr = new Uint8Array(bytes);
      crypto.getRandomValues(arr);
      return Array.from(arr, (b) => b.toString(16).padStart(2, "0")).join("");
    }
    document.getElementById("go").addEventListener("click", async () => {
      const btn = document.getElementById("go");
      const meta = document.getElementById("meta");
      const result = document.getElementById("result");
      btn.disabled = true;
      try {
        const token = document.getElementById("token").value.trim();
        const traceparent = "00-" + randHex(16) + "-" + randHex(8) + "-01";
        const res = await fetch("/api/v1/tts/synthesize", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "Authorization": "Bearer " + token,
            "Idempotency-Key": "ui-" + crypto.randomUUID(),
            "traceparent": traceparent,
            "X-Agent-Mandate-ID": document.getElementById("mandateId").value.trim() || "local-ui"
          },
          body: JSON.stringify({
            text: document.getElementById("text").value,
            locale: document.getElementById("locale").value,
            voiceId: document.getElementById("voiceId").value,
            cfg: Number(document.getElementById("cfg").value),
            steps: Number(document.getElementById("steps").value),
            seed: Number(document.getElementById("seed").value),
            includeWavBase64: true
          })
        });
        const data = await res.json();
        result.hidden = false;
        meta.textContent = JSON.stringify(data, null, 2);
        if (res.ok && data.wavBase64) {
          const url = "data:audio/wav;base64," + data.wavBase64;
          document.getElementById("audio").src = url;
          document.getElementById("download").href = url;
        }
      } finally {
        btn.disabled = false;
      }
    });
  </script>
</body>
</html>
"""
