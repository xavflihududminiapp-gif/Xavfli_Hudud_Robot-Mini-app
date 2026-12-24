(() => {
'use strict';
const tg = window.Telegram?.WebApp;
tg?.ready(); tg?.expand();
try { tg?.setHeaderColor('#0c0513'); tg?.setBackgroundColor('#0c0513'); tg?.setBottomBarColor?.('#0c0513'); } catch (_) {}
const initData = tg?.initData || '';
const $ = id => document.getElementById(id);
const state = { page: 'home', me: null, stack: [], homeAt: 0, saved: null, ref: null };
const fmt = n => new Intl.NumberFormat('uz-UZ').format(Number(n || 0));
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const initial = name => (String(name || 'X').trim()[0] || 'X').toUpperCase();
const roleName = g => (g === 'female' ? 'Aktrisa' : 'Aktyor');
const authHeaders = () => ({ Authorization: `tma ${initData}` });
const coverPath = id => `/api/videos/${id}/cover`;
const photoPath = id => `/api/models/${id}/photo`;

function toast(text) {
  const e = $('toast'); e.textContent = text; e.classList.add('show');
  clearTimeout(toast.t); toast.t = setTimeout(() => e.classList.remove('show'), 2600);
}
function showError(e) { if (e?.data?.code === 'SUBSCRIPTION_REQUIRED') return; toast(e?.message || 'Xatolik yuz berdi.'); }

async function api(path, opts = {}) {
  const r = await fetch(path, { ...opts, headers: { ...authHeaders(), ...(opts.headers || {}) } });
  const d = await r.json().catch(() => ({ detail: 'Server javobi noto‘g‘ri.' }));
  if (!r.ok) {
    if (d.detail && d.detail.code === 'SUBSCRIPTION_REQUIRED') showGate(d.detail.channels);
    const x = new Error(typeof d.detail === 'string' ? d.detail : d.detail?.message || 'Xatolik yuz berdi.');
    x.data = d.detail; throw x;
  }
  return d;
}
const postJson = (path, body) => api(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });

function openLink(u) {
  try {
    if (/^https:\/\/t\.me\//i.test(u) && tg?.openTelegramLink) tg.openTelegramLink(u);
    else if (tg?.openLink) tg.openLink(u);
    else window.open(u, '_blank');
  } catch (_) { window.open(u, '_blank'); }
}
function openBot(arg = '') {
  const u = state.me?.bot_username;
  if (!u) return toast('Bot manzili topilmadi.');
  openLink(`https://t.me/${u}${arg ? '?start=' + encodeURIComponent(arg) : ''}`);
}
async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch (_) {}
  try {
    const t = document.createElement('textarea'); t.value = text; t.style.position = 'fixed'; t.style.opacity = '0';
    document.body.appendChild(t); t.select(); const ok = document.execCommand('copy'); t.remove(); return ok;
  } catch (_) { return false; }
}

/* ---------------- rasmlar (Authorization sarlavhasi bilan yuklanadi) */
const imageCache = new Map();
function loadImage(path) {
  if (!imageCache.has(path)) {
    imageCache.set(path, fetch(path, { headers: authHeaders() })
      .then(async r => { if (!r.ok) throw new Error('img'); return URL.createObjectURL(await r.blob()); })
      .catch(e => { imageCache.delete(path); throw e; }));
  }
  return imageCache.get(path);
}
function hydrate(root) {
  root.querySelectorAll('img[data-src]').forEach(img => {
    const p = img.dataset.src; img.removeAttribute('data-src');
    loadImage(p).then(u => {
      img.onload = () => {
        img.classList.add('loaded');
        // studio logolari: kvadratga yaqin bo'lsa ramkani to'ldiradi, cho'zinchoq bo'lsa kesilmaydi
        if (img.closest('.studio-card, .studio-logo, .cast-item.studio')) {
          const r = img.naturalWidth / img.naturalHeight;
          if (!(r > 0.8 && r < 1.25)) img.classList.add('fit-contain');
        }
      };
      img.src = u;
    }).catch(() => {});
  });
}

/* ---------------- majburiy a’zolik oynasi */
function showGate(channels) {
  $('sub-channels').innerHTML = (channels || []).map(c => c.url
    ? `<button class="secondary-btn" data-url="${esc(c.url)}">${esc(c.title)}</button>`
    : `<p class="muted">${esc(c.title)}</p>`).join('');
  $('sub-gate').classList.remove('hidden');
}
function hideGate() { $('sub-gate').classList.add('hidden'); }

/* ---------------- kartalar */
function posterVideo(v) {
  return `<article class="poster" data-video="${v.id}"><div class="poster-ph">B</div>`
    + (v.has_cover ? `<img class="poster-img" data-src="${coverPath(v.id)}" alt="">` : '')
    + (v.is_paid ? `<span class="kind-tag paid"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 8l4.6 4.2L12 5l4.4 7.2L21 8l-1.8 11H4.8z"/></svg><b>Premium</b></span>` : '')
    + `<div class="poster-shade"></div><div class="poster-info"><h3>${esc(v.title)}</h3>`
    + `<div class="poster-meta"><span>♥ ${fmt(v.likes)}</span><span>◉ ${fmt(v.views)}</span></div></div></article>`;
}
function posterModel(m) {
  return `<article class="poster" data-model="${m.id}"><div class="poster-ph">${esc(initial(m.name))}</div>`
    + (m.has_photo ? `<img class="poster-img" data-src="${photoPath(m.id)}" alt="">` : '')
    + `<div class="poster-shade"></div><div class="poster-info"><h3>${esc(m.name)}</h3><div class="poster-role">${roleName(m.gender)}</div></div></article>`;
}
const logoPath = id => `/api/studios/${id}/logo`;
function posterStudio(m) {
  return `<article class="poster studio-card" data-studio="${m.id}"><div class="poster-ph">${esc(initial(m.name))}</div>`
    + (m.has_logo ? `<img class="poster-img" data-src="${logoPath(m.id)}" alt="">` : '')
    + `<div class="poster-shade"></div><div class="poster-info"><h3>${esc(m.name)}</h3><div class="poster-role">Studio</div></div></article>`;
}
const moreCard = kind => `<button class="poster more-card" data-more="${kind}"><span class="more-arrow">→</span><b>Barchasi</b></button>`;
const backBtn = () => '<button class="back-btn" data-back><svg viewBox="0 0 24 24"><path d="M15 5l-7 7 7 7"/></svg>Chiqish</button>';

/* ---------------- cheksiz ro‘yxat (pastga surilganda yuklanadi) */
function makeList(host, { load, render, empty = 'Hozircha ma’lumot yo‘q.', cls = 'video-grid', root = null }) {
  host.innerHTML = `<div class="${cls}"></div><div class="sentinel"></div>`;
  const grid = host.firstElementChild, sentinel = host.lastElementChild;
  let offset = 0, total = Infinity, busy = false, gen = 0;
  const obs = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) more(); }, { root, rootMargin: '320px' });
  async function more() {
    if (busy || offset >= total) return;
    busy = true; const g = gen;
    try {
      const d = await load(offset);
      if (g !== gen) return;
      total = d.total;
      if (offset === 0) grid.innerHTML = '';
      if (!d.items.length && offset === 0) grid.innerHTML = `<div class="empty">${empty}</div>`;
      else { grid.insertAdjacentHTML('beforeend', d.items.map(render).join('')); hydrate(grid); }
      offset += d.items.length;
      if (!d.items.length) total = offset;
    } catch (e) { if (g === gen) { total = offset; if (offset === 0) grid.innerHTML = `<div class="empty">Yuklab bo‘lmadi.</div>`; } showError(e); }
    finally { if (g === gen) { busy = false; obs.unobserve(sentinel); obs.observe(sentinel); } }
  }
  function reset() {
    gen++; offset = 0; total = Infinity; busy = false;
    grid.innerHTML = '<div class="loading">Yuklanmoqda...</div>';
    obs.unobserve(sentinel); more();
  }
  return { reset, destroy: () => obs.disconnect() };
}

