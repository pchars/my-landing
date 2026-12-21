(function () {
  'use strict';

  var root = document.documentElement;
  var reveals = Array.prototype.slice.call(document.querySelectorAll('.reveal'));

  function show(element) {
    element.classList.add('is-visible');
  }

  /* Blocks already on screen are marked before the `js` class hides the rest,
     so nothing the visitor is looking at blinks. */
  reveals.forEach(function (element) {
    if (element.getBoundingClientRect().top < window.innerHeight) show(element);
  });
  root.classList.add('js');

  if ('IntersectionObserver' in window) {
    var observer = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) return;
        show(entry.target);
        observer.unobserve(entry.target);
      });
    }, { rootMargin: '0px 0px -8% 0px' });
    reveals.forEach(function (element) {
      if (!element.classList.contains('is-visible')) observer.observe(element);
    });
  } else {
    reveals.forEach(show);
  }

  /* Switching language keeps the visitor on the same section. */
  document.querySelectorAll('[data-lang-switch]').forEach(function (link) {
    link.addEventListener('click', function () {
      link.hash = window.location.hash;
    });
  });

  document.querySelectorAll('[data-print]').forEach(function (button) {
    button.addEventListener('click', function () {
      window.print();
    });
  });
})();
