(function () {
  'use strict';

  var ROWS = [
    ['fajr', 'Fajr', false], ['sunrise', 'Sunrise', true], ['dhuhr', 'Dhuhr', false],
    ['asr', 'Asr', false], ['maghrib', 'Maghrib', false], ['isha', 'Isha', false]
  ];
  var REFRESH_MS = 10 * 60 * 1000;

  var $ = function (id) { return document.getElementById(id); };
  var state = { day: null, next: null, target: 0, announcedKey: '', due: false };
  var refetchTimer = null;

  // ---- theme -------------------------------------------------------------
  function storedTheme() {
    try { return localStorage.getItem('waqt-theme'); } catch (e) { return null; }
  }
  function applyTheme(t) {
    if (t === 'light' || t === 'dark') document.documentElement.setAttribute('data-theme', t);
  }
  function currentIsDark() {
    var t = document.documentElement.getAttribute('data-theme');
    if (t) return t === 'dark';
    return window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
  }
  applyTheme(storedTheme());
  $('theme').addEventListener('click', function () {
    var t = currentIsDark() ? 'light' : 'dark';
    applyTheme(t);
    try { localStorage.setItem('waqt-theme', t); } catch (e) { /* storage unavailable */ }
  });

  // ---- formatting --------------------------------------------------------
  function fmtTime(iso, tz) {
    try {
      return new Intl.DateTimeFormat(undefined, { hour: 'numeric', minute: '2-digit', timeZone: tz }).format(new Date(iso));
    } catch (e) { return iso.slice(11, 16); }
  }
  function pad(n) { return n < 10 ? '0' + n : String(n); }
  function fmtCountdown(sec) {
    if (sec < 0) sec = 0;
    return pad(Math.floor(sec / 3600)) + ':' + pad(Math.floor(sec % 3600 / 60)) + ':' + pad(sec % 60);
  }
  function cap(s) { return s.charAt(0).toUpperCase() + s.slice(1); }

  // ---- rendering ---------------------------------------------------------
  function showError(msg) {
    var el = $('error');
    el.textContent = msg || '';
    el.hidden = !msg;
  }

  function renderDay() {
    var d = state.day;
    if (!d) return;
    var tz = d.location.timezone;
    $('location').textContent = d.location.name || 'Prayer times';
    $('hijri').textContent = d.hijri.formatted;
    try {
      var dt = new Date(d.timings.dhuhr);
      $('gregorian').textContent = new Intl.DateTimeFormat(undefined,
        { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric', timeZone: tz }).format(dt);
    } catch (e) { $('gregorian').textContent = d.date; }
    $('method').textContent = 'Method: ' + d.method.replace(/_/g, ' ') + ' · Asr: ' + d.asr;

    var body = $('rows');
    body.textContent = '';
    var nextName = state.next ? state.next.prayer : '';
    ROWS.forEach(function (r) {
      var tr = document.createElement('tr');
      if (r[2]) tr.className = 'minor';
      if (r[0] === nextName) tr.className = 'next';
      var th = document.createElement('th');
      th.scope = 'row';
      th.textContent = r[1];
      var td = document.createElement('td');
      td.textContent = fmtTime(d.timings[r[0]], tz);
      tr.appendChild(th);
      tr.appendChild(td);
      body.appendChild(tr);
    });
  }

  function renderNext() {
    var n = state.next;
    if (!n) return;
    var tz = state.day ? state.day.location.timezone : undefined;
    $('next-name').textContent = cap(n.prayer);
    $('next-time').textContent = fmtTime(n.time, tz);
  }

  function tick() {
    if (!state.next) return;
    var left = Math.round((state.target - Date.now()) / 1000);
    $('countdown').textContent = fmtCountdown(left);
    // Screen readers get one polite update per minute, not one per second.
    var key = state.next.prayer + ':' + Math.floor(left / 60);
    if (key !== state.announcedKey) {
      state.announcedKey = key;
      $('announce').textContent = cap(state.next.prayer) + ' in ' + Math.max(0, Math.ceil(left / 60)) + ' minutes';
    }
    if (left <= 0 && !state.due) { state.due = true; schedule(1500); }
  }

  // ---- data --------------------------------------------------------------
  function getJSON(url) {
    return fetch(url, { headers: { Accept: 'application/json' }, cache: 'no-store' }).then(function (r) {
      return r.json().then(function (j) {
        if (!r.ok) throw new Error(j && j.error ? j.error : 'HTTP ' + r.status);
        return j;
      });
    });
  }

  function schedule(ms) {
    clearTimeout(refetchTimer);
    refetchTimer = setTimeout(load, ms);
  }

  function load() {
    Promise.all([getJSON('/api/v1/today'), getJSON('/api/v1/next')]).then(function (res) {
      state.day = res[0];
      state.next = res[1];
      state.due = false;
      // Anchor to the server's remaining seconds so a skewed client clock cannot distort the countdown.
      state.target = Date.now() + res[1].seconds_remaining * 1000;
      showError('');
      renderDay();
      renderNext();
      tick();
      schedule(Math.min(REFRESH_MS, Math.max(1000, res[1].seconds_remaining * 1000 + 1000)));
    }).catch(function (e) {
      showError('Could not load prayer times: ' + e.message);
      schedule(30000);
    });
  }

  setInterval(tick, 1000);
  document.addEventListener('visibilitychange', function () {
    if (!document.hidden) load();
  });
  load();
})();
