/* dv.js — спільне для всіх сторінок сайту Deus Vult.
 *
 * DV.source()            'uwu' | 'freedom' (з ?src=, інакше з localStorage)
 * DV.dataUrl(file)       шлях до data/<file> або data/freedom/<file>
 * DV.loadJson(file, src) fetch + json, з кешем у межах сторінки
 * DV.mountSwitch(el, cb) перемикач джерела; cb(src) при зміні
 * DV.top5(el, items)     картки топ-5
 * DV.esc(s)              екранування для innerHTML (імена гравців — не HTML)
 */
(function () {
  'use strict';
  var KEY = 'dvSource';
  var SOURCES = { uwu: 'Uwu Logs', freedom: 'Freedom Logs' };
  var SITES = { uwu: 'https://uwu-logs.xyz', freedom: 'https://freedomwow-logs.com' };
  var CLASS_COLORS = {
    'Death Knight': '#c41e3a', 'Druid': '#ff7c0a', 'Hunter': '#aad372', 'Mage': '#3fc7eb',
    'Paladin': '#f48cba', 'Priest': '#e0e0e0', 'Rogue': '#fff468', 'Shaman': '#0070dd',
    'Warlock': '#8788ee', 'Warrior': '#c69b3a'
  };

  // корінь сайту = там, де лежить assets/dv.js
  var script = document.currentScript;
  var ROOT = script ? script.src.replace(/assets\/dv\.js(\?.*)?$/, '') : './';

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function source() {
    var q = new URLSearchParams(location.search).get('src');
    if (q && SOURCES[q]) return q;
    try { var v = localStorage.getItem(KEY); if (v && SOURCES[v]) return v; } catch (e) { /* приватний режим */ }
    return 'uwu';
  }

  function setSource(src) {
    if (!SOURCES[src]) return;
    try { localStorage.setItem(KEY, src); } catch (e) { /* приватний режим */ }
    var u = new URL(location.href);
    if (src === 'uwu') u.searchParams.delete('src'); else u.searchParams.set('src', src);
    history.replaceState(null, '', u);
  }

  function dataUrl(file, src) {
    return ROOT + ((src || source()) === 'freedom' ? 'data/freedom/' : 'data/') + file;
  }

  var cache = {};
  function loadJson(file, src) {
    var url = dataUrl(file, src);
    if (!cache[url]) {
      cache[url] = fetch(url).then(function (r) {
        if (!r.ok) throw new Error(r.status + ' ' + url);
        return r.json();
      });
      cache[url].catch(function () { delete cache[url]; });
    }
    return cache[url];
  }

  function mountSwitch(el, onChange, opts) {
    opts = opts || {};
    var cur = source();
    el.innerHTML = '<span class="src-label">Дані</span><div class="seg" role="tablist"></div>' +
      '<span class="src-note"></span>';
    var seg = el.querySelector('.seg'), note = el.querySelector('.src-note');
    Object.keys(SOURCES).forEach(function (k) {
      var b = document.createElement('button');
      b.type = 'button'; b.dataset.v = k; b.textContent = SOURCES[k];
      b.setAttribute('role', 'tab');
      b.addEventListener('click', function () {
        if (k === cur) return;
        cur = k; setSource(k); paint(); onChange(k);
      });
      seg.appendChild(b);
    });
    function paint() {
      seg.querySelectorAll('button').forEach(function (b) {
        var on = b.dataset.v === cur;
        b.classList.toggle('on', on);
        b.setAttribute('aria-selected', on ? 'true' : 'false');
      });
      note.innerHTML = opts.note === false ? '' :
        'джерело: <a href="' + SITES[cur] + '" target="_blank" rel="noopener">' +
        SITES[cur].replace('https://', '') + '</a>';
    }
    paint();
    return { get: function () { return cur; } };
  }

  function clsKey(c) { return String(c || '').replace(/ /g, '-'); }

  /* items: [{name, cls, spec, value, label, sub}] — уже відсортовані */
  function top5(el, items, emptyText) {
    items = (items || []).slice(0, 5);
    if (!items.length) {
      el.innerHTML = '<div class="t5-empty">' + esc(emptyText || 'Немає даних') + '</div>';
      return;
    }
    el.innerHTML = items.map(function (it, i) {
      var color = CLASS_COLORS[it.cls] || 'var(--accent)';
      return '<div class="t5' + (i === 0 ? ' first' : '') + '" style="--c:' + color + '">' +
        '<div class="t5-place">#' + (i + 1) + '</div>' +
        '<div class="t5-name" title="' + esc(it.name) + '">' + esc(it.name) + '</div>' +
        '<div class="t5-spec">' + esc([it.cls, it.spec].filter(Boolean).join(' · ')) + '</div>' +
        '<div class="t5-val">' + esc(it.value) + '</div>' +
        '<div class="t5-lbl">' + esc(it.label || '') + '</div>' +
        (it.sub ? '<div class="t5-sub">' + esc(it.sub) + '</div>' : '') +
        '</div>';
    }).join('');
  }

  function fmtInt(n) { return n > 0 ? Math.round(n).toLocaleString('uk-UA') : '—'; }
  function fmtShort(n) {
    if (!(n > 0)) return '—';
    if (n >= 1e9) return (n / 1e9).toFixed(2).replace('.', ',') + ' млрд';
    if (n >= 1e6) return (n / 1e6).toFixed(1).replace('.', ',') + ' млн';
    return fmtInt(n);
  }
  function fmtDate(iso) { return iso ? String(iso).slice(0, 10).split('-').reverse().join('.') : '—'; }
  function updatedText(iso) {
    if (!iso) return '';
    var d = new Date(iso);
    if (isNaN(d)) return '';
    return 'Оновлено: ' + d.toLocaleString('uk-UA', { day: '2-digit', month: '2-digit', year: 'numeric',
      hour: '2-digit', minute: '2-digit' });
  }

  // мобільне меню — було скопійоване в кожну сторінку
  function initNav() {
    var t = document.querySelector('.nav-toggle'), l = document.querySelector('.nav-links');
    if (!t || !l || t.dataset.dv) return;
    t.dataset.dv = '1';
    var ov = document.createElement('div'); ov.className = 'nav-overlay'; document.body.appendChild(ov);
    function close() { l.classList.remove('open'); ov.classList.remove('show'); }
    t.addEventListener('click', function () { ov.classList.toggle('show', l.classList.toggle('open')); });
    ov.addEventListener('click', close);
    l.querySelectorAll('a').forEach(function (a) { a.addEventListener('click', close); });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', initNav);
  else initNav();

  window.DV = {
    SOURCES: SOURCES, SITES: SITES, CLASS_COLORS: CLASS_COLORS,
    esc: esc, source: source, setSource: setSource, dataUrl: dataUrl, loadJson: loadJson,
    mountSwitch: mountSwitch, top5: top5, clsKey: clsKey,
    fmtInt: fmtInt, fmtShort: fmtShort, fmtDate: fmtDate, updatedText: updatedText
  };
})();