/* ---------------- ichki oynalar (stack) */
function syncBack() {
  if (state.stack.length || SUB_PAGES.includes(state.page)) tg?.BackButton?.show(); else tg?.BackButton?.hide();
  document.body.classList.toggle('sv-open', state.stack.length > 0);
}
function pushView(build) {
  const sv = $('subview'), prev = state.stack[state.stack.length - 1];
  if (prev) { prev.scroll = sv.scrollTop; prev.el.classList.add('hidden'); }
  const el = document.createElement('div'); el.className = 'sv-page';
  sv.appendChild(el); sv.classList.remove('hidden'); sv.scrollTop = 0;
  const entry = { el, scroll: 0, cleanup: null };
  state.stack.push(entry); syncBack();
  entry.cleanup = build(el, entry) || entry.cleanup;
}
function popView() {
  const entry = state.stack.pop(); if (!entry) return;
  try { entry.cleanup?.(); } catch (_) {}
  entry.el.remove();
  const top = state.stack[state.stack.length - 1], sv = $('subview');
  if (top) { top.el.classList.remove('hidden'); sv.scrollTop = top.scroll || 0; } else sv.classList.add('hidden');
  syncBack();
}
function clearViews() { while (state.stack.length) popView(); }
tg?.BackButton?.onClick(() => { if (state.stack.length) popView(); else if (SUB_PAGES.includes(state.page)) setPage('profile'); });

