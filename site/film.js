// The film plays with its sound while it is in view. If the browser holds the sound back,
// it starts silent and the first click or key press lets the sound in.
(() => {
  const film = document.querySelector('#film video'), still = matchMedia('(prefers-reduced-motion: reduce)');
  if (!film) return;
  let mine = false, held = false, seen = false, quiet = false;
  const saved = () => { try { return localStorage.getItem('portfolio-sound') !== 'off'; } catch { return true; } };
  const mute = value => { quiet = value; film.muted = value; };
  const pause = () => { if (!film.paused) { mine = true; film.pause(); } };
  function play() {
    if (held || film.ended || still.matches || document.hidden || !seen) return;
    mute(!saved());
    film.play().catch(error => {
      if (error.name !== 'NotAllowedError' || quiet) return;
      mute(true);
      film.controls = false;
      film.play().catch(() => {});
      ['click', 'keydown'].forEach(type => document.addEventListener(type, letIn, true));
    });
  }
  function letIn(event) {
    if (event.key === 'Escape' || navigator.userActivation?.isActive === false) return;
    ['click', 'keydown'].forEach(type => document.removeEventListener(type, letIn, true));
    film.controls = true;
    mute(false);
  }
  film.addEventListener('pause', () => { if (!mine && !film.ended && !document.hidden) held = true; mine = false; });
  film.addEventListener('play', () => { held = false; });
  film.addEventListener('volumechange', () => {
    if (film.muted === quiet) return;
    quiet = film.muted;
    try { localStorage.setItem('portfolio-sound', quiet ? 'off' : 'on'); } catch { /* Works without storage too. */ }
  });
  document.addEventListener('visibilitychange', () => { if (document.hidden) pause(); else play(); });
  new IntersectionObserver(([entry]) => { seen = entry.isIntersecting; if (seen) play(); else pause(); }, { threshold: .5 }).observe(film);
})();
