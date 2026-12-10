// Interacciones comunes de MediCare
document.addEventListener('DOMContentLoaded', () => {
  // Mayúsculas automáticas en códigos
  document.querySelectorAll('[data-upper]').forEach(i =>
    i.addEventListener('input', () => { const p = i.selectionStart; i.value = i.value.toUpperCase(); i.setSelectionRange(p, p); }));

  // Login: mostrar contraseña, departamentos (solo salud, máx. 3)
  const toggle = document.getElementById('toggle-pass');
  if (toggle) {
    const pass = document.getElementById('password');
    toggle.addEventListener('click', () => {
      const show = pass.type === 'password';
      pass.type = show ? 'text' : 'password';
      toggle.querySelector('.eye-on').hidden = show;
      toggle.querySelector('.eye-off').hidden = !show;
    });
  }
  const box = document.getElementById('dept-box');
  if (box) {
    const checks = box.querySelectorAll('input[type=checkbox]'), count = document.getElementById('dept-count');
    const refreshRole = () => { const r = document.querySelector('[name=role]:checked'); box.hidden = !(r && r.value === 'salud'); };
    const refreshChecks = () => {
      const n = [...checks].filter(c => c.checked).length;
      count.textContent = n + ' de 3 seleccionados';
      const sel = [...checks].filter(c => c.checked).map(c => c.value);
      const lbl = document.getElementById('dept-label');
      if (lbl) lbl.textContent = sel.length ? sel.join(', ') : 'Seleccione departamento(s)';
      checks.forEach(c => { c.disabled = !c.checked && n >= 3; c.closest('.dept').classList.toggle('disabled', c.disabled); });
    };
    const tg = document.getElementById('dept-toggle'), panel = document.getElementById('dept-panel');
    if (tg) tg.addEventListener('click', () => {
      const open = panel.classList.toggle('open');
      tg.classList.toggle('open', open); tg.setAttribute('aria-expanded', open);
      if (open) setTimeout(() => panel.scrollIntoView({ behavior: 'smooth', block: 'nearest' }), 50);
    });
    document.querySelectorAll('[name=role]').forEach(r => r.addEventListener('change', refreshRole));
    checks.forEach(c => c.addEventListener('change', refreshChecks));
    refreshRole(); refreshChecks();
  }
  const lf = document.getElementById('login-form');
  if (lf) lf.addEventListener('submit', () => {
    const b = document.getElementById('login-btn');
    setTimeout(() => { b.disabled = true; b.innerHTML = '<span class="spinner"></span> Verificando credenciales...'; }, 0);
  });

  // Auditoría: expandir detalle
  document.querySelectorAll('[data-toggle]').forEach(h => h.addEventListener('click', () => {
    const d = document.getElementById(h.dataset.toggle);
    d.hidden = !d.hidden;
    h.closest('.log').classList.toggle('open', !d.hidden);
  }));

  // Formularios AJAX: envían a Flask y muestran confirmación
  document.querySelectorAll('form[data-ajax]').forEach(form => {
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const err = form.querySelector('.form-error');
      if (err) err.hidden = true;
      const btn = form.querySelector('button[type=submit]');
      if (btn) btn.disabled = true;
      try {
        const r = await fetch(form.action, { method: 'POST', body: new FormData(form) });
        const j = await r.json();
        if (!j.ok) {
          if (err) { err.textContent = j.error || 'No se pudo enviar.'; err.hidden = false; err.scrollIntoView({ block: 'center' }); }
          if (btn) btn.disabled = false;
          return;
        }
        const screen = document.querySelector('.app');
        const ov = document.createElement('div');
        ov.className = 'overlay';
        ov.innerHTML = '<div class="modal"><div class="modal-icon green"><svg class="icon w-10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg></div><h3></h3><p>Registrado correctamente en el sistema.</p></div>';
        ov.querySelector('h3').textContent = j.message || 'Enviado';
        screen.appendChild(ov);
        setTimeout(() => { location.href = j.redirect || '/'; }, 1700);
      } catch (x) {
        if (err) { err.textContent = 'Error de conexión con el servidor.'; err.hidden = false; }
        if (btn) btn.disabled = false;
      }
    });
  });
});