function openMore(kind) {
  if (kind === 'models') return modelsView();
  if (kind === 'studios') return studiosView();
  if (kind === 'free') return videosView('new', 'Bepul videolar', 'free');
  videosView(kind === 'top' ? 'top' : 'new', kind === 'top' ? 'Eng ko‘p like olganlar' : 'Yangi videolar');
}
function videosView(sort, title, kind = '') {
  pushView(el => {
    el.innerHTML = `<div class="sv-bar">${backBtn()}<h2>${esc(title)}</h2></div><div class="list-host" style="padding-top:16px"></div>`;
    const list = makeList(el.querySelector('.list-host'), {
      root: $('subview'), render: posterVideo, empty: 'Hozircha videolar mavjud emas.',
      load: off => api(`/api/videos?sort=${sort}&kind=${kind}&limit=20&offset=${off}`)
    });
    list.reset(); return list.destroy;
  });
}
function modelsView() {
  pushView(el => {
    el.innerHTML = `<div class="sv-bar">${backBtn()}<h2>Madellar</h2></div>`
      + '<div class="segmented"><div class="segmented-in"><button class="seg active" data-g="male">Aktyorlar</button><button class="seg" data-g="female">Aktrisalar</button></div></div>'
      + '<input class="search" type="search" placeholder="Madel qidirish..." autocomplete="off"><div class="list-host"></div>';
    let gender = 'male', q = '', timer = null;
    const list = makeList(el.querySelector('.list-host'), {
      cls: 'model-grid', root: $('subview'), render: posterModel, empty: 'Madellar topilmadi.',
      load: off => api(`/api/models?gender=${gender}&q=${encodeURIComponent(q)}&limit=30&offset=${off}`)
    });
    el.querySelector('.segmented').addEventListener('click', e => {
      const b = e.target.closest('[data-g]'); if (!b || b.dataset.g === gender) return;
      gender = b.dataset.g;
      el.querySelectorAll('.seg').forEach(s => s.classList.toggle('active', s === b));
      list.reset();
    });
    el.querySelector('.search').addEventListener('input', e => {
      clearTimeout(timer); timer = setTimeout(() => { q = e.target.value.trim(); list.reset(); }, 350);
    });
    list.reset(); return () => { clearTimeout(timer); list.destroy(); };
  });
}

function studiosView() {
  pushView(el => {
    el.innerHTML = `<div class="sv-bar">${backBtn()}<h2>Video studiolar</h2></div>`
      + '<input class="search" type="search" placeholder="Studio qidirish..." autocomplete="off"><div class="list-host"></div>';
    let q = '', timer = null;
    const list = makeList(el.querySelector('.list-host'), {
      cls: 'model-grid', root: $('subview'), render: posterStudio, empty: 'Studiolar topilmadi.',
      load: off => api(`/api/studios?q=${encodeURIComponent(q)}&limit=30&offset=${off}`)
    });
    el.querySelector('.search').addEventListener('input', e => {
      clearTimeout(timer); timer = setTimeout(() => { q = e.target.value.trim(); list.reset(); }, 350);
    });
    list.reset(); return () => { clearTimeout(timer); list.destroy(); };
  });
}
function openStudio(id) { pushView((el, entry) => { renderStudio(el, entry, id); }); }
async function renderStudio(el, entry, id) {
  el.innerHTML = `<div class="sv-bar">${backBtn()}</div><div class="loading">Yuklanmoqda...</div>`;
  let m;
  try { m = await api(`/api/studios/${id}`); }
  catch (e) { if (el.isConnected) el.innerHTML = `<div class="sv-bar">${backBtn()}</div><div class="empty">Studio topilmadi.</div>`; return showError(e); }
  if (!el.isConnected) return;
  el.innerHTML = `<div class="sv-bar">${backBtn()}</div><div class="md-top"><div class="md-photo studio-logo"><div class="poster-ph">${esc(initial(m.name))}</div>`
    + (m.has_logo ? `<img class="poster-img" data-src="${logoPath(m.id)}" alt="">` : '')
    + `</div><h1 class="md-name">${esc(m.name)}</h1><div class="md-role">STUDIO</div>`
    + (m.bio ? `<p class="md-bio">${esc(m.bio)}</p>` : '')
    + '</div><h3 class="sub-title">Videolar</h3><div class="list-host"></div>';
  hydrate(el);
  const list = makeList(el.querySelector('.list-host'), {
    root: $('subview'), render: posterVideo, empty: 'Bu studioning videolari hali yo‘q.',
    load: off => api(`/api/videos?studio_id=${id}&limit=20&offset=${off}`)
  });
  list.reset(); entry.cleanup = list.destroy;
}

