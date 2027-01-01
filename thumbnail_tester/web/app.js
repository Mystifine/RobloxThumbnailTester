const $ = id => document.getElementById(id), token = document.querySelector('meta[name=token]').content;
let S = {}, thumbs = [], busy = false, seq = 0;

async function api(name, data = {}, raw) {
  let r;
  try { r = await fetch('/api/' + name, {method: 'POST', headers: {'X-Token': token}, body: raw || JSON.stringify(data)}); }
  catch { throw Error('The app has closed. Start it again, then reload this page.'); }
  const d = await r.json();
  if (!r.ok) throw Error(d.error);
  return d;
}
function el(tag, props = {}, ...kids) { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; }
function say(text, bad) { $('msg').textContent = text || ''; $('msg').hidden = !text; $('msg').className = bad ? 'bad' : ''; if (text) $('msg').scrollIntoView({block: 'nearest'}); }
// Runs an action with its button disabled and shows any error.
async function run(btn, fn) { say(); btn.disabled = true; try { await fn(); } catch (e) { say(e.message, true); } finally { btn.disabled = false; } }
const fmt = n => Number(n.toFixed(2)).toLocaleString(), pct = n => (n * 100).toFixed(2) + '%', plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
const universe = () => $('game').value;

function tab(name) {
  for (const s of ['launch', 'results', 'setup']) $(s).hidden = s !== name;
  document.querySelectorAll('nav button').forEach(b => b.dataset.tab === name ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current'));
  say(); if (name === 'results') loadResults();
}
document.querySelectorAll('nav button').forEach(b => b.onclick = () => tab(b.dataset.tab));

function confirmBox(title, body, yes) {
  $('ctitle').textContent = title; $('cbody').replaceChildren(...body); $('cyes').textContent = yes; $('cyes').hidden = !yes; $('cno').textContent = yes ? 'Cancel' : 'Close';
  $('confirm').returnValue = ''; $('confirm').showModal();
  return new Promise(ok => $('confirm').onclose = () => ok($('confirm').returnValue === 'yes'));
}
$('cyes').onclick = () => $('confirm').close('yes'); $('cno').onclick = () => $('confirm').close();

// Setup
function showSettings(d) {
  S = d; const was = universe();
  $('game').replaceChildren(...d.games.map(g => new Option(g.name, g.universe_id))); if (!d.games.length) $('game').append(new Option('None yet', ''));
  if (d.games.some(g => g.universe_id === was)) $('game').value = was;
  $('key').value = ''; $('key').placeholder = d.has_key ? 'Saved. Paste a new key to replace it.' : ''; $('forget').hidden = !d.has_key;
  $('username').value = d.username; $('dataDir').textContent = d.data_dir; $('minimp').value = d.min_impressions; $('fmt').value = d.name_format;
  $('games').replaceChildren(...d.games.map(g => el('li', {}, el('span', {textContent: g.name}), el('button', {textContent: 'Remove', onclick: e => run(e.target, async () => showSettings(await api('remove-game', g)))}))));
}
$('account').onsubmit = e => { e.preventDefault(); run(e.submitter, async () => { showSettings(await api('save', {key: $('key').value, username: $('username').value})); say('Account saved.'); }); };
$('addGame').onsubmit = e => { e.preventDefault(); run(e.submitter, async () => { showSettings(await api('add-game', {name: $('gname').value, link: $('glink').value})); e.target.reset(); say('Game added.'); }); };
$('options').onsubmit = e => { e.preventDefault(); run(e.submitter, async () => { showSettings(await api('save', {min_impressions: +$('minimp').value, name_format: $('fmt').value})); say('Options saved.'); }); };
$('forget').onclick = e => run(e.target, async () => { showSettings(await api('forget-key')); say('Key deleted from this computer. To disable it fully, delete it in Creator Hub too.'); });
$('check').onclick = e => run(e.target, async () => { await api('check'); say('Connected. Roblox accepted the key and your games can be advertised.'); });

// Launch
async function addFiles(files) {
  say(); const errors = [];
  for (const f of files) {
    try {
      const {sha} = await api('image', {}, f);
      if (!thumbs.some(t => t.sha === sha)) thumbs.push({id: ++seq, sha, name: f.name.replace(/\.[^.]+$/, ''), src: `/image/${sha}?t=${token}`});
    } catch (e) { errors.push(`${f.name}: ${e.message}`); }
  }
  drawThumbs(); if (errors.length) say(errors.join(' '), true);
}
$('file').onchange = e => { addFiles([...e.target.files]); e.target.value = ''; };
$('drop').ondragover = e => { e.preventDefault(); $('drop').classList.add('over'); };
$('drop').ondragleave = () => $('drop').classList.remove('over');
$('drop').ondrop = e => { e.preventDefault(); $('drop').classList.remove('over'); if (!busy) addFiles([...e.dataTransfer.files]); };
function picture(src, alt = '') { return src ? el('img', {className: 'pic', src, alt}) : el('div', {className: 'pic', textContent: 'No preview'}); }
function drawThumbs() {
  $('thumbs').replaceChildren(...thumbs.map(t => el('li', {}, picture(t.src),
    el('div', {className: 'row'}, el('input', {value: t.name, ariaLabel: 'Thumbnail name', maxLength: 80, disabled: busy, oninput: e => t.name = e.target.value}),
      el('button', {textContent: 'Remove', ariaLabel: `Remove ${t.name}`, disabled: busy, onclick: () => { thumbs = thumbs.filter(x => x !== t); drawThumbs(); }})),
    t.note ? el('p', {className: 'note ' + t.status, textContent: t.note}) : '')));
  $('bar').hidden = !thumbs.length; $('review').disabled = $('file').disabled = $('fromLib').disabled = $('budget').disabled = busy; total();
}
function total() { const b = +$('budget').value || 0; $('sum').textContent = `${plural(thumbs.length, 'thumbnail')} = ${plural(thumbs.length, 'campaign')}. Total: ${plural(+fmt(b * thumbs.length).replaceAll(',', ''), 'ad credit')} a day`; }
$('budget').oninput = total;
$('review').onclick = async e => {
  let go; const order = () => ({universe: universe(), budget: +$('budget').value, items: thumbs.map(({name, sha, asset}) => ({name, sha, asset}))});
  await run(e.target, async () => {
    const d = order(), p = await api('plan', d), lines = [];
    if (p.problem) lines.push(el('p', {textContent: p.problem}));
    else lines.push(el('p', {textContent: `${plural(d.budget, 'ad credit')} a day each, ${fmt(p.total)} a day in total. They start around ${new Date(p.start).toLocaleTimeString([], {hour: 'numeric', minute: '2-digit'})} and keep spending until you turn them off or your credit runs out.`}));
    if (!p.problem && p.active_count) lines.push(el('p', {className: 'sub', textContent: `You also have ${plural(p.active_count, 'other campaign')} active, with budgets adding up to ${fmt(p.active_total)} a day.`}));
    go = await confirmBox(p.problem ? "Can't launch yet" : `Launch ${plural(thumbs.length, 'campaign')}?`, lines, p.problem ? '' : `Launch ${plural(thumbs.length, 'campaign')}`) && d;
  });
  if (!go) return;
  try { await api('launch', go); } catch (err) { return say(err.message, true); }
  follow();
};
async function follow() {
  busy = true; let job;
  do {
    try { job = await api('job'); } catch (e) { busy = false; drawThumbs(); return say(e.message, true); }
    job.items.forEach((j, i) => { if (thumbs[i]) Object.assign(thumbs[i], {status: j.status, note: j.note || {waiting: 'Waiting', done: 'Launched'}[j.status] || ''}); });
    drawThumbs(); if (job.running) await new Promise(r => setTimeout(r, 800));
  } while (job.running);
  busy = false; const done = job.items.filter(j => j.status === 'done'), failed = job.items.length - done.length, notes = done.map(j => j.note).filter(Boolean);
  thumbs = thumbs.filter(t => t.status !== 'done'); if (job.error) thumbs.forEach(t => t.note = ''); drawThumbs();
  if (job.error) say(job.error, true);
  else if (failed) say(`${plural(done.length, 'campaign')} launched, ${failed} failed. The failed ones are still listed below, so you can try again. ${notes.join(' ')}`, true);
  else say(notes.length ? notes.join(' ') : `${plural(done.length, 'campaign')} launched. Check Results after they have run for a day.`, notes.length);
}

// Previews come from Roblox once, then from this computer.
const previews = new Set();
async function fetchPreviews(ids, redraw) {
  ids = [...new Set(ids)].filter(i => i && !previews.has(i));
  for (let i = 0; i < ids.length; i += 30) {
    try { const {ready} = await api('previews', {ids: ids.slice(i, i + 30)}); ready.forEach(x => previews.add(x)); if (ready.length) redraw(); } catch { return; }
  }
}
const previewOf = id => previews.has(id) ? `/preview/${id}?t=${token}` : '';

// Asset library
let lib = [];
const libHits = () => { const q = $('lfind').value.toLowerCase(); return lib.filter(x => x.name.toLowerCase().includes(q)); };
$('fromLib').onclick = e => run(e.target, async () => { lib = (await api('library')).items.map(x => ({...x, on: false})); $('lfind').value = ''; drawLib(); $('lib').showModal(); fetchPreviews(lib.slice(0, 120).map(x => x.asset), drawLib); });
function drawLib() {
  const hits = libHits(), at = $('llist').scrollTop;
  $('llist').replaceChildren(...hits.map(x => el('li', {}, el('label', {}, picture(previewOf(x.asset)), el('input', {type: 'checkbox', checked: x.on, onchange: e => x.on = e.target.checked}), x.name))));
  if (!hits.length) $('llist').append(el('li', {className: 'sub', textContent: lib.length ? 'No names match.' : 'Your asset library is empty.'}));
  $('llist').scrollTop = at;
}
let typing; $('lfind').oninput = () => { drawLib(); clearTimeout(typing); typing = setTimeout(() => fetchPreviews(libHits().slice(0, 60).map(x => x.asset), drawLib), 400); };
$('lno').onclick = () => $('lib').close();
$('lyes').onclick = () => { for (const x of lib) if (x.on && !thumbs.some(t => t.asset === x.asset)) thumbs.push({id: ++seq, asset: x.asset, name: x.name, src: previewOf(x.asset)}); $('lib').close(); drawThumbs(); };

// Export: one zip with every thumbnail and its numbers
$('export').onclick = e => run(e.target, async () => {
  if (!universe()) throw Error('Add a game in Setup first.');
  say('Building the export. This can take a minute.');
  let r; try { r = await fetch('/api/export', {method: 'POST', headers: {'X-Token': token}, body: JSON.stringify({universe: universe()})}); } catch { throw Error('The app has closed. Start it again, then reload this page.'); }
  if (!r.ok) throw Error((await r.json()).error);
  const info = JSON.parse(r.headers.get('X-Export')), url = URL.createObjectURL(await r.blob());
  el('a', {href: url, download: info.file}).click(); setTimeout(() => URL.revokeObjectURL(url), 60000);
  say(`${info.file} is in your Downloads folder, with ${plural(info.thumbnails, 'thumbnail')} from ${plural(info.campaigns, 'campaign')}.${info.missing ? ` ${plural(info.missing, 'picture')} could not be downloaded from Roblox, but the numbers are there.` : ''}`);
});

// Results
let shown = [];
const svg = (tag, a) => { const e = document.createElementNS('http://www.w3.org/2000/svg', tag); for (const k in a) e.setAttribute(k, a[k]); return e; };
// Every row uses the same scale, so the bars can be compared straight down the page.
// The percents sit outside the ends, in side margins kept free for them, so they can't overlap however narrow or wide the bar is.
function range(r, [from, to]) {
  const x = v => (v - from) / (to - from) * 100 + '%', [low, high] = r.range;
  const s = svg('svg', {class: 'track', role: 'img', 'aria-label': `Likely between ${pct(low)} and ${pct(high)}${r.enough ? '' : '. Too early'}`});
  const text = (words, a) => { const t = svg('text', a); t.textContent = words; return t; };
  s.append(svg('rect', {x: x(low), width: (high - low) / (to - from) * 100 + '%', y: 3, height: 10}));
  for (const [v, side, anchor] of [[low, -10, 'end'], [high, 10, 'start']]) {
    s.append(svg('line', {x1: x(v), x2: x(v), y1: 0, y2: 16}), text(pct(v), {x: x(v), dx: side, y: 12.5, 'text-anchor': anchor}));
  }
  if (!r.enough) s.append(text('Too early', {x: x((low + high) / 2), y: 33, 'text-anchor': 'middle'}));
  s.append(svg('circle', {cx: x(r.ctr), cy: 8, r: 5}));
  return s;
}
function scale(rows) {
  const ranges = rows.filter(r => r.range).map(r => r.range);
  return [Math.min(...ranges.map(r => r[0])), Math.max(...ranges.map(r => r[1]))];
}
// Pressing a header sorts highest first, then lowest first, then goes back to the normal order. Names start at A instead.
// Rows without a number always go last.
let sortBy = null, sortDir = null;
const headers = [...document.querySelectorAll('th[data-sort]')];
function sorted(rows) {
  if (!sortBy) return rows;
  const way = sortDir === 'ascending' ? 1 : -1;
  return [...rows].sort((a, b) => {
    const x = a[sortBy], y = b[sortBy];
    if (x == null || y == null) return (x == null) - (y == null);
    return way * (sortBy === 'thumb' ? x.localeCompare(y, undefined, {numeric: true}) : x - y);
  });
}
for (const h of headers) h.firstChild.onclick = () => {
  const key = h.dataset.sort, order = key === 'thumb' ? ['ascending', 'descending'] : ['descending', 'ascending'];
  sortDir = sortBy === key ? order[order.indexOf(sortDir) + 1] : order[0]; sortBy = sortDir ? key : null;
  for (const x of headers) x === h && sortDir ? x.setAttribute('aria-sort', sortDir) : x.removeAttribute('aria-sort');
  drawResults();
};
let latest = null, load = 0, tops = {};
const period = () => document.querySelector('[name=period]:checked').value, PERIOD = {all: 'so far', '7d': 'in the last 7 days', '24h': 'in the last 24 hours'};
// The campaign list is quick, so it shows first and the stats fill in after. Only the newest load may draw.
async function loadResults(force) {
  const mine = ++load, asked = universe();
  latest = null; $('more').hidden = true;
  if (!asked) { $('rows').replaceChildren(); $('empty').textContent = 'Add a game in Setup first.'; $('empty').hidden = false; return; }
  say(); $('refresh').disabled = true; $('refresh').textContent = 'Loading';
  if (!shown.length || shown.game !== asked) { shown = []; $('rows').replaceChildren(); $('summary').textContent = ''; tops = {}; $('empty').textContent = 'Loading campaigns from Roblox.'; $('empty').hidden = false; }
  try {
    for (const stats of [false, true]) {
      const d = await api('results', {universe: asked, stats, force: force === true, period: period()});
      if (mine !== load) return;
      latest = {...d, waiting: !stats}; shown = d.rows; shown.game = asked; drawResults();
      if (d.problem) say(`The list is up to date, but new stats couldn't be loaded. ${d.problem}`, true);
      if (!stats) fetchPreviews(d.rows.filter(r => !r.sha && r.thumb_count === 1).map(r => r.asset), drawResults);
    }
    // A picture of the strongest thumbnail is a nice extra, so a failure here stays quiet.
    api('best', {universe: asked}).then(x => { if (mine !== load) return; tops = x.best; drawResults(); }).catch(() => {}).finally(() => {
      if (mine === load) fetchPreviews(shown.filter(r => r.thumb_count > 1).map(r => tops[r.id]?.asset || r.asset), drawResults); });
  } catch (e) { if (mine === load) { $('empty').hidden = true; say(e.message, true); } }
  finally { if (mine === load) { $('refresh').disabled = false; $('refresh').textContent = 'Refresh'; } }
}
function drawResults() {
  if (!latest) return;
  const d = latest, all = $('showAll').checked, rows = sorted(d.rows.filter(r => all || r.live)), on = new Set(boxes().filter(b => b.checked).map(b => b.value));
  const top = scale(rows), live = d.rows.filter(r => r.live), daily = live.reduce((a, r) => a + (r.budget_type === 'DAILY' ? r.budget : 0), 0), spent = d.rows.reduce((a, r) => a + (r.spend || 0), 0);
  const number = (label, text) => { const e = el('td', {className: 'n num', textContent: text ?? '–'}); e.dataset.label = label; return e; };
  $('summary').textContent = d.rows.length ? `${live.length ? plural(live.length, 'active campaign') : 'No active campaigns'}${daily ? `, up to ${plural(+daily.toFixed(2), 'ad credit')} a day` : ''}. ${d.waiting ? '' : `${spent.toFixed(2)} spent ${PERIOD[period()]}.`}` : '';
  $('rows').replaceChildren(...rows.map(r => {
    const best = tops[r.id], asset = best?.asset || r.asset;
    return el('tr', {className: `${r.live ? 'live' : 'off'}${r.enough ? '' : ' early'}`},
      el('td', {}, r.live ? el('input', {type: 'checkbox', value: r.id, checked: on.has(r.id), ariaLabel: `Select ${r.thumb}`, onchange: picked}) : ''),
      el('td', {className: 'who'}, el('div', {className: 'cell'}, picture(r.sha ? `/image/${r.sha}?t=${token}` : previewOf(asset)),
        el('div', {}, el('strong', {textContent: r.thumb}), el('div', {className: 'sub'}, el('span', {className: 'dot'}), `${r.status}${r.thumb_count > 1 ? `, ${r.thumb_count} thumbnails combined` : ''}`),
          best ? el('div', {className: 'sub', textContent: `Best so far: ${best.name}, ${pct(best.ctr)}${best.impressions < S.min_impressions ? ' (too early)' : ''}`}) : ''))),
      el('td', {className: 'n ctr', textContent: r.ctr == null ? '–' : pct(r.ctr)}),
      el('td', {className: 'chart'}, ...(r.range ? [range(r, top)] : [el('span', {className: 'sub', textContent: d.waiting ? 'Loading stats' : period() === 'all' ? 'No data yet' : 'No ads shown in this time'})])),
      number('Impressions', r.impressions?.toLocaleString()), number('Clicks', r.clicks?.toLocaleString()), number('Spent', r.spend?.toFixed(2)), number('Cost per click', r.cpc?.toFixed(3)),
      el('td', {className: 'n'}, r.live || r.can_turn_on ? toggle(r) : ''));
  }));
  $('empty').hidden = rows.length > 0; $('legend').hidden = !rows.length;
  $('empty').textContent = d.off_count ? `No active campaigns. Tick "Show turned off" to see ${plural(d.off_count, 'older one')}.` : d.other_games ? `Your account has ${plural(d.other_games, 'campaign')}, but none for this game. Check the game chosen at the top, or its link in Setup.` : 'No campaigns for this game yet.';
  $('more').hidden = !(all && d.off_hidden); $('more').textContent = `${plural(d.off_hidden, 'older campaign')} not shown.`;
  picked();
}
function toggle(r) {
  const b = el('button', {className: 'switch', title: r.live ? 'Turn off' : 'Turn on', ariaLabel: r.thumb, onclick: () => flip([r], !r.live)});
  b.setAttribute('role', 'switch'); b.setAttribute('aria-checked', r.live); return b;
}
const boxes = () => [...$('rows').querySelectorAll('input')];
function picked() { const n = boxes().filter(b => b.checked).length; $('picked').hidden = !n; $('count').textContent = `${plural(n, 'campaign')} selected`; $('all').checked = n > 0 && n === boxes().length; }
$('all').onchange = e => { boxes().forEach(b => b.checked = e.target.checked); picked(); };
$('refresh').onclick = () => loadResults(true); $('showAll').onchange = drawResults; $('period').onchange = () => loadResults(); $('game').onchange = () => { if (!$('results').hidden) loadResults(); };
async function flip(rows, on) {
  const n = plural(rows.length, 'campaign'), word = on ? 'on' : 'off', r = rows[0];
  const note = !on ? 'They stop spending. You can turn them back on here.' : r.budget ? `It starts spending again, up to ${plural(r.budget, 'ad credit')} ${r.budget_type === 'LIFETIME' ? 'in total' : 'a day'}.` : 'It starts spending again.';
  if (!await confirmBox(`Turn ${word} ${n}?`, [el('ul', {}, ...rows.map(x => el('li', {textContent: x.thumb}))), el('p', {textContent: rows.length === 1 && !on ? 'It stops spending. You can turn it back on here.' : note})], `Turn ${word}`)) return;
  let bad; await run($('stop'), async () => { bad = (await api('switch', {universe: universe(), ids: rows.map(x => x.id), on})).results.filter(x => !x.ok); });
  if (!bad) return picked();
  await loadResults(); if ($('msg').hidden || bad.length)
    say(bad.length ? `${plural(bad.length, 'campaign')} could not be turned ${word}${on ? '' : ' and may still be spending'}. Use Ads Manager instead. ${bad[0].error}` : `${n} turned ${word}.`, bad.length);
  picked();
}
$('stop').onclick = () => { const ids = boxes().filter(b => b.checked).map(b => b.value); flip(shown.filter(r => ids.includes(r.id)), false); };

(async () => {
  try { showSettings(await api('settings')); } catch (e) { return say(e.message, true); }
  $('budget').value = S.daily_budget; tab(S.has_key && S.games.length ? 'launch' : 'setup');
  drawThumbs();
  const job = await api('job'); if (job.running) { thumbs = job.items.map(j => ({id: ++seq, name: j.name})); follow(); }
})();
