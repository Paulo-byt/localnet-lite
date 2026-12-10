(function () {
  // Each figure.replay replays a recorded transcript: commands typed, output as recorded,
  // only the waiting sped up. Without JavaScript, or with reduced motion, the static
  // transcript shows instead.
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  function setup(fig) {
    var data = JSON.parse(document.getElementById(fig.dataset.transcript).textContent);
    var anim = fig.querySelector(".anim");
    var stat = fig.querySelector(".static");
    var replay = fig.querySelector(".replay-btn");
    anim.hidden = false;
    stat.className += " visually-hidden";
    replay.hidden = false;
    var timer = null;
    function line(text, cls) {
      var span = document.createElement("span");
      if (cls) span.className = cls;
      span.textContent = text;
      anim.appendChild(span);
    }
    function play() {
      clearTimeout(timer);
      anim.textContent = "";
      var steps = [];
      data.entries.forEach(function (e) {
        steps.push({ t: "type", text: e.cmd });
        steps.push({ t: "wait", ms: Math.min(1200, 250 + e.seconds * 40) });
        e.output.split("\n").forEach(function (l) { steps.push({ t: "out", text: l }); });
      });
      var i = 0;
      function next() {
        if (i >= steps.length) return;
        var s = steps[i++];
        if (s.t === "type") {
          line("$ ", "p");
          var k = 0;
          (function typeChar() {
            if (k < s.text.length) { line(s.text[k++]); timer = setTimeout(typeChar, 28); }
            else { line("\n"); timer = setTimeout(next, 150); }
          })();
        } else if (s.t === "wait") {
          timer = setTimeout(next, s.ms);
        } else {
          line(s.text + "\n");
          anim.scrollTop = anim.scrollHeight;
          timer = setTimeout(next, 18);
        }
      }
      next();
    }
    replay.addEventListener("click", play);
    if (fig.dataset.autoplay === "visible" && "IntersectionObserver" in window) {
      var seen = new IntersectionObserver(function (entries) {
        if (entries[0].isIntersecting) { seen.disconnect(); play(); }
      });
      seen.observe(fig);
    } else {
      play();
    }
  }
  Array.prototype.forEach.call(document.querySelectorAll("figure.replay"), setup);
})();