function openModel(id) { pushView((el, entry) => { renderModel(el, entry, id); }); }
async function renderModel(el, entry, id) {
  el.innerHTML = `<div class="sv-bar">${backBtn()}</div><div class="loading">Yuklanmoqda...</div>`;
  let m;
  try { m = await api(`/api/models/${id}`); }
  catch (e) { if (el.isConnected) el.innerHTML = `<div class="sv-bar">${backBtn()}</div><div class="empty">Madel topilmadi.</div>`; return showError(e); }
  if (!el.isConnected) return;
  el.innerHTML = `<div class="sv-bar">${backBtn()}</div><div class="md-top"><div class="md-photo"><div class="poster-ph">${esc(initial(m.name))}</div>`
    + (m.has_photo ? `<img class="poster-img" data-src="${photoPath(m.id)}" alt="">` : '')
    + `</div><div class="vote-row"><button class="vote-btn ${m.my_vote === 1 ? 'on' : ''}" data-vote="1">👍🏻 <span>${fmt(m.likes)}</span></button>`
    + `<button class="vote-btn ${m.my_vote === -1 ? 'on' : ''}" data-vote="-1">👎🏻 <span>${fmt(m.dislikes)}</span></button></div>`
    + `<h1 class="md-name">${esc(m.name)}</h1><div class="md-role">${roleName(m.gender)}</div>`
    + (m.bio ? `<p class="md-bio">${esc(m.bio)}</p>` : '')
    + '</div><h3 class="sub-title">Videolar</h3><div class="list-host"></div>';
  hydrate(el);
  el.querySelector('.vote-row').addEventListener('click', async e => {
    const b = e.target.closest('[data-vote]'); if (!b || b.disabled) return;
    b.disabled = true;
    try {
      const r = await postJson(`/api/models/${id}/vote`, { vote: Number(b.dataset.vote) });
      const [up, down] = el.querySelectorAll('.vote-btn');
      up.querySelector('span').textContent = fmt(r.likes); down.querySelector('span').textContent = fmt(r.dislikes);
      up.classList.toggle('on', r.my_vote === 1); down.classList.toggle('on', r.my_vote === -1);
    } catch (err) { showError(err); } finally { b.disabled = false; }
  });
  const list = makeList(el.querySelector('.list-host'), {
    root: $('subview'), render: posterVideo, empty: 'Bu madel ishtirok etgan videolar hali yo‘q.',
    load: off => api(`/api/videos?model_id=${id}&limit=20&offset=${off}`)
  });
  list.reset(); entry.cleanup = list.destroy;
}

