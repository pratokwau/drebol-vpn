"""Лёгкий падающий снег для сайта, кабинета и веб-админки.

Один общий сниппет: canvas поверх фона, но под шапками, тостами и
модалками (z-index:3), клики не перехватывает. Снежинки мелкие,
полупрозрачные, падают очень плавно и медленно с лёгким покачиванием.
При prefers-reduced-motion не запускается, при скрытой вкладке — пауза.
"""

SNOW_SNIPPET = """
<canvas id="drebol-snow" aria-hidden="true" style="position:fixed;inset:0;width:100%;height:100%;pointer-events:none;z-index:3"></canvas>
<script>
(function () {
  if (window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  var cv = document.getElementById("drebol-snow");
  if (!cv || !cv.getContext) return;
  var ctx = cv.getContext("2d");
  var W = 0, H = 0, flakes = [], raf = 0, last = 0;
  function resize() {
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    W = window.innerWidth; H = window.innerHeight;
    cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    var n = Math.min(90, Math.max(28, Math.round(W / 16)));
    flakes = [];
    for (var i = 0; i < n; i++) flakes.push(spawn(true));
  }
  function spawn(anywhere) {
    return {
      x: Math.random() * W,
      y: anywhere ? Math.random() * H : -6,
      r: 0.8 + Math.random() * 1.9,
      speed: 9 + Math.random() * 17,
      sway: 6 + Math.random() * 14,
      phase: Math.random() * Math.PI * 2,
      alpha: 0.22 + Math.random() * 0.45
    };
  }
  function frame(t) {
    raf = requestAnimationFrame(frame);
    var dt = Math.min(0.05, last ? (t - last) / 1000 : 0.016);
    last = t;
    ctx.clearRect(0, 0, W, H);
    ctx.fillStyle = "#ffffff";
    for (var i = 0; i < flakes.length; i++) {
      var f = flakes[i];
      f.y += f.speed * dt;
      f.phase += dt * 0.55;
      if (f.y > H + 6) flakes[i] = f = spawn(false);
      var x = f.x + Math.sin(f.phase) * f.sway;
      ctx.globalAlpha = f.alpha;
      ctx.beginPath();
      ctx.arc(x, f.y, f.r, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.globalAlpha = 1;
  }
  function start() { if (!raf) { last = 0; raf = requestAnimationFrame(frame); } }
  function stop() { if (raf) { cancelAnimationFrame(raf); raf = 0; } }
  document.addEventListener("visibilitychange", function () {
    if (document.hidden) stop(); else start();
  });
  var rt;
  window.addEventListener("resize", function () {
    clearTimeout(rt); rt = setTimeout(resize, 150);
  });
  resize();
  if (!document.hidden) start();
})();
</script>
"""
