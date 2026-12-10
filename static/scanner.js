// Escáner de códigos QR con la cámara (jsQR / BarcodeDetector). Rellena el input recibido.
function mountScanner(input) {
  const area = document.getElementById('scan-area'), idle = document.getElementById('scan-idle'),
        live = document.getElementById('scan-live'), video = document.getElementById('scan-video'),
        msg = document.getElementById('scan-msg');
  const canvas = document.createElement('canvas'), ctx = canvas.getContext('2d', { willReadFrequently: true });
  const detector = ('BarcodeDetector' in window) ? new BarcodeDetector({ formats: ['qr_code'] }) : null;
  let stream = null, raf = null, busy = false;

  const say = (t, ok) => { msg.hidden = !t; msg.textContent = t || ''; msg.className = 'xs scan-msg ' + (ok ? 'ok' : 'bad'); };

  function stop() {
    cancelAnimationFrame(raf);
    if (stream) stream.getTracks().forEach(t => t.stop());
    stream = null; area.classList.remove('live'); idle.hidden = false; live.hidden = true;
  }
  function found(code) {
    stop();
    input.value = String(code).trim().toUpperCase();
    input.dispatchEvent(new Event('input', { bubbles: true }));
    say('Código leído correctamente: ' + input.value, true);
  }
  async function tick() {
    if (!stream) return;
    if (video.readyState >= 2 && !busy) {
      busy = true;
      try {
        if (detector) {
          const r = await detector.detect(video);
          if (r.length) { found(r[0].rawValue); return; }
        } else {
          canvas.width = video.videoWidth; canvas.height = video.videoHeight;
          ctx.drawImage(video, 0, 0);
          const img = ctx.getImageData(0, 0, canvas.width, canvas.height);
          const c = jsQR(img.data, img.width, img.height, { inversionAttempts: 'dontInvert' });
          if (c && c.data) { found(c.data); return; }
        }
      } catch (e) { /* seguir intentando */ }
      busy = false;
    }
    raf = requestAnimationFrame(tick);
  }
  async function start() {
    say('');
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      say('La cámara no está disponible en este navegador. Escriba el código manualmente.', false); return;
    }
    try {
      stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: 'environment' } }, audio: false });
      video.srcObject = stream; await video.play();
      area.classList.add('live'); idle.hidden = true; live.hidden = false; busy = false;
      raf = requestAnimationFrame(tick);
    } catch (e) {
      stream = null;
      say('No se pudo abrir la cámara (permiso denegado o sin cámara). Escriba el código manualmente.', false);
    }
  }
  area.addEventListener('click', () => { if (!area.classList.contains('live')) start(); });
  document.getElementById('scan-close').addEventListener('click', (e) => { e.stopPropagation(); stop(); });
  window.addEventListener('pagehide', stop);
}