function openVideo(id) { pushView(el => { renderVideo(el, id); }); }
const ICON_SAVE = '<svg viewBox="0 0 24 24"><path d="M7 4h10a1 1 0 0 1 1 1v15l-6-4-6 4V5a1 1 0 0 1 1-1z"/></svg>';
const QUALITY_HINT = { '360p': 'Tez yuklanadi', '480p': 'Standart', '720p': 'HD', '1080p': 'Full HD' };
async function renderVideo(el, id) {
  el.innerHTML = `<div class="sv-bar">${backBtn()}</div><div class="loading">Yuklanmoqda...</div>`;
  let v;
  try { v = await api(`/api/videos/${id}`); }
  catch (e) { if (el.isConnected) el.innerHTML = `<div class="sv-bar">${backBtn()}</div><div class="empty">Video topilmadi.</div>`; return showError(e); }
  if (!el.isConnected) return;
  const saveLabel = () => `${ICON_SAVE}<span>${v.saved ? 'Saqlangan' : 'Saqlash'}</span>`;
  const ICON_SHARE = '<svg viewBox="0 0 24 24"><circle cx="18" cy="5" r="2.6"/><circle cx="6" cy="12" r="2.6"/><circle cx="18" cy="19" r="2.6"/><path d="M8.3 10.8l7.4-4.3M8.3 13.2l7.4 4.3"/></svg>';
  el.innerHTML = '<div class="vd-hero"><button class="round-back" data-back aria-label="Chiqish"><svg viewBox="0 0 24 24"><path d="M15 5l-7 7 7 7"/></svg></button>'
    + '<div class="poster-ph">B</div>' + (v.has_cover ? `<img class="poster-img" data-src="${coverPath(v.id)}" alt="">` : '')
    + '<div class="vd-fade"></div></div><div class="vd-body">'
    + `<h1 class="vd-title">${esc(v.title)}</h1><div class="vd-stats"><span>◉ ${fmt(v.views)} ko‘rish</span>${v.is_paid ? `<span class="kind-pill paid"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 8l4.6 4.2L12 5l4.4 7.2L21 8l-1.8 11H4.8z"/></svg><b>Premium</b></span>` : ''}</div>`
    + '<div class="watch-row"><button class="btn-watch" data-watch>▶ Ko‘rish</button>'
    + (v.qualities.length ? `<div class="q-wrap"><button class="q-btn" data-qtoggle aria-haspopup="listbox" aria-expanded="false"><span data-qlabel>${esc(v.qualities[0])}</span>`
      + (v.qualities.length > 1 ? '<svg viewBox="0 0 24 24"><path d="M6 9l6 6 6-6"/></svg>' : '') + '</button>'
      + (v.qualities.length > 1 ? '<div class="q-menu hidden" role="listbox">' + v.qualities.map((q, i) => `<button class="q-opt ${i === 0 ? 'on' : ''}" role="option" data-q="${esc(q)}"><b>${esc(q)}</b><small>${esc(QUALITY_HINT[q] || '')}</small>`
        + '<svg viewBox="0 0 24 24"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg></button>').join('') + '</div>' : '') + '</div>' : '')
    + '</div><div class="action-row">'
    + '<div class="vote-pill">'
    + `<button class="vp-btn ${v.my_vote === 1 ? 'on' : ''}" data-vote="1" aria-label="Yoqdi"><i>👍🏻</i><span>${fmt(v.likes)}</span></button>`
    + `<button class="vp-btn ${v.my_vote === -1 ? 'on' : ''}" data-vote="-1" aria-label="Yoqmadi"><i>👎🏻</i><span>${fmt(v.dislikes)}</span></button></div>`
    + `<button class="ghost-btn ${v.saved ? 'on' : ''}" data-save>${saveLabel()}</button>`
    + `<button class="ghost-btn" data-share>${ICON_SHARE}<span>Ulashish</span></button></div>`
    + (v.description ? `<p class="vd-desc">${esc(v.description)}</p>` : '')
    + (v.models.length || v.studio ? '<h3 class="sub-title">Ishtirok etganlar</h3><div class="cast">'
      + (v.studio ? `<button class="cast-item studio" data-studio="${v.studio.id}"><div class="cast-photo"><div class="poster-ph">${esc(initial(v.studio.name))}</div>`
        + (v.studio.has_logo ? `<img class="poster-img" data-src="${logoPath(v.studio.id)}" alt="">` : '')
        + `</div><div class="cast-name">${esc(v.studio.name)}</div><div class="cast-tag">Studio</div></button>` : '')
      + v.models.map(m => `<button class="cast-item" data-model="${m.id}"><div class="cast-photo"><div class="poster-ph">${esc(initial(m.name))}</div>`
        + (m.has_photo ? `<img class="poster-img" data-src="${photoPath(m.id)}" alt="">` : '')
        + `</div><div class="cast-name">${esc(m.name)}</div></button>`).join('') + '</div>' : '')
    + '</div>';
  hydrate(el);
  const qMenu = el.querySelector('.q-menu'), qBtn = el.querySelector('[data-qtoggle]');
  if (qMenu) {
    const setOpen = open => { qMenu.classList.toggle('hidden', !open); qBtn.setAttribute('aria-expanded', String(open)); qBtn.classList.toggle('open', open); };
    qBtn.addEventListener('click', e => { e.stopPropagation(); setOpen(qMenu.classList.contains('hidden')); });
    qMenu.addEventListener('click', e => {
      const o = e.target.closest('.q-opt'); if (!o) return; e.stopPropagation();
      qMenu.querySelectorAll('.q-opt').forEach(x => x.classList.toggle('on', x === o));
      el.querySelector('[data-qlabel]').textContent = o.dataset.q; setOpen(false);
    });
    el.addEventListener('click', e => { if (!e.target.closest('.q-wrap')) setOpen(false); });
  }
  el.querySelector('[data-watch]').addEventListener('click', () => {
    const q = el.querySelector('.q-opt.on')?.dataset.q || v.qualities[0];
    openBot(q ? `video_${v.id}_${q}` : `video_${v.id}`);
  });
  const saveBtn = el.querySelector('[data-save]');
  el.querySelector('[data-share]').addEventListener('click', () => {
    const u = state.me?.bot_username; if (!u) return toast('Bot manzili topilmadi.');
    const link = `https://t.me/${u}?start=video_${v.id}`;
    openLink(`https://t.me/share/url?url=${encodeURIComponent(link)}&text=${encodeURIComponent(v.title || '')}`);
  });
  el.querySelector('.vote-pill').addEventListener('click', async e => {
    const b = e.target.closest('[data-vote]'); if (!b || b.disabled) return;
    b.disabled = true;
    try {
      const r = await postJson(`/api/videos/${id}/vote`, { vote: Number(b.dataset.vote) });
      const [up, down] = el.querySelectorAll('.vp-btn');
      up.querySelector('span').textContent = fmt(r.likes); down.querySelector('span').textContent = fmt(r.dislikes);
      up.classList.toggle('on', r.my_vote === 1); down.classList.toggle('on', r.my_vote === -1);
    } catch (err) { showError(err); } finally { b.disabled = false; }
  });
  saveBtn.addEventListener('click', async () => {
    saveBtn.disabled = true;
    try {
      const r = await api(`/api/videos/${id}/save`, { method: 'POST' }); v.saved = r.saved;
      saveBtn.classList.toggle('on', v.saved); saveBtn.innerHTML = saveLabel();
      toast(v.saved ? 'Video saqlandi.' : 'Saqlanganlardan olib tashlandi.');
      if (state.saved) state.savedDirty = true;
    } catch (e) { showError(e); } finally { saveBtn.disabled = false; }
  });
}

function onNavClick(e) {
  if (e.target.closest('[data-back]')) return popView();
  const v = e.target.closest('[data-video]'); if (v) return openVideo(Number(v.dataset.video));
  const m = e.target.closest('[data-model]'); if (m) return openModel(Number(m.dataset.model));
  const st = e.target.closest('[data-studio]'); if (st) return openStudio(Number(st.dataset.studio));
  const more = e.target.closest('[data-more]'); if (more) openMore(more.dataset.more);
}
['home-body', 'saved-host', 'subview'].forEach(id => $(id).addEventListener('click', onNavClick));

/* ---------------- bosh sahifa */
const SECTIONS = [
  { key: 'new', eyebrow: 'YANGI', title: 'Yangi qo‘shilgan videolar', card: posterVideo },
  { key: 'top', eyebrow: 'TOP', title: 'Eng ko‘p like olgan videolar', card: posterVideo },
  { key: 'free', eyebrow: 'BEPUL', title: 'Bepul videolar', card: posterVideo },
  { key: 'models', eyebrow: 'MADELLAR', title: 'Aktyor va aktrisalar', card: posterModel },
  { key: 'studios', eyebrow: 'STUDIYALAR', title: 'Video studiolar', card: posterStudio }
];
async function loadHome() {
  try {
    const d = await api('/api/home');
    const html = SECTIONS.map(s => (d[s.key] || []).length
      ? `<section class="block"><div class="block-head"><div><span class="eyebrow">${s.eyebrow}</span><h2>${s.title}</h2></div></div>`
        + `<div class="carousel">${d[s.key].map(s.card).join('')}${moreCard(s.key)}</div></section>` : '').join('');
    $('home-body').innerHTML = html || '<div class="empty">Hozircha videolar mavjud emas.</div>';
    hydrate($('home-body')); state.homeAt = Date.now();
  } catch (e) { if (!state.homeAt) $('home-body').innerHTML = '<div class="empty">Yuklab bo‘lmadi. Mini App’ni qayta oching.</div>'; showError(e); }
}
async function loadBanner() {
  try {
    const r = await fetch('/api/banner', { headers: authHeaders() });
    const old = $('banner-btn'); if (old) old.remove();
    if (!r.ok) return;
    const blob = await r.blob(), isVideo = (blob.type || '').startsWith('video/');
    const img = $('banner-image'), vid = $('banner-video'), url = URL.createObjectURL(blob);
    img.classList.toggle('hidden', isVideo); vid.classList.toggle('hidden', !isVideo);
    if (isVideo) { img.removeAttribute('src'); vid.src = url; vid.play().catch(() => {}); }
    else { vid.removeAttribute('src'); img.src = url; }
    $('banner-wrap').classList.remove('hidden');
    const bt = await api('/api/banner/button').catch(() => null);
    if (bt && bt.text && bt.url) {
      const b = document.createElement('button');
      b.id = 'banner-btn'; b.className = 'banner-btn'; b.textContent = bt.text;
      Object.assign(b.style, { left: 'auto', right: '12px', bottom: '12px', top: 'auto', transform: 'none' });
      b.addEventListener('click', () => openLink(bt.url));
      $('banner-wrap').appendChild(b);
    }
  } catch (_) {}
}

/* ---------------- profil, referral */
async function loadMe() {
  const m = await api('/api/me'); state.me = m;
  $('profile-name').textContent = m.name || 'Foydalanuvchi';
  $('profile-username').textContent = m.username ? '@' + m.username : 'Telegram foydalanuvchisi';
  $('avatar').textContent = initial(m.name);
  $('profile-balance').textContent = fmt(m.balance + m.referral_balance);
  $('profile-ref-balance').textContent = fmt(m.referral_balance);
  $('profile-vip').textContent = m.vip_active ? 'Faol' : 'Faol emas';
  $('profile-expiry').textContent = m.vip_active ? `Tugash vaqti: ${m.vip_until}` : 'VIP obuna mavjud emas';
  $('profile-referrals').textContent = fmt(m.referrals);
  return m;
}
function renderReferral(r) {
  state.ref = r;
  const parts = String(r.rules || '').split('Barcha qoidalarga');
  const rules = r.accepted ? parts[0].trim() : String(r.rules || '').trim();
  let html = `<p class="pre">${esc(r.intro)}</p><div class="rules-box"><p class="pre" style="margin:0">${esc(rules)}</p></div>`;
  if (!r.accepted) return html + '<button class="primary-btn" data-ref="accept">Ha, roziman</button>';
  return html + `<div class="ref-link">${esc(r.link)}</div>`
    + '<button class="primary-btn" data-ref="copy">Havolani nusxalash</button><button class="secondary-btn" data-ref="share">Do‘stlarga yuborish</button>'
    + `<div class="ref-stats"><div><b>${fmt(r.friends)}</b><span>Do‘stlar</span></div><div><b>${fmt(r.referral_balance)}</b><span>Referral balans</span></div><div><b>${fmt(r.bonus)}</b><span>Har bir do‘st uchun, so‘m</span></div></div>`;
}
async function loadReferral() {
  try { $('referral-body').innerHTML = renderReferral(await api('/api/referral')); }
  catch (e) { $('referral-body').innerHTML = '<div class="empty">Yuklab bo‘lmadi.</div>'; showError(e); }
}
$('referral-body').addEventListener('click', async e => {
  const b = e.target.closest('[data-ref]'); if (!b) return;
  const act = b.dataset.ref, r = state.ref;
  if (act === 'accept') {
    b.disabled = true;
    try { $('referral-body').innerHTML = renderReferral(await postJson('/api/referral/accept')); } catch (err) { showError(err); b.disabled = false; }
  } else if (act === 'copy' && r?.link) {
    toast((await copyText(r.link)) ? 'Havola nusxalandi.' : 'Havolani belgilab nusxalang.');
  } else if (act === 'share' && r?.link) {
    const text = 'Xavfli Hudud botiga qo‘shiling!';
    openLink(`https://t.me/share/url?url=${encodeURIComponent(r.link)}&text=${encodeURIComponent(text)}`);
  }
});
$('contact-admin').addEventListener('click', async () => {
  try { const d = await api('/api/help'); if (d.url) openLink(d.url); else toast('Admin bilan bog‘lanish havolasi hali sozlanmagan.'); }
  catch (e) { showError(e); }
});

/* ---------------- to‘ldirish, VIP */
async function loadTopup() {
  const d = await api('/api/payment-info');
  $('payment-card').textContent = d.card || 'Karta ma’lumoti hali kiritilmagan';
  $('topup-hint').textContent = `Eng kam: ${fmt(d.min_topup)} so‘m · Eng ko‘p: ${fmt(d.max_topup)} so‘m`;
}
async function loadVip() {
  const d = await api('/api/vip');
  $('vip-balance').textContent = fmt(d.balance);
  $('vip-plans').innerHTML = d.active ? '<div class="panel">Sizda VIP obuna faol.</div>'
    : d.plans.map(p => `<div class="plan"><div><strong>${esc(p.title)}</strong><small>${fmt(p.price)} so‘m</small></div><button data-buy="${p.days}">Sotib olish</button></div>`).join('');
}
$('copy-card').addEventListener('click', async () => toast((await copyText($('payment-card').textContent)) ? 'Karta raqami nusxalandi.' : 'Karta raqamini belgilab nusxalang.'));
$('send-receipt').addEventListener('click', async () => {
  const amount = Number($('topup-amount').value), file = $('receipt-file').files[0];
  if (!Number.isInteger(amount) || amount <= 0) return toast('Summani to‘g‘ri kiriting.');
  if (!file) return toast('To‘lov chekini tanlang.');
  const fd = new FormData(); fd.append('amount', String(amount)); fd.append('receipt', file);
  const b = $('send-receipt'); b.disabled = true; b.textContent = 'Yuborilmoqda...';
  try {
    const d = await api('/api/topups', { method: 'POST', body: fd });
    toast(d.message); $('topup-amount').value = ''; $('receipt-file').value = ''; await loadMe();
  } catch (e) { showError(e); } finally { b.disabled = false; b.textContent = 'Chekni yuborish'; }
});
$('vip-plans').addEventListener('click', async e => {
  const b = e.target.closest('[data-buy]'); if (!b) return;
  b.disabled = true;
  try { const d = await postJson('/api/vip/purchase', { days: Number(b.dataset.buy) }); toast(`${d.message} ${d.vip_until}`); await loadVip(); await loadMe(); }
  catch (err) { showError(err); } finally { b.disabled = false; }
});

/* ---------------- saqlanganlar */
function loadSaved() {
  if (!state.saved) {
    state.saved = makeList($('saved-host'), {
      render: posterVideo, empty: 'Hali hech narsa saqlanmagan. Videoni ochib, «Saqlash» tugmasini bosing.',
      load: off => api(`/api/saved?limit=20&offset=${off}`)
    });
  }
  state.savedDirty = false; state.saved.reset();
}

/* ---------------- sahifalar va pastki panel */
const PAGES = ['home', 'videos', 'saved', 'help', 'profile', 'topup', 'vip', 'referral', 'about'];
const SUB_PAGES = ['topup', 'vip', 'referral', 'about'];  // Profil ichidagi oynalar
function setPage(page) {
  clearViews(); state.page = page;
  const navKey = SUB_PAGES.includes(page) ? 'profile' : page;
  document.querySelectorAll('.nav-item').forEach(b => b.classList.toggle('active', b.dataset.page === navKey));
  PAGES.forEach(p => $(p + '-page').classList.toggle('hidden', p !== page));
  window.scrollTo(0, 0);
  if (page === 'home' && Date.now() - state.homeAt > 30000) loadHome();
  if (page === 'videos') loadVideosPage();
  if (page === 'topup') loadTopup().catch(showError);
  if (page === 'vip') loadVip().catch(showError);
  if (page === 'saved') loadSaved();
  if (page === 'profile') loadMe().catch(showError);
  if (page === 'referral') loadReferral();
  if (page === 'about') loadAbout();
  syncBack();
}
document.addEventListener('click', e => { const g = e.target.closest('[data-goto]'); if (g) setPage(g.dataset.goto); });

/* ---------------- Videolar bo‘limi: Pullik / Bepul (3 ustunli ro‘yxat) */
const vp = { kind: 'paid', list: null };
function loadVideosPage() {
  if (!vp.list) {
    vp.list = makeList($('videos-host'), {
      cls: 'model-grid', render: posterVideo, empty: 'Bu bo‘limda hozircha videolar yo‘q.',
      load: off => api(`/api/videos?kind=${vp.kind}&sort=new&limit=30&offset=${off}`)
    });
  }
  vp.list.reset();
}
$('videos-page').querySelector('.segmented').addEventListener('click', e => {
  const b = e.target.closest('[data-k]'); if (!b || b.dataset.k === vp.kind) return;
  vp.kind = b.dataset.k;
  $('videos-page').querySelectorAll('.seg').forEach(s => s.classList.toggle('active', s === b));
  loadVideosPage();
});
$('videos-host').addEventListener('click', e => { const v = e.target.closest('[data-video]'); if (v) openVideo(Number(v.dataset.video)); });

/* ---------------- Bot haqida */
async function blobUrl(path) {
  const r = await fetch(path, { headers: authHeaders() });
  if (!r.ok) throw new Error('media');
  return URL.createObjectURL(await r.blob());
}
async function loadAbout() {
  const host = $('about-body');
  host.innerHTML = '<div class="loading">Yuklanmoqda...</div>';
  try {
    const d = await api('/api/about');
    let media = '';
    if (d.kind === 'photo' || d.kind === 'video') {
      try {
        const u = await blobUrl('/api/about/media');
        media = d.kind === 'photo' ? `<img class="about-media" src="${u}" alt="">`
          : `<video class="about-media" src="${u}" controls playsinline preload="metadata"></video>`;
      } catch (_) {}
    }
    host.innerHTML = `<div class="panel about-card">${media}<p class="pre about-text">${esc(d.text)}</p>`
      + (d.channel_url ? '<button class="primary-btn" data-channel>Kanalimiz</button>' : '') + '</div>';
    const cb = host.querySelector('[data-channel]'); if (cb) cb.addEventListener('click', () => openLink(d.channel_url));
  } catch (e) { host.innerHTML = '<div class="empty">Yuklab bo‘lmadi.</div>'; showError(e); }
}

document.querySelectorAll('.nav-item').forEach(b => b.addEventListener('click', () => setPage(b.dataset.page)));

$('sub-channels').addEventListener('click', e => { const b = e.target.closest('[data-url]'); if (b) openLink(b.dataset.url); });
$('sub-check').addEventListener('click', async () => {
  const b = $('sub-check'); b.disabled = true;
  try {
    const m = await loadMe();
    if (m.is_subscribed) { hideGate(); await Promise.all([loadHome(), loadBanner()]); }
    else { showGate(m.channels); toast('Hali barcha kanallarga obuna bo‘lmadingiz.'); }
  } catch (e) { showError(e); } finally { b.disabled = false; }
});

const AGE_KEY = 'xh_age18_v1';
const ageOk = () => { try { return localStorage.getItem(AGE_KEY) === '1'; } catch (_) { return false; } };
function askAge() {
  return new Promise(res => {
    const g = $('age-gate'); g.classList.remove('hidden'); document.body.classList.add('locked');
    $('age-yes').onclick = () => { try { localStorage.setItem(AGE_KEY, '1'); } catch (_) {} g.classList.add('hidden'); document.body.classList.remove('locked'); res(); };
    $('age-no').onclick = () => { $('age-warn').classList.add('show'); try { tg?.HapticFeedback?.notificationOccurred('error'); } catch (_) {} };
  });
}
document.addEventListener('click', e => {
  const d = e.target.closest('[data-doc]');
  if (d && window.XH_DOCS?.[d.dataset.doc]) {
    const x = window.XH_DOCS[d.dataset.doc]; $('doc-title').textContent = x.title; $('doc-body').innerHTML = x.html;
    $('doc-sheet').classList.remove('hidden'); $('doc-scroll').scrollTop = 0;
  } else if (e.target.closest('[data-doc-close]')) $('doc-sheet').classList.add('hidden');
});

async function boot() {
  if (!initData) { $('home-body').innerHTML = '<div class="empty">Mini App Telegram ichidan ochilishi kerak.</div>'; return; }
  if (!ageOk()) await askAge();
  try {
    const m = await loadMe();
    if (!m.is_subscribed) { showGate(m.channels); return; }
    await Promise.all([loadHome(), loadBanner()]);
  } catch (e) { showError(e); }
}
boot();
})();
