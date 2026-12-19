/* CareerSafari · 双选会画像采集端（对话式）
   一问一答：每题都能点选项或直接打字；能力/价值观/未知项用对话里的卡片收口。
   画像组装仍在 fair.py，前端只负责采集，保证前后端只有一套逻辑。 */

let Q = null;
const state = {
  answers: null,
  resume: null,
  resumeLLM: false,
  flow: [],
  flowMode: 'resume',
  exploreJobs: false,
  runId: 0,
  stepIdx: -1,
  history: [],
  awaiting: null,      // {step, botEls, resolve}：当前等待回答的步骤
  awaitingEls: [],     // 当前步骤已渲染的元素（卡片也要能随「上一步」移除）
  multiSel: new Set(),
  generated: false,
  lastDoc: null,
  lastSaved: false,
  save: true,
  me: null,
  events: [],
  eventId: '',
  profState: 'guest',
  currentProfDoc: null,
};

const CAMPUS_SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 186 115" class="campus" aria-hidden="true"><circle cx="134" cy="39" r="18" fill="#f6d7a3"/><path d="M6 72Q62 30 109 68Q155 35 202 59V116H4Z" fill="#d4ede1"/><path d="M52 42q4-1 7 3 1-5 7-6M83 27q3-1 6 2 1-4 6-5M32 57q3-1 5 2 1-4 5-4" fill="none" stroke="#72a995" stroke-width="1.4" stroke-linecap="round"/><path fill="#b0dccb" d="M8 91 20 79h14V60h14v12h7V52h8v19h62V55h9v-6h6v9h11v13h23v33H8Z"/><path fill="#eefff7" d="M30 72h143v33H30z"/><path d="M30 72h143v4H30zM29 99h144v5H29z" fill="#acd9c5"/><g fill="#79bba3"><rect x="37" y="78" width="5" height="7" rx=".6"/><rect x="37" y="89" width="5" height="7" rx=".6"/><rect x="47" y="78" width="5" height="7" rx=".6"/><rect x="47" y="89" width="5" height="7" rx=".6"/><rect x="57" y="78" width="5" height="7" rx=".6"/><rect x="57" y="89" width="5" height="7" rx=".6"/><rect x="67" y="78" width="5" height="7" rx=".6"/><rect x="67" y="89" width="5" height="7" rx=".6"/><rect x="77" y="78" width="5" height="7" rx=".6"/><rect x="77" y="89" width="5" height="7" rx=".6"/><rect x="87" y="78" width="5" height="7" rx=".6"/><rect x="87" y="89" width="5" height="7" rx=".6"/><rect x="97" y="78" width="5" height="7" rx=".6"/><rect x="97" y="89" width="5" height="7" rx=".6"/><rect x="107" y="78" width="5" height="7" rx=".6"/><rect x="107" y="89" width="5" height="7" rx=".6"/><rect x="117" y="78" width="5" height="7" rx=".6"/><rect x="117" y="89" width="5" height="7" rx=".6"/><rect x="127" y="78" width="5" height="7" rx=".6"/><rect x="127" y="89" width="5" height="7" rx=".6"/><rect x="137" y="78" width="5" height="7" rx=".6"/><rect x="137" y="89" width="5" height="7" rx=".6"/><rect x="147" y="78" width="5" height="7" rx=".6"/><rect x="147" y="89" width="5" height="7" rx=".6"/><rect x="157" y="78" width="5" height="7" rx=".6"/><rect x="157" y="89" width="5" height="7" rx=".6"/></g><path d="M25 72 36 64h123l17 8Z" fill="#409779"/><path d="M28 72h145" stroke="#1a775d" stroke-width="1.6"/><path fill="#e6f7ea" d="M74 57h50v48H74z"/><path fill="#a1d7bc" d="M79 65h40v41H79z"/><path d="M79 99V76q0-12 9-12h22q9 0 9 12v23h-8V78a12 12 0 0 0-24 0v21Z" fill="#c4e7d6"/><path d="M90 104V81a9 9 0 0 1 18 0v23Z" fill="#438b76"/><path fill="none" stroke="#f2fff5" stroke-width="2.4" d="M87 102V80a12 12 0 1 1 24 0v22M78 64v38m42-38v38"/><path d="M66 58q7 0 14-4l6-6h26l6 6q7 4 14 4l-7 3H73Z" fill="#2b846b"/><path fill="#67ac90" d="M82 50 99 39l18 11Z"/><path d="M70 58h58M83 50h32" stroke="#186b59" stroke-width="1.5"/><circle cx="99" cy="56" r="2" fill="#ffe6ac"/><g transform="translate(23 104) scale(1.1)"><path d="M-1-3Q-14-4-11-15Q-9-23-5-23Q-4-36 4-31Q10-30 9-19Q17-6 3-3Z" fill="#8fc9b1"/><path d="M0 0v-23m0 16-6-6m6 0 5-5" fill="none" stroke="#429477" stroke-width="1.1"/></g><g transform="translate(36 104) scale(0.68)"><path d="M-1-3Q-14-4-11-15Q-9-23-5-23Q-4-36 4-31Q10-30 9-19Q17-6 3-3Z" fill="#8fc9b1"/><path d="M0 0v-23m0 16-6-6m6 0 5-5" fill="none" stroke="#429477" stroke-width="1.1"/></g><g transform="translate(140 104) scale(0.83)"><path d="M-1-3Q-14-4-11-15Q-9-23-5-23Q-4-36 4-31Q10-30 9-19Q17-6 3-3Z" fill="#8fc9b1"/><path d="M0 0v-23m0 16-6-6m6 0 5-5" fill="none" stroke="#429477" stroke-width="1.1"/></g><g transform="translate(153 104) scale(1.22)"><path d="M-1-3Q-14-4-11-15Q-9-23-5-23Q-4-36 4-31Q10-30 9-19Q17-6 3-3Z" fill="#8fc9b1"/><path d="M0 0v-23m0 16-6-6m6 0 5-5" fill="none" stroke="#429477" stroke-width="1.1"/></g><g transform="translate(165 104) scale(0.89)"><path d="M-1-3Q-14-4-11-15Q-9-23-5-23Q-4-36 4-31Q10-30 9-19Q17-6 3-3Z" fill="#8fc9b1"/><path d="M0 0v-23m0 16-6-6m6 0 5-5" fill="none" stroke="#429477" stroke-width="1.1"/></g><g transform="translate(56 104) scale(0.43)"><path d="M-1-3Q-14-4-11-15Q-9-23-5-23Q-4-36 4-31Q10-30 9-19Q17-6 3-3Z" fill="#8fc9b1"/><path d="M0 0v-23m0 16-6-6m6 0 5-5" fill="none" stroke="#429477" stroke-width="1.1"/></g><g transform="translate(130 104) scale(0.45)"><path d="M-1-3Q-14-4-11-15Q-9-23-5-23Q-4-36 4-31Q10-30 9-19Q17-6 3-3Z" fill="#8fc9b1"/><path d="M0 0v-23m0 16-6-6m6 0 5-5" fill="none" stroke="#429477" stroke-width="1.1"/></g><path d="M9 106h173M20 109h150M78 112h42" fill="none" stroke="#9ecdb9" stroke-width="1.2" stroke-linecap="round"/><path d="M66 105h66m-62-3h58" stroke="#6da992" stroke-width="2"/></svg>';
const WING_SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000" class="wing-logo" aria-hidden="true"><defs><linearGradient id="fairWingEntry" x1=".2" y1="0" x2=".73" y2="1"><stop stop-color="#14B6A6"/><stop offset="1" stop-color="#007165"/></linearGradient></defs><rect width="1000" height="1000" rx="228" fill="url(#fairWingEntry)"/><path fill="#9ce9d6" d="M421 510 401 191Q402 174 416 189L664 425 510 561Z"/><path fill="#c4f5e6" d="M516 600 310 854Q300 864 303 846L362 623Z"/><path fill="#FFFFFF" d="M112 483 Q98 472 118 473L422 478 614 365Q714 290 798 381L827 422 762 465Q736 478 683 558Q590 692 392 652L158 724Q142 728 155 714L276 607Z"/><path fill="#b1eddb" d="M421 477 614 364 504 561Z"/><path fill="#fff" d="M504 561 173 201Q159 185 179 190L494 279Q529 289 550 318L600 374Z"/><path fill="#d6f7ed" d="M503 560 173 201Q159 185 179 190L548 383Z"/><path fill="#FE7B20" d="M789 372 924 420Q938 428 921 434L756 471Z"/><circle cx="734" cy="402" r="22" fill="#075851"/></svg>';

let pendingExternalResume = null;
let externalResumeCb = null;
window.addEventListener('message', function(ev){
  if (ev.origin !== location.origin) return;
  const d = ev.data || {};
  if (!d || d.type !== 'fair:resume-file' || !d.file) return;
  if (externalResumeCb) {
    const cb = externalResumeCb;
    externalResumeCb = null;
    cb(d.file);
  } else {
    pendingExternalResume = d.file;
  }
});

function takeExternalResume(timeoutMs) {
  if (pendingExternalResume) {
    const f = pendingExternalResume;
    pendingExternalResume = null;
    return Promise.resolve(f);
  }
  return new Promise(resolve => {
    let done = false;
    const finish = f => {
      if (done) return;
      done = true;
      clearTimeout(tm);
      if (externalResumeCb === onFile) externalResumeCb = null;
      resolve(f || null);
    };
    const onFile = f => finish(f);
    externalResumeCb = onFile;
    try {
      if (window.parent && window.parent !== window) {
        window.parent.postMessage({ type: 'fair:upload-ready' }, location.origin);
      }
    } catch (e) {}
    const tm = setTimeout(() => finish(null), timeoutMs || 2500);
  });
}

const $ = id => document.getElementById(id);
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g,
  c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const sleep = ms => new Promise(r => setTimeout(r, ms));

async function api(path, opts) {
  const r = await fetch(path, Object.assign({ headers: { 'Content-Type': 'application/json' } }, opts || {}));
  try { return await r.json(); } catch (e) { return { ok: false, error: `请求失败（HTTP ${r.status}）` }; }
}

/* ---------------- 数据 ---------------- */

function blankAnswers() {
  return {
    target_stage: '', attained_degree: '', major: '', grade: '',
    direction_interest: '', region: '', timeline: '', dealbreaker: '', intern_goal: '',
    /* 2026-11-29：经历从「一句话」改成表格式，三类分开存；direction_interest
       仍拼成一句话，下游 shim / 报告 / 匹配端读的是它，格式不许变。 */
    internships: [], competitions: [], papers: [],
    intended_jobs: [],
    skills: [],
    riasec: { R: 0, I: 0, A: 0, S: 0, E: 0, C: 0 },
    mbti: '', mbti_caveat_ack: false,
    values: { salary: 0, stability: 0, growth: 0, autonomy: 0, impact: 0, balance: 0 },
    unknowns: [],
    identity: { name: '', school: '', major: '', degree: '', grade: '',
                graduation: '', phone: '', email: '' },
    fair: { event_name: '', event_date: '', event_city: '', target_stage: '', stage_detail: '',
            target_industries: [], target_company_types: [], on_site_goals: [],
            availability: '', resume_status: '', self_intro: '', home_city: '' },
  };
}

function syncAnswers() {
  const a = state.answers, id = a.identity;
  a.major = id.major || a.major;
  a.grade = id.grade || a.grade;
  a.attained_degree = id.degree || a.attained_degree;
  if (a.fair.stage_detail && !a.target_stage) a.target_stage = a.fair.target_stage;
}

function todayISO() {
  const d = new Date();
  const p = n => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/* ---------------- 消息 ---------------- */

function scrollBottom() {
  window.scrollTo({ top: document.body.scrollHeight, behavior: 'smooth' });
}

function appendMsg(kind, html, cls, opts) {
  const o = opts || {};
  const el = document.createElement('div');
  el.className = 'msg ' + kind + (cls ? ' ' + cls : '') + (o.noAnim ? ' no-anim' : '');
  el.innerHTML = `<div class="avatar">${kind === 'bot' ? 'C' : '我'}</div><div class="bubble">${html}</div>`;
  $('chat').appendChild(el);
  scrollBottom();
  return el;
}

function appendTyping() {
  const el = document.createElement('div');
  el.className = 'msg bot';
  el.innerHTML = '<div class="avatar">C</div><div class="bubble typing" role="status" aria-label="正在输入"><i></i><i></i><i></i></div>';
  $('chat').appendChild(el);
  scrollBottom();
  return el;
}

function shakeEl(el) {
  if (!el) return;
  const seq = (el.__shakeSeq || 0) + 1;
  el.__shakeSeq = seq;
  if (el.__shakeTimer) { clearTimeout(el.__shakeTimer); el.__shakeTimer = null; }
  el.classList.remove('shake');
  void el.offsetWidth;
  el.classList.add('shake');
  const clear = () => {
    if (el.__shakeSeq !== seq) return;
    el.classList.remove('shake');
    if (el.__shakeTimer) { clearTimeout(el.__shakeTimer); el.__shakeTimer = null; }
  };
  const onEnd = (ev) => {
    if (ev.target !== el || ev.animationName !== 'shake') return;
    el.removeEventListener('animationend', onEnd);
    clear();
  };
  el.addEventListener('animationend', onEnd);
  el.__shakeTimer = setTimeout(clear, 460);
}

function shakeComposer() {
  shakeEl($('composer'));
}

async function say(html, opts) {
  const o = opts || {};
  const runId = state.runId;
  const temp = appendTyping();
  await sleep(o.fast ? 120 : 240);
  temp.remove();
  if (state.runId !== runId) return null;
  return appendMsg('bot', html, [o.wide ? 'wide' : '', o.cls || ''].filter(Boolean).join(' '), { noAnim: !!o.noAnim });
}

function note(kind, html) {
  return `<div class="note ${kind}"><span class="ic">${{ ok: '✓', warn: '⚠', bad: '✕' }[kind] || 'i'}</span><div>${html}</div></div>`;
}

/* ---------------- 选项与输入 ---------------- */

function renderQuick(step) {
  const box = $('quick');
  box.innerHTML = '';
  const add = (label, onClick, cls) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'chip ' + (cls || '');
    b.textContent = label;
    b.onclick = onClick;
    box.appendChild(b);
    return b;
  };
  const valueOf = o => (typeof o === 'string' ? o : o.value);
  const labelOf = o => (typeof o === 'string' ? o : o.label);

  if (step.kind === 'single') {
    step.options.forEach(o => add(labelOf(o), () => answer({ value: valueOf(o), label: labelOf(o) })));
    if (step.optional) add('跳过', () => answer({ value: '', label: '跳过', skipped: true }), 'chip-skip');
  } else if (step.kind === 'multi') {
    step.options.forEach(o => {
      const b = add(labelOf(o), () => {
        if (state.multiSel.has(valueOf(o))) state.multiSel.delete(valueOf(o));
        else state.multiSel.add(valueOf(o));
        b.classList.toggle('on', state.multiSel.has(valueOf(o)));
      });
      if (state.multiSel.has(valueOf(o))) b.classList.add('on');
    });
    add('选好了', () => {
      const picked = step.options.filter(o => state.multiSel.has(valueOf(o)));
      answer({
        value: picked.map(valueOf),
        label: picked.length ? picked.map(labelOf).join('、') : '都不选',
        empty: picked.length === 0,
      });
    }, 'chip-done');
    if (step.optional) add('跳过', () => answer({ value: [], label: '跳过', skipped: true }), 'chip-skip');
  } else if (step.kind === 'text' && step.optional) {
    add('跳过', () => answer({ value: '', label: '跳过', skipped: true }), 'chip-skip');
  }
  $('hint').textContent = step.hint || '';
}

function enableInput(step) {
  const input = $('msg');
  input.disabled = false;
  input.value = '';
  input.placeholder = step.placeholder || '直接打字也可以，Enter 发送…';
  $('send').disabled = false;
  setTimeout(() => { try { input.focus({ preventScroll: true }); } catch (e) {} }, 60);
}

function disableComposer() {
  $('msg').disabled = true;
  $('msg').value = '';
  $('send').disabled = true;
  $('quick').innerHTML = '';
  $('hint').textContent = '';
  $('msg').placeholder = '';
}

function answer(res) {
  const a = state.awaiting;
  if (!a) return;
  state.awaiting = null;
  state.awaitingEls = [];
  disableComposer();
  a.resolve(res);
}

function waitAnswer(step, botEls) {
  return new Promise(resolve => {
    state.multiSel = new Set();
    state.awaiting = { step, botEls, resolve };
    state.awaitingEls = botEls;
    renderQuick(step);
    enableInput(step);
  });
}

function normText(s) {
  return String(s || '').toLowerCase().replace(/[\s，,。.、；;：:（）()「」『』]/g, '');
}

function matchSingle(step, text) {
  const t = normText(text);
  if (!t) return null;
  const alias = step.alias || {};
  for (const key of Object.keys(alias)) {
    if (t.includes(normText(key))) {
      const want = alias[key];
      return step.options.find(o => (typeof o === 'string' ? o : o.value) === want
        || (typeof o === 'string' ? o : o.label) === want) || null;
    }
  }
  return step.options.find(o => {
    const label = normText(typeof o === 'string' ? o : o.label);
    return label === t || label.includes(t) || t.includes(label);
  }) || null;
}

function sendTyped() {
  const a = state.awaiting;
  if (!a) return;
  const text = $('msg').value.trim();
  if (!text) return;
  const step = a.step;

  if (text === '跳过' && step.optional) {
    $('msg').value = '';
    answer({ value: step.kind === 'multi' ? [] : '', label: '跳过', skipped: true });
    return;
  }

  if (step.kind === 'text') {
    const parsed = step.parse ? step.parse(text) : { value: text };
    if (parsed && parsed.error) { shakeComposer(); say(parsed.error, { fast: true }); return; }
    $('msg').value = '';
    answer({ value: parsed.value, label: text });
    return;
  }

  if (step.kind === 'single') {
    // 只接受「整句就是选项或别名」的规范值；带修饰的长句原样保留（仅参考）
    if (step.allowCustom) {
      const t = normText(text);
      const exact = step.options.find(o => normText(typeof o === 'string' ? o : o.label) === t);
      const aliasKey = Object.keys(step.alias || {}).find(k => normText(k) === t);
      let value = '';
      if (exact) value = typeof exact === 'string' ? exact : exact.value;
      else if (aliasKey) value = step.alias[aliasKey];
      if (value) {
        $('msg').value = '';
        answer({ value, label: value });
        return;
      }
      const custom = text.slice(0, 60);
      $('msg').value = '';
      answer({ value: custom, label: custom, custom: true });
      return;
    }
    const hit = matchSingle(step, text);
    if (!hit) {
      shakeComposer();
      say(`没太听清。可以点下面的选项，或者换个说法（例如「${esc((typeof step.options[0] === 'string' ? step.options[0] : step.options[0].label))}」）。`, { fast: true });
      return;
    }
    $('msg').value = '';
    answer({ value: typeof hit === 'string' ? hit : hit.value, label: typeof hit === 'string' ? hit : hit.label });
    return;
  }

  if (step.kind === 'multi') {
    if (/^(好了|选好了|完成|就这些|不用了)$/.test(text)) {
      const picked = step.options.filter(o => state.multiSel.has(typeof o === 'string' ? o : o.value));
      $('msg').value = '';
      answer({
        value: picked.map(o => (typeof o === 'string' ? o : o.value)),
        label: picked.length ? picked.map(o => (typeof o === 'string' ? o : o.label)).join('、') : '都不选',
        empty: picked.length === 0,
      });
      return;
    }
    let matched = 0;
    text.split(/[，,、/;；\s]+/).filter(Boolean).forEach(tok => {
      const hit = matchSingle(step, tok);
      if (hit) { state.multiSel.add(typeof hit === 'string' ? hit : hit.value); matched++; }
    });
    if (!matched) { shakeComposer(); say('没匹配到选项。可以点下面的多选项，选完点「选好了」。', { fast: true }); return; }
    $('msg').value = '';
    renderQuick(step);
    $('hint').textContent = '已加入，继续选或点「选好了」。';
  }
}

/* ---------------- 步骤定义 ---------------- */


/* 没有简历时：学校 / 专业 / 年级 **分三个框**。专业必填，学校和年级可空。
   为什么不再用「一句话说清」：旧版把第一个词当学校，学生只写「材料 研三」时
   专业被吞成空（school=材料、major=''），后段匹配再拿默认专业顶上，整张榜都错。
   为什么专业改必填：专业是「岗位对不对口」的唯一判据，空着后端只能编一个默认
   专业去判，等于替学生答题。学校/年级只影响展示与校招资格，不写不影响结论，
   所以仍可空。 */
const IDENTITY_GRADES = ['研一', '研二', '研三', '大四', '大三', '大二', '大一'];

function identityFieldsStep(opts) {
  const o = opts || {};
  return {
    id: 'id-fields',
    kind: 'card',
    ask: o.ask || '先填学校和专业（专业必填）。',
    render() {
      const id = state.answers.identity || {};
      const html = `<div class="chat-card">
        <div class="grid g2" style="margin-top:8px">
          <div class="f"><label>学校</label>
            <input data-k="school" type="text" maxlength="60" value="${esc(id.school || '')}" placeholder="比如：南京大学"></div>
          <div class="f"><label>专业 <span style="color:#b91c1c">*</span></label>
            <input data-k="major" type="text" maxlength="40" value="${esc(id.major || '')}" placeholder="比如：材料科学与工程" required></div>
          <div class="f"><label>年级</label>
            <select data-k="grade"><option value="">未填</option>${IDENTITY_GRADES.map(g => `<option ${id.grade === g ? 'selected' : ''}>${g}</option>`).join('')}</select></div>
        </div>
        <div class="cc-sub" data-err style="display:none;color:#b91c1c">请填专业全称或方向，例如「材料科学与工程」「会计」。</div>
        <div class="cc-actions">
          <button type="button" class="btn btn-p" data-act="save">保存并继续</button>
        </div>
      </div>`;
      const el = appendMsg('bot', html, 'wide');
      const root = el.querySelector('.bubble');
      state.awaiting = { step: null, botEls: [el], resolve: () => {} };
      state.awaitingEls = (state.awaitingEls || []).concat([el]);
      return new Promise(resolve => {
        const errEl = root.querySelector('[data-err]');
        const majorEl = root.querySelector('[data-k="major"]');
        const finish = () => {
          const v = {};
          root.querySelectorAll('[data-k]').forEach(x => { v[x.dataset.k] = String(x.value || '').trim(); });
          if (!v.major) {                       // 专业必填：就地拦下，卡片不关闭、已填的学校和年级不丢
            if (errEl) errEl.style.display = '';
            shakeEl(root.querySelector('.chat-card') || root);
            try { majorEl.focus(); } catch (e) {}
            return;
          }
          state.awaiting = null;
          el.classList.add('resolved');
          root.querySelectorAll('button,input,select').forEach(x => { try { x.disabled = true; } catch (e) {} });
          const shown = [v.school, v.major, v.grade].filter(Boolean).join(' · ');
          resolve({ value: v, skipped: false, label: shown });
        };
        if (majorEl) majorEl.oninput = () => { if (errEl) errEl.style.display = 'none'; };
        root.querySelector('[data-act="save"]').onclick = () => finish();
      });
    },
    apply(res) {
      if (res.skipped) return;
      const v = res.value || {};
      state.answers.identity.school = v.school || '';
      state.answers.identity.major = v.major || '';
      state.answers.identity.grade = v.grade || '';
      syncAnswers();
    },
    reset() {
      state.answers.identity.school = '';
      state.answers.identity.major = '';
      state.answers.identity.grade = '';
      syncAnswers();
    },
  };
}

function fairStep(id, ask, opts) {
  const o = opts || {};
  return {
    id: 'fair-' + id,
    kind: o.options ? 'single' : 'text',
    ask,
    options: o.options || [],
    optional: o.optional === true,
    allowCustom: o.allowCustom === true,
    alias: o.alias || {},
    placeholder: o.placeholder,
    hint: o.hint,
    apply(res) {
      if (res.skipped) return;
      if (o.after) o.after(res.value, state.answers);
    },
    reset() {
      if (o.reset) o.reset(state.answers);
    },
  };
}

/* ---------------- 卡片 ---------------- */

function makeCard(html, wire, opts) {
  const el = appendMsg('bot', html, 'wide', opts);
  const root = el.querySelector('.bubble');
  state.awaitingEls = [el];
  return new Promise(resolve => {
    const done = value => {
      el.classList.add('resolved');
      el.querySelectorAll('button,input,select,textarea').forEach(x => { try { x.disabled = true; } catch (e) {} });
      state.awaiting = null;
      resolve(value);
    };
    state.awaiting = { step: null, botEls: [el], resolve: () => {} };
    wire(root, done);
  });
}

async function uploadResumeFile(file, useLLM, msgEl, opts) {
  const o = opts || {};
  if (!file) return { ok: false, cancelled: true };
  if (msgEl) {
    msgEl.innerHTML = '<span class="spin"></span> 正在准备简历…';
  }
  if (file.size > Q.fair.max_resume_bytes) {
    const text = `文件超过 ${Math.round(Q.fair.max_resume_bytes / 1024 / 1024)} MB 上限。`;
    if (msgEl) msgEl.innerHTML = note('bad', text);
    return { ok: false, error: text };
  }
  // 手机原图动辄 6-10MB，视觉模型对整图 base64 有体积上限，超了直接 400
  // （2026-12-11 实测 6.9MB 原图必失败、0.5-0.6MB 稳定成功）。上传前压到 900KB 内。
  // 关键：不能用 new File()——部分 Android WebView 不支持该构造器，抛错后会被
  // 静默 catch 掉、回落成原图，表现成「压了还是 400」。这里一律用 Blob，
  // 文件名走 FormData.append 的第三个参数。
  let fname = file.name || 'resume.jpg';
  // 只有文档类才跳过压缩。其余一律先试着当图片压——Android 拍照回来的文件
  // 常常既没有扩展名、type 也是空串，按类型判断会漏掉，结果原图直传被模型 400。
  const isDoc = /\.(docx|txt|md|html?|pdf)$/i.test(fname);
  if (!isDoc) {
    try {
      if (msgEl) msgEl.innerHTML = '<span class="spin"></span> 正在压缩照片…';
      const small = await shrinkImage(file, 1600, 0.85, 900 * 1024);
      if (small && small.blob && small.blob.size < file.size) {
        file = small.blob; fname = small.name;
      }
    } catch (e) {
      // 压不了就原样上传，绝不在这里拦人：
      // APK 相机原图已在原生侧压到 1600px，浏览器这层解不开（HEIC/内存不足）
      // 也不影响上传；服务端读不了会自己说原因。只把体积露出来便于判断。
      if (msgEl) {
        msgEl.innerHTML = '<span class="spin"></span> 正在解析简历（'
          + Math.round(file.size / 1024) + ' KB，未压缩）…';
      }
    }
  }
  if (msgEl) {
    msgEl.innerHTML = '<span class="spin"></span> 正在解析简历（'
      + Math.round(file.size / 1024) + ' KB）…';
  }
  const fd = new FormData();
  fd.append('file', file, fname);
  let resp;
  try {
    resp = await fetch(`/api/fair/resume?use_llm=${useLLM ? 'true' : 'false'}`,
      { method: 'POST', body: fd });
  } catch (e) {
    const text = '网络中断：简历未解析，已填内容不会丢；可以重试、重新选文件，或改用填写专业继续。';
    if (msgEl) msgEl.innerHTML = note('bad', text);
    return { ok: false, network: true, error: text };
  }
  let r = null;
  try { r = await resp.json(); } catch (e) {
    const text = `服务返回异常（HTTP ${resp.status}），请重试或改用填写专业继续。`;
    if (msgEl) msgEl.innerHTML = note('bad', text);
    return { ok: false, error: text };
  }
  if (!resp.ok || !r || !r.ok) {
    // 光显示「没读到文字」会让人干瞪眼，把服务端给的原因一并露出来。
    const why = ((r && r.warnings) || []).filter(Boolean).slice(0, 2).map(esc).join('<br>');
    const text = esc((r && (r.error || r.detail)) || `解析失败（HTTP ${resp.status}）`) + (why ? '<br>' + why : '');
    if (msgEl) msgEl.innerHTML = note('bad', text);
    return { ok: false, error: text };
  }
  state.resumeLLM = !!useLLM;
  state.resume = {
    uploaded: true, filename: r.filename, chars: r.chars, sha256: r.sha256,
    method: r.method, model: r.model, fields: r.fields || {}, skills: r.skills || [],
    experiences: r.experiences || [], competitions: r.competitions || [],
    papers: r.papers || [], certificates: r.certificates || [],
    intended_jobs: r.intended_jobs || [],
    warnings: r.warnings || [], llm: r.llm || {},
    source_method: r.source_method || r.method || '',
  };
  prefillFromResume(r.fields || {});
  applyResumeTypedToAnswers(state.resume, !!o.mergeOnly);
  const _jobs = resumeIntendedJobs(state.resume);
  state.answers.intended_jobs = _jobs;
  syncAnswers();
  return { ok: true, result: r };
}

async function startCard() {
  const html = `<div class="chat-card entry-card" id="entry-card">
    <div class="entry-top">
      <div class="entry-title-wrap">
        <div class="entry-kicker">求职画像</div>
        <div class="entry-title">我的专业<br>能做什么？</div>
      </div>
      <div class="entry-art">${CAMPUS_SVG}</div>
    </div>
    <div class="entry-actions">
      <button type="button" class="btn btn-p entry-upload" data-act="upload">
        <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M12 16V5m0 0-4 4m4-4 4 4M5 19h14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>
        上传简历</button>
      <button type="button" class="btn entry-manual" data-act="manual">填写专业，看看推荐岗位</button>
    </div>
    <input type="file" id="resume-file" accept=".docx,.pdf,.txt,.md,.markdown,.html,.htm,.jpg,.jpeg,.png,.webp,.bmp" hidden>
    <label class="check slim entry-consent"><input type="checkbox" id="use-llm">
      <span>允许云端识别简历</span></label>
    <div id="upload-msg" class="cc-sub entry-msg" role="status" aria-live="polite"></div>
    <div class="entry-foot">
      <button type="button" class="entry-link" data-act="later">稍后再填</button>
      <button type="button" class="entry-link entry-guided" data-act="guided">
        <svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M21 12a8 8 0 0 1-8 8H6l-3 2 1-5a8 8 0 1 1 17-5Z" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><path d="M8 11h8M8 15h5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>
        一步步引导我</button>
    </div>
  </div>`;
  return makeCard(html, (root, done) => {
    const fileInput = root.querySelector('#resume-file');
    const useLLM = root.querySelector('#use-llm');
    const msg = root.querySelector('#upload-msg');
    const uploadBtn = root.querySelector('[data-act="upload"]');
    const manualBtn = root.querySelector('[data-act="manual"]');
    let busy = false;
    root.querySelector('[data-act="upload"]').onclick = () => { if (!busy) fileInput.click(); };
    root.querySelector('[data-act="manual"]').onclick = () => {
      if (busy) return;
      state.resumeLLM = false;
      done({ action: 'manual' });
    };
    root.querySelector('[data-act="later"]').onclick = () => {
      if (busy) return;
      done({ action: 'later' });
    };
    root.querySelector('[data-act="guided"]').onclick = () => {
      if (busy) return;
      done({ action: 'guided' });
    };
    fileInput.onchange = async () => {
      const file = fileInput.files && fileInput.files[0];
      if (!file) return;
      busy = true;
      uploadBtn.disabled = true; manualBtn.disabled = true;
      const res = await uploadResumeFile(file, useLLM.checked, msg, { mergeOnly: false });
      busy = false;
      if (res && res.ok) {
        done({ action: 'uploaded' });
      } else {
        uploadBtn.disabled = false; manualBtn.disabled = false;
        fileInput.value = '';
      }
    };
  });
}

/** 上传前把手机原图缩到可识别尺寸：最长边 maxEdge、JPEG quality。 */
function shrinkImage(file, maxEdge, quality, targetBytes) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      URL.revokeObjectURL(url);
      try {
        const w = img.naturalWidth || img.width, h = img.naturalHeight || img.height;
        if (!w || !h) { reject(new Error('图片尺寸读取失败')); return; }
        const scale = Math.min(1, maxEdge / Math.max(w, h));
        const cw = Math.max(1, Math.round(w * scale));
        const ch = Math.max(1, Math.round(h * scale));
        const cv = document.createElement('canvas');
        cv.width = cw; cv.height = ch;
        const cx = cv.getContext('2d');
        cx.fillStyle = '#fff'; cx.fillRect(0, 0, cw, ch);
        cx.drawImage(img, 0, 0, cw, ch);
        const base = (file.name || 'resume').replace(/\.[^.]+$/, '');
        // 一次压不到目标体积就逐级降质（0.85 → 0.75 → 0.65 → 0.55）。
        const tries = [quality, 0.75, 0.65, 0.55];
        let i = 0;
        const attempt = () => {
          const done = b => {
            if (!b) { reject(new Error('压缩失败（编码返回空）')); return; }
            if (!targetBytes || b.size <= targetBytes || i >= tries.length - 1) {
              resolve({ blob: b, name: base + '.jpg', w: cw, h: ch });
            } else { i++; attempt(); }
          };
          if (cv.toBlob) {
            cv.toBlob(done, 'image/jpeg', tries[i]);
          } else {
            // 老 WebView 没有 canvas.toBlob，用 toDataURL 手工转回 Blob。
            try {
              const durl = cv.toDataURL('image/jpeg', tries[i]);
              const bin = atob(durl.split(',')[1]);
              const buf = new Uint8Array(bin.length);
              for (let k = 0; k < bin.length; k++) buf[k] = bin.charCodeAt(k);
              done(new Blob([buf], { type: 'image/jpeg' }));
            } catch (e2) { reject(new Error('压缩失败（不支持 canvas 编码）')); }
          }
        };
        attempt();
      } catch (e) { reject(e); }
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      // 有些 WebView（尤其低内存或 HEIC）用 <img> 解不动，但 createImageBitmap
      // 走另一条解码路径能成，这里补试一次再放弃。
      if (typeof createImageBitmap !== 'function') {
        reject(new Error('图片解码失败，可能是 HEIC 等不支持的格式'));
        return;
      }
      createImageBitmap(file).then(bmp => {
        try {
          const w = bmp.width, h = bmp.height;
          if (!w || !h) { reject(new Error('图片尺寸读取失败')); return; }
          const scale = Math.min(1, maxEdge / Math.max(w, h));
          const cw = Math.max(1, Math.round(w * scale));
          const ch = Math.max(1, Math.round(h * scale));
          const cv = document.createElement('canvas');
          cv.width = cw; cv.height = ch;
          const cx = cv.getContext('2d');
          cx.fillStyle = '#fff'; cx.fillRect(0, 0, cw, ch);
          cx.drawImage(bmp, 0, 0, cw, ch);
          if (bmp.close) bmp.close();
          const base = (file.name || 'resume').replace(/\.[^.]+$/, '');
          cv.toBlob(b => {
            if (!b) { reject(new Error('压缩失败（编码返回空）')); return; }
            resolve({ blob: b, name: base + '.jpg', w: cw, h: ch });
          }, 'image/jpeg', quality);
        } catch (e) { reject(e); }
      }).catch(() => reject(new Error('图片解码失败，可能是 HEIC 等不支持的格式')));
    };
    img.src = url;
  });
}

function resumeIntendedJobs(r) {
  r = r || {};
  const src = r.intended_jobs || (r.extraction && r.extraction.intended_jobs) || [];
  const out = [];
  (Array.isArray(src) ? src : []).forEach(x => {
    const v = String(x == null ? '' : x).trim();
    if (v && out.indexOf(v) < 0) out.push(v);
  });
  return out.slice(0, 12);
}

function parseIntendedJobsText(s) {
  const out = [];
  String(s || '').split(/[、，,；;｜|\n]+/).forEach(chunk => {
    chunk = chunk.trim();
    if (!chunk) return;
    const segs = chunk.split(/[/／]/).map(x => x.trim()).filter(Boolean);
    const merged = [];
    for (let i = 0; i < segs.length; i++) {
      if (segs[i].length <= 2 && i + 1 < segs.length) {
        merged.push(segs[i] + '/' + segs[i + 1]);
        i++;
      } else {
        merged.push(segs[i]);
      }
    }
    merged.forEach(x => { if (x && out.indexOf(x) < 0) out.push(x); });
  });
  return out.slice(0, 12);
}

function prefillFromResume(fields) {
  const map = { name: 'name', school: 'school', major: 'major', degree: 'degree',
    grade: 'grade', graduation: 'graduation', phone: 'phone', email: 'email' };
  Object.keys(map).forEach(key => {
    const f = fields[key];
    if (f && f.value && !state.answers.identity[map[key]]) state.answers.identity[map[key]] = f.value;
  });
  syncAnswers();
}

function _itemText(x) {
  if (x == null) return '';
  if (typeof x === 'string') return x.trim();
  return String(x.text || x.title || x.name || '').trim();
}

/* 简历解析结果 → 实习/竞赛/论文三类独立输入行。
   解析器把竞赛、论文也平铺进 experiences（带「竞赛：」「论文：」前缀），
   这里拆回三类；技能只留在技能区，不当作经历。 */
function resumeTypedBuckets(r) {
  r = r || {};
  const exps = (Array.isArray(r.experiences) ? r.experiences : []).map(_itemText).filter(Boolean);
  const prefComp = [], prefPaper = [], plain = [];
  exps.forEach(t => {
    if (/^竞赛[:：]/.test(t)) prefComp.push(t.replace(/^竞赛[:：]\s*/, ''));
    else if (/^论文[:：]/.test(t)) prefPaper.push(t.replace(/^论文[:：]\s*/, ''));
    else plain.push(t);
  });
  const compList = (Array.isArray(r.competitions) && r.competitions.length)
    ? r.competitions.map(_itemText).filter(Boolean) : prefComp;
  const paperList = (Array.isArray(r.papers) && r.papers.length)
    ? r.papers.map(_itemText).filter(Boolean) : prefPaper;
  const skills = new Set((Array.isArray(r.skills) ? r.skills : [])
    .map(x => String((x && x.name) || x || '').trim()).filter(Boolean));
  const internships = plain.filter(t => !(skills.has(t)
      && !/[实习|工作|项目|负责|参与|研究|实验|比赛|竞赛|论文]/.test(t)))
    .map(t => ({ work: t.slice(0, 80) }));
  return {
    internships,
    competitions: compList.map(t => ({ work: t.slice(0, 80) })),
    papers: paperList.map(t => ({ title: t.slice(0, 80) })),
  };
}

function composeExpTextFromAnswers(a) {
  a = a || state.answers || {};
  return EXP_SECTIONS.map(sec => (a[sec.key] || []).map(o => expLine(o, sec.key)).filter(Boolean).join('；'))
    .filter(Boolean).join('；');
}

function applyResumeTypedToAnswers(r, mergeOnly) {
  const got = resumeTypedBuckets(r);
  const a = state.answers;
  ['internships', 'competitions', 'papers'].forEach(k => {
    if (!mergeOnly) { a[k] = got[k]; return; }
    const cur = Array.isArray(a[k]) ? a[k] : [];
    const seen = new Set(cur.map(o => expLine(o, k)));
    got[k].forEach(o => {
      const line = expLine(o, k);
      if (line && !seen.has(line)) { cur.push(o); seen.add(line); }
    });
    a[k] = cur;
  });
  a.direction_interest = composeExpTextFromAnswers(a);
}

function makeExpRow(sec, data) {
  const row = document.createElement('div');
  row.className = 'exp-row';
  data = data || {};
  row.innerHTML = sec.cols.map(c => {
    const val = data[c.k] == null ? '' : String(data[c.k]);
    if (c.type === 'select') {
      // 首项给「未选」而不是栏名：栏名已在表头出现，重复一遍会让人以为它是选项。
      return `<select data-k="${c.k}" aria-label="${esc(c.label)}"><option value="">未选</option>`
        + c.options.map(o => `<option ${val === o ? 'selected' : ''}>${esc(o)}</option>`).join('') + '</select>';
    }
    return `<input type="text" data-k="${c.k}" maxlength="80" value="${esc(val)}" placeholder="如：${esc(c.ph)}" aria-label="${esc(c.label)}">`;
  }).join('') + '<button type="button" class="exp-del" title="删掉这一行" aria-label="删掉这一行">×</button>';
  return row;
}

function expSectionsMarkup() {
  return EXP_SECTIONS.map(sec => `<div class="exp-sec" data-sec="${sec.key}">
    <div class="exp-hd">${esc(sec.name)}</div>
    <div class="exp-head">${sec.cols.map(c => `<span>${esc(c.label)}</span>`).join('')}</div>
    <div class="exp-rows"></div>
    <button type="button" class="exp-add" data-add="${sec.key}">＋ 添加${esc(sec.unit)}</button>
  </div>`).join('');
}

/* 共用经历编辑器：每类至少留一行空行；整块空着即视为没填。 */
function mountExpEditor(root, initial, opts) {
  const o = opts || {};
  const init = initial || {};
  const syncDel = box => {
    const rows = box.querySelectorAll('.exp-row');
    const onlyOne = rows.length <= 1;
    rows.forEach(r => {
      const b = r.querySelector('.exp-del');
      if (!b) return;
      b.disabled = onlyOne;
      b.title = onlyOne ? '每类至少留一行，不填可直接留空' : '删掉这一行';
      b.setAttribute('aria-label', b.title);
    });
  };
  const addRow = (key, data, focus) => {
    const sec = EXP_SECTIONS.find(s => s.key === key);
    const box = root.querySelector('.exp-sec[data-sec="' + key + '"] .exp-rows');
    if (!sec || !box) return null;
    const row = makeExpRow(sec, data);
    const del = row.querySelector('.exp-del');
    if (del) del.onclick = () => { row.remove(); syncDel(box); };
    box.appendChild(row);
    syncDel(box);
    if (focus) {
      const first = row.querySelector('input,select');
      if (first) { try { first.focus({ preventScroll: true }); } catch (e) {} }
      scrollBottom();
    }
    return row;
  };
  EXP_SECTIONS.forEach(sec => {
    const rows = Array.isArray(init[sec.key]) ? init[sec.key] : [];
    if (rows.length) rows.forEach(o2 => addRow(sec.key, o2, false));
    else if (o.emptyRow !== false) addRow(sec.key, null, false);
  });
  root.querySelectorAll('.exp-add').forEach(b => {
    b.onclick = () => addRow(b.dataset.add, null, true);
  });
  return { addRow, collect: () => collectExp(root) };
}

function expCountsText(got) {
  got = got || {};
  const n = (got.internships || []).length, m = (got.competitions || []).length,
        p = (got.papers || []).length;
  const parts = [n ? '实习 ' + n + ' 段' : '', m ? '竞赛 ' + m + ' 项' : '', p ? '论文 ' + p + ' 篇' : '']
    .filter(Boolean);
  return parts.join(' · ');
}

function resumeSourceTag(f) {
  const src = f && f.source;
  if (src !== 'manual_edit') return '';
  return '<span class="rs-tag">已修改</span>';
}

async function resumeSummaryCard() {
  const r = state.resume || {};
  const id = state.answers.identity || {};
  const f = r.fields || {};
  const jobs = (state.answers.intended_jobs && state.answers.intended_jobs.length)
    ? state.answers.intended_jobs.slice() : resumeIntendedJobs(r);
  const expNow = {
    internships: state.answers.internships || [],
    competitions: state.answers.competitions || [],
    papers: state.answers.papers || [],
  };
  const degrees = (Q.fair.degrees && Q.fair.degrees.length) ? Q.fair.degrees : ['本科', '硕士', '博士', '大专'];
  const grades = ['研一', '研二', '研三', '大四', '大三', '大二', '大一'];
  const degOpts = ['<option value="">未填</option>'].concat(
    degrees.map(d => `<option ${id.degree === d ? 'selected' : ''}>${esc(d)}</option>`)).join('');
  const gradeOpts = ['<option value="">未填</option>'].concat(
    grades.map(d => `<option ${id.grade === d ? 'selected' : ''}>${esc(d)}</option>`)).join('');
  const skills = (r.skills || []).map(s => `<span class="tag ok" title="${esc(s.evidence || '')}">${esc(s.name)}</span>`).join('');
  const warn = (r.warnings || []).length
    ? `<details class="rs-more rs-warn"><summary>识别提示（${(r.warnings || []).length}）</summary><div class="rs-warn-body">${r.warnings.map(esc).join('<br>')}</div></details>` : '';
  const html = `<div class="chat-card rs-card" id="resume-confirm-card">
    <div class="rs-head">
      <div>
        <div class="rs-title">确认简历信息</div>
      </div>
      <button type="button" class="rs-reupload-btn" data-act="reupload">重新上传</button>
    </div>
    <input type="file" id="rs-resume-file" accept=".docx,.pdf,.txt,.md,.markdown,.html,.htm,.jpg,.jpeg,.png,.webp,.bmp" hidden>
    <div id="rs-msg" class="cc-sub rs-msg" role="status" aria-live="polite"></div>
    <div class="rs-panel">
      <div class="rs-panel-hd">
        <span class="rs-panel-title">基本信息</span>
        <span class="rs-hint">识别结果可修改</span>
      </div>
      <div class="rs-field-row">
        <label class="rs-k" for="rs-major">专业 <em>*</em></label>
        <div class="rs-v">
          <input class="rs-input" id="rs-major" type="text" maxlength="40" value="${esc(id.major || '')}" placeholder="比如：材料科学与工程" required>
          ${resumeSourceTag(f.major)}
        </div>
      </div>
      <div class="rs-field-row">
        <label class="rs-k" for="rs-degree">学历</label>
        <div class="rs-v">
          <select class="rs-input" id="rs-degree">${degOpts}</select>
          ${resumeSourceTag(f.degree)}
        </div>
      </div>
      <div class="rs-field-row">
        <label class="rs-k" for="rs-school">学校</label>
        <div class="rs-v">
          <input class="rs-input" id="rs-school" type="text" maxlength="60" value="${esc(id.school || '')}" placeholder="">
          ${resumeSourceTag(f.school)}
        </div>
      </div>
      <div class="rs-field-row">
        <label class="rs-k" for="rs-grade">年级</label>
        <div class="rs-v">
          <select class="rs-input" id="rs-grade">${gradeOpts}</select>
          ${resumeSourceTag(f.grade)}
        </div>
      </div>
      <div class="rs-error" id="rs-err" role="alert" hidden>请先填专业。</div>
      <details class="rs-more">
        <summary>其他识别信息（姓名 / 毕业时间 / 联系方式）</summary>
        <div class="grid g2 rs-more-grid">
          <div class="f"><label>姓名</label><input data-rs="name" type="text" maxlength="20" value="${esc(id.name || '')}"></div>
          <div class="f"><label>毕业时间</label><input data-rs="graduation" type="text" maxlength="30" value="${esc(id.graduation || '')}"></div>
          <div class="f"><label>手机</label><input data-rs="phone" type="text" maxlength="20" value="${esc(id.phone || '')}"></div>
          <div class="f"><label>邮箱</label><input data-rs="email" type="text" maxlength="60" value="${esc(id.email || '')}"></div>
        </div>
      </details>
    </div>
    <div class="rs-panel">
      <div class="rs-panel-hd"><span class="rs-panel-title">意向岗位</span><span class="rs-hint">选填</span></div>
      <div class="rs-jobs-wrap">
        <input class="rs-input rs-jobs-input" id="rs-jobs" type="text" maxlength="200" value="${esc(jobs.join('、'))}" placeholder="例如 工艺工程师、研发管培生">
        <button type="button" class="rs-explore-btn" id="rs-explore" ${jobs.length ? '' : 'hidden'}>再看看适合我的岗位 ›</button>
      </div>
      <div class="rs-jobs-hint" id="rs-jobs-hint">${jobs.length ? '' : '不填则按专业和经历推荐'}</div>
    </div>
    <details class="rs-panel rs-exp" id="rs-exp-details" ${(expNow.internships.length + expNow.competitions.length + expNow.papers.length) ? 'open' : ''}>
      <summary class="rs-exp-summary">
        <span class="rs-panel-title">相关经历</span>
        <span class="rs-exp-count" id="rs-exp-count">${esc(expCountsText(expNow))}</span>
        <span class="rs-chevron" aria-hidden="true">›</span>
      </summary>
      <div class="rs-exp-body" id="rs-exp-body">${expSectionsMarkup()}</div>
    </details>
    ${skills ? `<details class="rs-more"><summary>能力关键词（仅按自述计，未核实）</summary><div class="chips rs-skills">${skills}</div></details>` : ''}
    ${warn}
    <label class="check slim rs-llm"><input type="checkbox" id="rs-use-llm" ${state.resumeLLM ? 'checked' : ''}>
      <span>允许云端识别简历</span></label>
    <div class="rs-pref-panel">
      <div class="rs-panel-title">补充求职偏好</div>
      <div class="rs-pref-row"><span>岗位接受范围</span><span class="rs-pref-val">下一步确认</span></div>
      <div class="rs-pref-row"><span>求职偏好与排序</span><span class="rs-pref-val">接下来填写</span></div>
      <div class="rs-pref-row"><span>硬性要求</span><span class="rs-pref-val">接下来填写</span></div>
    </div>
    <div class="rs-foot">
      <button type="button" class="btn btn-p rs-continue" data-act="ok">继续确认 <span aria-hidden="true">›</span></button>
    </div>
  </div>`;
  return makeCard(html, (root, done) => {
    const fileInput = root.querySelector('#rs-resume-file');
    const msg = root.querySelector('#rs-msg');
    const useLLM = root.querySelector('#rs-use-llm');
    const errEl = root.querySelector('#rs-err');
    const majorEl = root.querySelector('#rs-major');
    const jobsEl = root.querySelector('#rs-jobs');
    const exploreBtn = root.querySelector('#rs-explore');
    const expEditor = mountExpEditor(root, expNow, { emptyRow: true });
    const okBtn = root.querySelector('[data-act="ok"]');
    const reBtn = root.querySelector('[data-act="reupload"]');
    let busy = false;
    const jobsNow = () => parseIntendedJobsText(jobsEl ? jobsEl.value : '');
    const refreshJobsUi = () => {
      const n = jobsNow().length;
      if (exploreBtn) exploreBtn.hidden = n === 0;
      const hint = root.querySelector('#rs-jobs-hint');
      if (hint) {
        hint.textContent = n ? '' : '不填则按专业和经历推荐';
      }
    };
    if (jobsEl) jobsEl.oninput = refreshJobsUi;
    if (majorEl) majorEl.oninput = () => { if (errEl) errEl.hidden = true; };
    root.querySelectorAll('.rs-exp input, .rs-exp select').forEach(el => {
      el.addEventListener('input', () => {
        const cnt = root.querySelector('#rs-exp-count');
        if (cnt) cnt.textContent = expCountsText(collectExp(root));
      });
    });

    const applyEdits = () => {
      const major = String(majorEl.value || '').trim();
      if (!major) {
        if (errEl) errEl.hidden = false;
        shakeEl(root.querySelector('.rs-panel') || root.querySelector('.chat-card') || root);
        try { majorEl.focus(); } catch (e) {}
        return false;
      }
      const id = state.answers.identity;
      id.major = major;
      id.degree = String(root.querySelector('#rs-degree').value || '').trim();
      id.school = String(root.querySelector('#rs-school').value || '').trim();
      id.grade = String(root.querySelector('#rs-grade').value || '').trim();
      ['name', 'graduation', 'phone', 'email'].forEach(k => {
        const el = root.querySelector('[data-rs="' + k + '"]');
        if (el) id[k] = String(el.value || '').trim();
      });
      syncAnswers();
      if (!state.resume) state.resume = {};
      state.resume.fields = state.resume.fields || {};
      const mark = (k, v) => {
        const old = state.resume.fields[k] || {};
        const src = (old.source && old.source !== 'missing' && String(old.value || '') === v)
          ? old.source : (v ? 'manual_edit' : 'missing');
        state.resume.fields[k] = { value: v, source: src, evidence: src === 'manual_edit' ? '学生在确认页修改' : (old.evidence || '') };
      };
      ['major', 'degree', 'school', 'grade', 'name', 'graduation', 'phone', 'email']
        .forEach(k => mark(k, id[k] || ''));
      const parsedJobs = parseIntendedJobsText(jobsEl ? jobsEl.value : '');
      state.answers.intended_jobs = parsedJobs;
      state.resume.intended_jobs = parsedJobs.slice();
      const got = expEditor.collect();
      state.answers.internships = got.internships;
      state.answers.competitions = got.competitions;
      state.answers.papers = got.papers;
      state.answers.direction_interest = composeExpTextFromAnswers();
      state.resume.experiences = state.answers.internships
        .map(o => expLine(o, 'internships'))
        .concat(state.answers.competitions.map(o => '竞赛：' + expLine(o, 'competitions')))
        .concat(state.answers.papers.map(o => '论文：' + expLine(o, 'papers')))
        .filter(Boolean);
      return true;
    };

    okBtn.onclick = () => {
      if (busy) return;
      if (applyEdits()) done({ action: 'ok' });
    };
    if (exploreBtn) exploreBtn.onclick = () => {
      if (busy) return;
      if (applyEdits()) { state.exploreJobs = true; done({ action: 'explore' }); }
    };
    reBtn.onclick = () => { if (!busy) fileInput.click(); };
    fileInput.onchange = async () => {
      const file = fileInput.files && fileInput.files[0];
      if (!file) return;
      busy = true;
      okBtn.disabled = true; reBtn.disabled = true;
      if (exploreBtn) exploreBtn.disabled = true;
      const res = await uploadResumeFile(file, useLLM.checked, msg, { mergeOnly: false });
      busy = false;
      if (res && res.ok) {
        done({ action: 'reuploaded' });
      } else {
        okBtn.disabled = false; reBtn.disabled = false;
        if (exploreBtn) exploreBtn.disabled = false;
        fileInput.value = '';
      }
    };
  });
}

function applyResumeSkills() {
  if (!state.resume) return;
  const src = (state.resume.skills || []).filter(x => x && x.name).slice(0, 8);
  if (!src.length) return;
  const dir = state.answers.direction_interest;
  const code = (Q.major_directions.find(d => d.name === dir) || {}).code || 'MSE-BIGDATA';
  const specific = new Set(Q.job_specific_skills[code] || []);
  state.answers.skills = src.map(x => ({
    name: x.name,
    column: specific.has(x.name) ? 'job_specific' : 'transferable',
    self_rating: null,
    evidence_text: String(x.evidence || '').slice(0, 300),
    evidence_source: 'self_report',
    artifact_reference: '',
  }));
}

async function flagshipCard() {
  const exps = (state.resume && state.resume.experiences) || [];
  const items = exps.slice(0, 5).map((x, i) =>
    `<button type="button" class="pick" data-i="${i}"><b>${i + 1}.</b> ${esc(x.text)}</button>`).join('');
  const html = `<div class="chat-card">
    <div class="cc-title">哪段经历最想让我们看？</div>
    <div class="pick-list" id="pick-list">${items}</div>
    <div class="cc-actions">
      <button type="button" class="btn btn-p" data-act="pick" disabled>就这段</button>
      <button type="button" class="btn btn-g" data-act="skip">跳过</button>
    </div>
  </div>`;
  return makeCard(html, (root, done) => {
    let selected = -1;
    root.querySelectorAll('.pick').forEach(btn => {
      btn.onclick = () => {
        selected = +btn.dataset.i;
        root.querySelectorAll('.pick').forEach(b => b.classList.toggle('on', b === btn));
        root.querySelector('[data-act="pick"]').disabled = false;
      };
    });
    root.querySelector('[data-act="pick"]').onclick = () => done({ text: exps[selected] ? exps[selected].text : '' });
    root.querySelector('[data-act="skip"]').onclick = () => done({ text: '' });
  });
}

async function identityEditCard() {
  const id = state.answers.identity;
  const jobs = resumeIntendedJobs(state.resume);
  const jobsField = jobs.length
    ? `<div class="f" style="grid-column:1/-1"><label>意向岗位（顿号或逗号分开）</label><input data-intent="1" type="text" maxlength="200" value="${esc(jobs.join('、'))}"></div>`
    : '';
  const html = `<div class="chat-card">
    <div class="cc-title">改哪几项？</div>
    <div class="grid g2" style="margin-top:8px">
      <div class="f"><label>姓名</label><input data-k="name" type="text" maxlength="20" value="${esc(id.name)}"></div>
      <div class="f"><label>学校</label><input data-k="school" type="text" maxlength="60" value="${esc(id.school)}"></div>
      <div class="f"><label>专业 <span style="color:#b91c1c">*</span></label><input data-k="major" type="text" maxlength="40" value="${esc(id.major)}" required></div>
      <div class="f"><label>学历</label><select data-k="degree"><option value="">未填</option>${Q.fair.degrees.map(d => `<option ${id.degree === d ? 'selected' : ''}>${esc(d)}</option>`).join('')}</select></div>
      <div class="f"><label>年级</label><select data-k="grade"><option value="">未填</option>${['研一', '研二', '研三', '大四', '大三', '大二', '大一'].map(d => `<option ${id.grade === d ? 'selected' : ''}>${esc(d)}</option>`).join('')}</select></div>
      <div class="f"><label>毕业时间</label><input data-k="graduation" type="text" maxlength="30" value="${esc(id.graduation)}"></div>
      <div class="f"><label>手机</label><input data-k="phone" type="text" maxlength="20" value="${esc(id.phone)}"></div>
      <div class="f"><label>邮箱</label><input data-k="email" type="text" maxlength="60" value="${esc(id.email)}"></div>
      ${jobsField}
    </div>
    <div class="cc-actions"><button type="button" class="btn btn-p" data-act="save">保存</button></div>
  </div>`;
  return makeCard(html, (root, done) => {
    root.querySelector('[data-act="save"]').onclick = () => {
      root.querySelectorAll('[data-k]').forEach(el => { state.answers.identity[el.dataset.k] = el.value.trim(); });
      if (!state.answers.identity.major) {   // 专业必填：清空了就拦住，不落一个空专业给后段
        const mi = root.querySelector('[data-k="major"]');
        shakeEl(root.querySelector('.chat-card') || root);
        try { mi.style.borderColor = '#b91c1c'; mi.focus(); } catch (e) {}
        return;
      }
      const intentEl = root.querySelector('[data-intent]');
      if (intentEl) {
        const parsed = parseIntendedJobsText(intentEl.value);
        state.answers.intended_jobs = parsed;
        if (state.resume) state.resume.intended_jobs = parsed;
      }
      syncAnswers();
      done('saved');
    };
  });
}

/* 「城市条件（一线 / 新一线 / 省会 / 其他）」→「城市条件」：
   括号里是给第一次看的人解释 chip 的口径，滑块行与回显都不该再来一遍。 */
function shortDim(label) {
  return String(label || '').replace(/（.*?）/g, '').trim();
}

function equalWeights(dims) {
  const out = {};
  if (!dims.length) return out;
  const base = Math.floor(100 / dims.length);
  let rem = 100 - base * dims.length;
  dims.forEach((d, i) => { out[d] = base + (i < rem ? 1 : 0); });
  return out;
}

function normalizeWeights(weights) {
  const keys = Object.keys(weights).filter(k => weights[k] > 0);
  const full = { salary: 0, stability: 0, growth: 0, autonomy: 0, impact: 0, balance: 0 };
  const total = keys.reduce((a, k) => a + weights[k], 0);
  if (!total) return full;
  const scaled = {};
  keys.forEach(k => { scaled[k] = weights[k] * 100 / total; full[k] = Math.floor(scaled[k]); });
  let rem = 100 - keys.reduce((a, k) => a + full[k], 0);
  keys.slice().sort((a, b) => (scaled[b] - full[b]) - (scaled[a] - full[a]))
      .slice(0, rem).forEach(k => { full[k] += 1; });
  return full;
}

/* 可选：偏好权重 + 企业类型 + 家乡城市（离家近） */
function preferencesCardStep() {
  return {
    id: 'preferences',
    kind: 'card',
    ask: '你最看重什么？勾选后自动分配权重。',
    render() {
      const dims = (Q.value_dimensions || []).map(([key, label]) => ({ key, label }));
      const dimChips = dims.map(d => `<button type="button" class="chip" data-dim="${esc(d.key)}">${esc(d.label)}</button>`).join('');
      const html = `<div class="chat-card" id="pref-card">
        <div class="chips" id="pref-dims">${dimChips}</div>
        <div id="pref-weights" class="pref-weights"></div>
        <div class="f" id="pref-home-wrap" style="display:none;margin-top:10px">
          <label>家乡 / 家庭所在城市</label>
          <input id="pref-home" type="text" maxlength="20" placeholder="比如：苏州">
        </div>
        <div class="cc-sub" id="pref-tip" style="display:none"></div>
        <div class="cc-actions">
          <button type="button" class="btn btn-p" data-act="save">保存并继续</button>
        </div>
      </div>`;
      const el = appendMsg('bot', html, 'wide');
      const root = el.querySelector('.bubble');
      state.awaiting = { step: null, botEls: [el], resolve: () => {} };
      state.awaitingEls = (state.awaitingEls || []).concat([el]);
      const selected = [];
      let weights = {};
      const weightBox = root.querySelector('#pref-weights');

      const renderWeights = () => {
        if (!selected.length) { weightBox.innerHTML = ''; return; }
        const total = Object.values(weights).reduce((a, b) => a + b, 0);
        weightBox.innerHTML = selected.map(k => {
          const d = dims.find(x => x.key === k);
          return `<div class="pref-row"><span class="pref-label" title="${esc(d ? d.label : k)}">${esc(d ? shortDim(d.label) : k)}</span>
            <input type="range" min="0" max="100" step="5" value="${weights[k]}" data-w="${esc(k)}">
            <span class="pref-val" data-v="${esc(k)}">${weights[k]}</span></div>`;
        }).join('') + `<div class="pref-sum">合计 <b id="pref-total">${total}</b> / 100</div>`;
        weightBox.querySelectorAll('input[type=range]').forEach(sl => {
          sl.oninput = () => {
            weights[sl.dataset.w] = +sl.value;
            const val = weightBox.querySelector(`[data-v="${sl.dataset.w}"]`);
            if (val) val.textContent = sl.value;
            const t = weightBox.querySelector('#pref-total');
            if (t) t.textContent = Object.values(weights).reduce((a, b) => a + b, 0);
          };
        });
      };

      /* 家乡只服务「离家近」这一个维度：没勾这个维度就不出现，勾上才展开。
         原来一直显示，学生以为必填；而它只进 home 维度（权重 0 时填了也不参与排序）。 */
      const homeWrap = root.querySelector('#pref-home-wrap');
      const homeInput = root.querySelector('#pref-home');
      const syncHome = () => {
        const on = selected.indexOf('home') >= 0;
        homeWrap.style.display = on ? '' : 'none';
        if (on) { try { homeInput.focus({ preventScroll: true }); } catch (e) {} }
      };

      root.querySelectorAll('#pref-dims .chip').forEach(btn => {
        btn.onclick = () => {
          const k = btn.dataset.dim;
          const at = selected.indexOf(k);
          if (at >= 0) { selected.splice(at, 1); btn.classList.remove('on'); }
          else {
            // v11：取消「最多 3 项」上限，五个关注点可以全选。
            selected.push(k); btn.classList.add('on');
          }
          weights = equalWeights(selected);
          renderWeights();
          syncHome();
        };
      });

      return new Promise(resolve => {
        /* 提示位默认隐藏：正常填写时卡片不出现任何「可不填」类说明，
           只有真出问题时才说一句话。 */
        const sayTip = msg => {
          const tip = root.querySelector('#pref-tip');
          if (!tip) return;
          tip.textContent = msg;
          tip.style.display = '';
        };
        root.querySelector('[data-act="save"]').onclick = () => {
          if (!selected.length) sayTip('没选也行——按默认权重匹配。');
          const res = {
            values: normalizeWeights(weights),
            /* 没勾「离家近」就不交家乡：免得画像里留一个不参与排序的城市，
               报告里却显示「家乡城市 XXX（离家近参考）」。 */
            home_city: selected.indexOf('home') >= 0
              ? String(homeInput.value || '').trim().slice(0, 20) : '',
          };
          if (selected.indexOf('home') >= 0 && !res.home_city) {
            sayTip('没填城市，这一项按 0 分算，其余照常排序。');
          }
          state.awaiting = null;
          el.classList.add('resolved');
          root.querySelectorAll('button,input').forEach(x => { try { x.disabled = true; } catch (e) {} });
          resolve(res);
        };
      });
    },
    summary(res) {
      if (!res || res.skipped) return '跳过偏好';
      const labels = Object.fromEntries((Q.value_dimensions || []).map(([k, l]) => [k, shortDim(l)]));
      const picked = Object.entries(res.values || {}).filter(([, v]) => v > 0).sort((a, b) => b[1] - a[1]);
      return picked.length ? picked.map(([k, v]) => `${labels[k] || k} ${v}`).join(' · ') : '按默认权重';
    },
    apply(res) {
      if (!res || res.skipped) return;
      state.answers.values = res.values;
      state.answers.fair.target_company_types = [];
      state.answers.fair.home_city = res.home_city || '';
    },
    reset() {
      state.answers.values = { salary: 0, stability: 0, growth: 0, autonomy: 0, impact: 0, balance: 0 };
      state.answers.fair.target_company_types = [];
      state.answers.fair.home_city = '';
    },
  };
}

function consentCardStep() {
  return {
    id: 'consent',
    kind: 'card',
    ask: '最后确认一下，我就生成画像。',
    async render() {
      const html = `<div class="chat-card">
        <label class="check"><input type="checkbox" id="c-save" checked>
          <span>保存画像供匹配使用</span></label>
        <div class="cc-actions"><button type="button" class="btn btn-p" data-act="gen">生成画像</button></div>
      </div>`;
      const el = appendMsg('bot', html, 'wide');
      const root = el.querySelector('.bubble');
      state.awaiting = { step: null, botEls: [el], resolve: () => {} };
      state.awaitingEls = (state.awaitingEls || []).concat([el]);
      return new Promise(resolve => {
        root.querySelector('[data-act="gen"]').onclick = () => {
          const save = root.querySelector('#c-save').checked;
          state.awaiting = null;
          el.classList.add('resolved');
          root.querySelectorAll('button,input').forEach(x => { try { x.disabled = true; } catch (e) {} });
          resolve({ save });
        };
      });
    },
    summary() { return '确认生成'; },
    apply(res) { state.save = res.save !== false; },
    reset() {},
  };
}

/* 手填入口：只问专业、经历和教培接受度，勾完直接进既有推荐流程。
   不新增字段、不另写一套答案；写入的仍是 identity / internships / competitions /
   papers / direction_interest / accept_no_major。 */
function profileBuilderStep() {
  return {
    id: 'profile-builder',
    kind: 'card',
    ask: '',
    render() {
      const a = state.answers;
      const id = a.identity || {};
      const grades = ['研一', '研二', '研三', '大四', '大三', '大二', '大一'];
      const hasSchool = !!(id.school || id.grade);
      const acceptVal = a.accept_no_major === true ? '愿意考虑'
        : a.accept_no_major === false ? '不考虑' : '';
      const html = `<div class="chat-card pb-card" id="profile-builder-card">
        <div class="pb-head">
          <div class="pb-title">从专业找方向</div>
          <button type="button" class="pb-switch" data-act="use-resume">改用简历</button>
        </div>
        <input type="file" id="pb-resume-file" accept=".docx,.pdf,.txt,.md,.markdown,.html,.htm,.jpg,.jpeg,.png,.webp,.bmp" hidden>
        <div id="pb-msg" class="cc-sub pb-msg" role="status" aria-live="polite"></div>
        <div class="pb-panel">
          <div class="pb-row-head">
            <label class="pb-label" for="pb-major">专业 <em>*</em></label>
            <button type="button" class="pb-toggle" data-act="toggle-school" aria-expanded="${hasSchool ? 'true' : 'false'}">学校、年级 <span aria-hidden="true">${hasSchool ? '▴' : '▾'}</span></button>
          </div>
          <input class="pb-input" id="pb-major" type="text" maxlength="40" value="${esc(id.major || '')}" placeholder="比如：化学" required autocomplete="off">
          <div class="pb-school-row" id="pb-school-row" ${hasSchool ? '' : 'hidden'}>
            <div class="f"><label for="pb-school">学校</label>
              <input class="pb-input" id="pb-school" type="text" maxlength="60" value="${esc(id.school || '')}" placeholder=""></div>
            <div class="f"><label for="pb-grade">年级</label>
              <select class="pb-input" id="pb-grade"><option value="">未填</option>${grades.map(g => `<option ${id.grade === g ? 'selected' : ''}>${esc(g)}</option>`).join('')}</select></div>
          </div>
          <div class="pb-err" id="pb-major-err" role="alert" hidden>请先填专业。</div>
        </div>
        <div class="pb-panel">
          <div class="pb-row-head">
            <span class="pb-label">相关经历</span>
            <span class="pb-optional">选填</span>
          </div>
          <div class="pb-exp" id="pb-exp">${expSectionsMarkup()}</div>
        </div>
        <div class="pb-panel pb-accept" id="pb-accept-panel">
          <div class="pb-label pb-accept-q">教培这类不限专业的企业，你愿意考虑吗？</div>
          <div class="pb-accept-btns" role="group" aria-label="不限专业企业接受度">
            <button type="button" class="pb-accept-btn ${acceptVal === '愿意考虑' ? 'on' : ''}" data-accept="愿意考虑" aria-pressed="${acceptVal === '愿意考虑'}">愿意考虑</button>
            <button type="button" class="pb-accept-btn ${acceptVal === '不考虑' ? 'on' : ''}" data-accept="不考虑" aria-pressed="${acceptVal === '不考虑'}"><span class="pb-check" aria-hidden="true">${acceptVal === '不考虑' ? '✓' : ''}</span>不考虑</button>
          </div>
          <div class="pb-err" id="pb-accept-err" role="alert" hidden>请选择「愿意考虑」或「不考虑」。</div>
        </div>
        <label class="check slim pb-llm"><input type="checkbox" id="pb-use-llm">
          <span>允许云端识别简历</span></label>
        <div class="pb-foot">
          <button type="button" class="btn btn-p pb-submit" data-act="submit">看看适合我的岗位 <span aria-hidden="true">›</span></button>
        </div>
      </div>`;
      return makeCard(html, (root, done) => {
        const majorEl = root.querySelector('#pb-major');
        const schoolEl = root.querySelector('#pb-school');
        const gradeEl = root.querySelector('#pb-grade');
        const schoolRow = root.querySelector('#pb-school-row');
        const toggleBtn = root.querySelector('[data-act="toggle-school"]');
        const majorErr = root.querySelector('#pb-major-err');
        const acceptErr = root.querySelector('#pb-accept-err');
        const fileInput = root.querySelector('#pb-resume-file');
        const useLLM = root.querySelector('#pb-use-llm');
        const msg = root.querySelector('#pb-msg');
        const submitBtn = root.querySelector('[data-act="submit"]');
        const resumeBtn = root.querySelector('[data-act="use-resume"]');
        const expEditor = mountExpEditor(root.querySelector('#pb-exp'), a, { emptyRow: true });
        let acceptValLocal = acceptVal;
        let busy = false;
        const syncAccept = () => {
          root.querySelectorAll('.pb-accept-btn').forEach(btn => {
            const on = btn.dataset.accept === acceptValLocal;
            btn.classList.toggle('on', on);
            btn.setAttribute('aria-pressed', on ? 'true' : 'false');
            const ck = btn.querySelector('.pb-check');
            if (ck) ck.textContent = on ? '✓' : '';
          });
        };
        root.querySelectorAll('.pb-accept-btn').forEach(btn => {
          btn.onclick = () => {
            acceptValLocal = btn.dataset.accept;
            if (acceptErr) acceptErr.hidden = true;
            root.querySelector('#pb-accept-panel').classList.remove('shake');
            syncAccept();
          };
        });
        toggleBtn.onclick = () => {
          const show = schoolRow.hidden;
          schoolRow.hidden = !show;
          toggleBtn.setAttribute('aria-expanded', show ? 'true' : 'false');
          toggleBtn.innerHTML = '学校、年级 <span aria-hidden="true">' + (show ? '▴' : '▾') + '</span>';
          if (show) { try { (id.school || id.grade ? schoolEl : majorEl).focus({ preventScroll: true }); } catch (e) {} }
        };
        if (majorEl) majorEl.oninput = () => { if (majorErr) majorErr.hidden = true; };
        resumeBtn.onclick = () => { if (!busy) fileInput.click(); };
        fileInput.onchange = async () => {
          const file = fileInput.files && fileInput.files[0];
          if (!file) return;
          busy = true;
          submitBtn.disabled = true; resumeBtn.disabled = true;
          if (msg) msg.innerHTML = '<span class="spin"></span> 正在解析简历…';
          const res = await uploadResumeFile(file, useLLM.checked, msg, { mergeOnly: true });
          busy = false;
          submitBtn.disabled = false; resumeBtn.disabled = false;
          if (res && res.ok) {
            const idNow = state.answers.identity || {};
            if (!majorEl.value.trim() && idNow.major) majorEl.value = idNow.major;
            if (!schoolEl.value.trim() && idNow.school) schoolEl.value = idNow.school;
            if (!gradeEl.value && idNow.grade) gradeEl.value = idNow.grade;
            if (msg) msg.innerHTML = note('ok', '已解析简历，识别到的内容已填入；你已填的内容保持不变，可继续修改。');
            fileInput.value = '';
          } else {
            if (msg) msg.innerHTML = note('bad', '简历未解析，已填内容仍保留；可重试、重新选文件，或直接填专业继续。');
            fileInput.value = '';
          }
        };
        submitBtn.onclick = () => {
          if (busy) return;
          const major = String(majorEl.value || '').trim();
          if (!major) {
            if (majorErr) majorErr.hidden = false;
            shakeEl(majorEl.closest('.pb-panel') || root.querySelector('.pb-card') || root);
            try { majorEl.focus(); } catch (e) {}
            return;
          }
          if (!acceptValLocal) {
            if (acceptErr) acceptErr.hidden = false;
            shakeEl(root.querySelector('#pb-accept-panel'));
            return;
          }
          const got = expEditor.collect();
          const value = {
            major,
            school: String(schoolEl.value || '').trim(),
            grade: String(gradeEl.value || '').trim(),
            accept_no_major: acceptValLocal === '愿意考虑',
            internships: got.internships,
            competitions: got.competitions,
            papers: got.papers,
          };
          value.direction_interest = composeExpTextFromAnswers(value);
          done({ value });
        };
      });
    },
    summary() { return ''; },
    apply(res) {
      if (!res || !res.value) return;
      const v = res.value;
      const id = state.answers.identity;
      id.major = v.major || '';
      id.school = v.school || '';
      id.grade = v.grade || '';
      state.answers.internships = v.internships || [];
      state.answers.competitions = v.competitions || [];
      state.answers.papers = v.papers || [];
      state.answers.direction_interest = v.direction_interest || '';
      state.answers.accept_no_major = v.accept_no_major === true;
      syncAnswers();
    },
    reset() {
      const a = state.answers;
      a.identity.major = '';
      a.identity.school = '';
      a.identity.grade = '';
      a.internships = []; a.competitions = []; a.papers = [];
      a.direction_interest = '';
      delete a.accept_no_major;
      syncAnswers();
    },
  };
}

/* ---------------- 流程 ---------------- */

function hardFilterStep() {
  return fairStep('hard_filter', '有硬性要求吗？比如「只要南京」。', {
    allowCustom: true,
    optional: true,
    placeholder: '例如：只要南京 / 只看互联网 / 不要外企',
    after(value, a) {
      const v = String(value || '').trim();
      a.hard_filter = /^(没有|无|不设限|暂无|随便|都行)$/.test(v) ? '' : v;
    },
    reset(a) { a.hard_filter = ''; },
  });
}
function noMajorAcceptStep() {
  return fairStep('no_major_accept', '教培这类不限专业的企业，你愿意考虑吗？', {
    options: ['愿意考虑', '不考虑'],
    alias: { 愿意: '愿意考虑', 可以: '愿意考虑', 接受: '愿意考虑', 考虑: '愿意考虑',
             不: '不考虑', 不要: '不考虑', 拒绝: '不考虑', 不接受: '不考虑' },
    after(value, a) { a.accept_no_major = (value === '愿意考虑'); },
    reset(a) { a.accept_no_major = false; },
  });
}

/* ---------------- 经历：实习 / 竞赛 / 论文（表格式填写） ---------------- */

/* 为什么从「一句话自由填」改成表格（2026-11-29）：
   原来六个字段挤在一行里（「宁德时代（动力电池）研发实习 / 美赛 Finalist / 本科论文《…》」），
   学生基本只写第一段，时长和岗位直接丢；后端还得把这句再拆回三类，拆不动就全当实习。
   现在三段分开、每段固定列，填几段加几行，整行空着就自动丢掉。

   提交时同时做两件事：
     1) 拼一句 direction_interest —— shim / 报告 / 匹配端都在读这个字段，格式保持不变；
     2) 存结构化数组 internships / competitions / papers —— 岗位推荐按三类分别喂模型
        （job_recommend 的 v14 口径本来就是三类分开算，混成一个 experiences 模型只看得到实习）。 */

/* 每个格子只问「能改变匹配结论」的东西，并按作用排优先级（2026-11-29 用户口径：
   不是随意要数据，先判断这条信息值不值得占一格）：
     ① 定岗位线：实习的「岗位」、竞赛的「作品/赛题内容」、论文的「题目」
        —— 决定推什么岗，最值钱；
     ② 定行业/领域：实习企业括号里的主营业务、期刊/会议、赛事名称
        —— 决定跨行业复检怎么判，次值钱；
     ③ 定可信度：赛事等级、奖项、作者位次
        —— 只影响这段经历的含金量，不改岗位线。
   时间类字段全部不收集：同一条岗位线不会因为 2024 还是 2025 就变对口，简历上也有
   起止日期，现场还会问；放进问卷只会挤占注意力。实习时长同理——它是「深度」的
   弱代理，前后端都没有一处读它，属于典型的占了格子不产信息。 */

/* 列宽在 fair.css 里按 [data-sec] 给（`.exp-sec[data-sec="..."] .exp-row`），不在这里配：
   早先每列还带一个 `w: '1.2fr'`，从来没有代码读它，纯粹让人以为改它就能调宽。 */
const EXP_SECTIONS = [
  { key: 'internships', name: '实习', unit: '一段实习',
    cols: [{ k: 'post', label: '实习岗位', ph: '研发实习 / 供应链计划' },
           { k: 'company', label: '实习企业（含行业）', ph: '宁德时代（动力电池）' },
           { k: 'work', label: '做了什么', ph: '三元正极配方优化' }] },
  { key: 'competitions', name: '竞赛', unit: '一项竞赛',
    cols: [{ k: 'name', label: '赛事名称', ph: '美国大学生数学建模竞赛' },
           { k: 'work', label: '作品 / 赛题内容', ph: '仓储选址与库存优化' },
           { k: 'level', label: '赛事等级', type: 'select',
             options: ['国际级', '国家级', '省级', '校级'] },
           { k: 'award', label: '奖项', ph: 'Finalist / 省一' }] },
  { key: 'papers', name: '论文', unit: '一篇论文',
    cols: [{ k: 'title', label: '论文题目', ph: '锂电正极材料的界面改性' },
           { k: 'venue', label: '期刊 / 会议', ph: 'Journal of Power Sources' },
           { k: 'author', label: '作者位次', ph: '第一作者' }] },
];

/* 一行 → 一句话，顺序按「下游怎么读」排：
   实习「企业 · 岗位 · 做法」—— 岗位要在前半句，_FUNC_TITLE 是按关键词命中定岗的；
   竞赛「名称（等级） · 赛题内容 · 奖项」—— 先认赛事，再认练了什么；
   论文「《题目》 · 期刊 · 位次」。 */
function expLine(o, key) {
  o = o || {};
  if (key === 'competitions') {
    const head = o.name ? o.name + (o.level ? '（' + o.level + '）' : '') : '';
    return [head, o.work, o.award].filter(Boolean).join(' · ');
  }
  if (key === 'papers') {
    const t = o.title ? (/^《/.test(o.title) ? o.title : '《' + o.title + '》') : '';
    return [t, o.venue, o.author].filter(Boolean).join(' · ');
  }
  return [o.company, o.post, o.work].filter(Boolean).join(' · ');
}

function collectExp(root) {
  const out = { internships: [], competitions: [], papers: [] };
  EXP_SECTIONS.forEach(sec => {
    root.querySelectorAll('.exp-sec[data-sec="' + sec.key + '"] .exp-row').forEach(row => {
      const o = {};
      sec.cols.forEach(c => {
        const el = row.querySelector('[data-k="' + c.k + '"]');
        const v = el ? String(el.value || '').trim() : '';
        if (v) o[c.k] = v.slice(0, 80);
      });
      if (Object.keys(o).length) out[sec.key].push(o);   // 整行空着 = 没填，不产生空记录
    });
  });
  return out;
}

function experienceCardStep() {
  return {
    id: 'internship',
    kind: 'card',
    ask: '做过哪些实习、竞赛、论文？',
    render() {
      const secs = EXP_SECTIONS.map(sec => `<div class="exp-sec" data-sec="${sec.key}">
          <div class="exp-hd">${esc(sec.name)}</div>
          <div class="exp-head">${sec.cols.map(c => `<span>${esc(c.label)}</span>`).join('')}</div>
          <div class="exp-rows"></div>
          <button type="button" class="exp-add" data-add="${sec.key}">＋ 添加${esc(sec.unit)}</button>
        </div>`).join('');
      const html = `<div class="chat-card" id="exp-card">
        <div class="cc-sub" style="margin-bottom:11px"><span class="tag unk tiny">选填</span></div>
        ${secs}
        <div class="cc-actions">
          <button type="button" class="btn btn-p" data-act="save">保存并继续</button>
          <button type="button" class="btn btn-g" data-act="skip">都没有，跳过</button>
        </div>
      </div>`;
      const el = appendMsg('bot', html, 'wide');
      const root = el.querySelector('.bubble');
      state.awaiting = { step: null, botEls: [el], resolve: () => {} };
      state.awaitingEls = (state.awaitingEls || []).concat([el]);

      /* 每类至少留一行：删到只剩一行就把 × 禁掉。整块跳过由下面的「都没有，跳过」承担，
         这里再让区块空掉只会剩一个孤零零的「添加」按钮，看不出该填什么。 */
      const syncDel = box => {
        const rows = box.querySelectorAll('.exp-row');
        const onlyOne = rows.length <= 1;
        rows.forEach(r => {
          const b = r.querySelector('.exp-del');
          if (!b) return;
          b.disabled = onlyOne;
          b.title = onlyOne ? '每类至少留一行，不填可直接留空' : '删掉这一行';
          b.setAttribute('aria-label', b.title);
        });
      };

      const addRow = key => {
        const sec = EXP_SECTIONS.find(s => s.key === key);
        const box = root.querySelector('.exp-sec[data-sec="' + key + '"] .exp-rows');
        const row = document.createElement('div');
        row.className = 'exp-row';
        row.innerHTML = sec.cols.map(c => {
          if (c.type === 'select') {
            // 首项给「未选」而不是栏名：栏名已在表头出现，重复一遍会让人以为它是选项。
            return `<select data-k="${c.k}" aria-label="${esc(c.label)}"><option value="">未选</option>`
              + c.options.map(o => `<option>${esc(o)}</option>`).join('') + '</select>';
          }
          return `<input type="text" data-k="${c.k}" maxlength="80" placeholder="如：${esc(c.ph)}" aria-label="${esc(c.label)}">`;
        }).join('') + '<button type="button" class="exp-del" title="删掉这一行" aria-label="删掉这一行">×</button>';
        row.querySelector('.exp-del').onclick = () => { row.remove(); syncDel(box); };
        box.appendChild(row);
        syncDel(box);
        const first = row.querySelector('input,select');
        if (first) { try { first.focus({ preventScroll: true }); } catch (e) {} }
        scrollBottom();
      };
      EXP_SECTIONS.forEach(s => addRow(s.key));      // 每段先摆一行空行，学生看得见该填什么
      root.querySelectorAll('.exp-add').forEach(b => { b.onclick = () => addRow(b.dataset.add); });

      return new Promise(resolve => {
        const finish = skipped => {
          const got = skipped ? { internships: [], competitions: [], papers: [] } : collectExp(root);
          const text = EXP_SECTIONS
            .map(s => got[s.key].map(o => expLine(o, s.key)).filter(Boolean).join('；'))
            .filter(Boolean).join('；');
          state.awaiting = null;
          el.classList.add('resolved');
          root.querySelectorAll('button,input,select').forEach(x => { try { x.disabled = true; } catch (e) {} });
          resolve(Object.assign({ value: text, label: text, skipped: !!skipped }, got));
        };
        root.querySelector('[data-act="save"]').onclick = () => finish(false);
        root.querySelector('[data-act="skip"]').onclick = () => finish(true);
      });
    },
    summary(res) {
      if (!res || res.skipped) return '跳过经历';
      const n = (res.internships || []).length, m = (res.competitions || []).length,
            p = (res.papers || []).length;
      if (!n && !m && !p) return '没有实习 / 竞赛 / 论文';
      const parts = [n ? '实习 ' + n + ' 段' : '', m ? '竞赛 ' + m + ' 项' : '', p ? '论文 ' + p + ' 篇' : '']
        .filter(Boolean);
      return parts.join(' · ');
    },
    apply(res) {
      const a = state.answers;
      a.direction_interest = res.skipped ? '' : (res.value || '');
      a.internships = res.internships || [];
      a.competitions = res.competitions || [];
      a.papers = res.papers || [];
    },
    reset() {
      const a = state.answers;
      a.direction_interest = '';
      a.internships = []; a.competitions = []; a.papers = [];
    },
  };
}

function fairSteps() {
  return [experienceCardStep()];
}

function buildFlow(mode) {
  if (mode) state.flowMode = mode;
  if (!state.flowMode) state.flowMode = 'resume';
  const flow = [];
  if (state.flowMode === 'builder') {
    /* 手填入口自带专业、经历、教培接受度，不再重复问同一组问题。 */
    flow.push(profileBuilderStep());
  } else {
    const _idNow = state.answers.identity || {};
    if (!state.resume) {
      flow.push(identityFieldsStep());
    } else if (!String(_idNow.major || '').trim()) {
      flow.push(identityFieldsStep({
        ask: '简历里没抽到专业，补一下（必填）。',
      }));
    }
    if (state.flowMode === 'guided') {
      /* v15：简历已抽到经历时跳过「实习/竞赛/论文」追问，直接用简历里的。 */
      const _resumeExpN = (function(){ const r = state.resume || {};
        return ((r.experiences || []).length + (r.competitions || []).length
          + (r.papers || []).length) || (((r.extraction || {}).experiences) || []).length;
      })();
      fairSteps().forEach(step => { if (step.id === 'internship' && _resumeExpN > 0) return; flow.push(step); });
    }
    /* v13：先问完经历和教培接受度，再让大模型据此推荐岗位 */
    flow.push(noMajorAcceptStep());
  }
  const _resumeJobs = resumeIntendedJobs(state.resume);
  if (_resumeJobs.length) {
    state.answers.intended_jobs = _resumeJobs.slice();
    if (state.exploreJobs || state.flowMode === 'builder') flow.push(jobRecommendStep());
  } else {
    flow.push(jobRecommendStep());
  }
  flow.push(preferencesCardStep());
  /* v11：只追问用户选中的关注点；guard 在运行时读取偏好卡结果 */
  const _prefPicked = k => (((state.answers.values || {})[k] || 0) > 0);
  const _rankIfPicked = (s, k) => Object.assign(s, { guard: () => _prefPicked(k) });
  flow.push(_rankIfPicked(cityRankStep(), 'city'));
  flow.push(_rankIfPicked(companyTypeRankStep(), 'company_type'));
  flow.push(_rankIfPicked(industryRankStep(), 'industry'));
  /* v12：硬约束（自由填空）排在排序追问之后；教培接受度已提前到岗位推荐之前 */
  flow.push(hardFilterStep());
  flow.push(consentCardStep());
  return flow;
}

function updateProgress() {
  const total = state.flow.length;
  const done = Math.min(Math.max(state.stepIdx, 0), total);
  // 条件步骤可能跳过，显示流程进度，避免把跳过的题算作已答。
  $('progress').textContent = total ? `进度 ${done} / ${total}` : '';
  const meter = $('collection-meter');
  if (meter) {
    meter.max = total || 1;
    meter.value = done;
    meter.hidden = !total;
  }
  $('btn-back').disabled = state.history.length === 0 || state.generated;
}

async function runFlow(from) {
  const runId = ++state.runId;
  for (let i = from; i < state.flow.length; i++) {
    if (runId !== state.runId) return;
    state.stepIdx = i;
    updateProgress();
    const step = state.flow[i];
    if (step.guard && !step.guard()) continue;  // v11：按所选关注点动态跳过
    try {
      const botEl = step.ask ? await say(step.ask) : null;
      if (runId !== state.runId) return;
      const botEls = botEl ? [botEl] : [];
      state.awaitingEls = botEls.slice();

      let res;
      if (step.kind === 'card') {
        res = await step.render();
        if (runId !== state.runId) return;
        state.awaitingEls.filter(el => el && el !== botEl).forEach(el => botEls.push(el));
      } else {
        res = await waitAnswer(step, botEls);
        if (runId !== state.runId) return;
      }

      const summary = step.summary ? step.summary(res) : (res && (res.label || res.value || '') || '');
      const userEl = summary ? appendMsg('user', esc(summary)) : null;
      step.apply(res);
      state.history.push({ idx: i, els: userEl ? [...botEls, userEl] : botEls.slice(), step });
      updateProgress();
      await sleep(100);
    } catch (e) {
      console.error(e);
      await say(note('bad', '这一步出了点问题，点「上一步」重试，或「重新开始」。'), { fast: true });
      return;
    }
  }
  if (runId !== state.runId) return;
  generateProfile();
}

/* ---------------- 上一步 / 重新开始 ---------------- */

function goBack() {
  if (state.generated || !state.history.length) return;
  const last = state.history.pop();
  const currentEls = state.awaitingEls.slice();
  state.runId++;
  state.awaiting = null;
  state.awaitingEls = [];
  state.generating = false;
  state.typingEl = null;
  $('chat').querySelectorAll('.bubble.typing').forEach(b => { const m = b.closest('.msg'); if (m) m.remove(); });
  disableComposer();
  $('composer').classList.remove('done');
  [...currentEls, ...last.els].forEach(el => el && el.remove());
  if (last.step.reset) last.step.reset();
  updateProgress();
  runFlow(last.idx);
}

/* ---------------- 生成与结果 ---------------- */

async function generateProfile() {
  syncAnswers();
  state.answers.fair.event_date = todayISO();
  /* 2026-12-04：现场关注项（薪酬 / 作息）在报告页顶部切换，按场次存在本地；
     提交画像时一并带上，下次进来还在。只用于报告突出显示与提问顺序，不进权重。 */
  try {
    let fid = '';
    try {
      /* 报告页按本地画像的 fair_id 存关注项；优先跟它对齐，
         页面内嵌的 active_fair_id 可能还是旧构建，只作回退。 */
      let local = null;
      try { local = JSON.parse(localStorage.getItem('fair_profile') || 'null'); } catch (e) {}
      fid = (local && local.fair_id) || (window.D && window.D.active_fair_id) || '';
    } catch (e) { fid = ''; }
    const saved = JSON.parse(localStorage.getItem('fair_field_priorities:' + fid) || '[]');
    if (Array.isArray(saved)) {
      state.answers.field_priorities = saved.filter(k => k === 'salary' || k === 'schedule');
    }
  } catch (e) { /* 读不到就不带，不影响提交 */ }
  applyResumeSkills();
  const runId = state.runId;
  const typing = appendTyping();
  state.typingEl = typing;
  state.generating = true;
  $('progress').textContent = '正在整理…';
  const clearTyping = () => {
    typing.remove();
    if (state.typingEl === typing) state.typingEl = null;
    state.generating = false;
  };
  let r;
  try {
    r = await api('/api/fair/profile', {
      method: 'POST',
      body: JSON.stringify({
        user_id: 'fair',
        event_id: (typeof fairEventId === 'function' ? fairEventId() : ''),
        answers: state.answers,
        resume: state.resume || {},
        consent: { store_locally: state.save, send_resume_to_model: !!(state.resume && state.resumeLLM) },
        save: state.save,
      }),
    });
  } catch (e) {
    clearTyping();
    if (runId !== state.runId) return;
    await say(note('bad', '生成失败：网络或服务异常。'), { fast: true });
    return;
  }
  clearTyping();
  if (runId !== state.runId) return;
  if (!r.ok) { await say(note('bad', esc(r.error || '生成失败')), { fast: true }); return; }
  showDoc(r.document, r.saved);
}

/* 生成完 / 沿用上次画像，都走这里收尾。抽出来是为了让「直接用上次那份」跳过问卷后
   还能拿到同样的结果卡和完成态。 */
function showDoc(doc, saved) {
  state.generated = true;
  $('composer').classList.add('done');
  state.lastDoc = doc;
  state.lastSaved = !!saved;
  if (saved) {
    state.currentProfDoc = doc;
    updateAccountButton(state.me, doc);
  }
  $('progress').textContent = '已完成';
  const meter = $('collection-meter');
  if (meter) {
    meter.value = meter.max;
    meter.hidden = false;
  }
  $('btn-back').disabled = true;
  disableComposer();
  $('hint').textContent = '画像已就绪';
  const el = appendMsg('bot', resultHTML(doc, saved), 'wide');
  el.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

/* ---------------- 登录用户：把上次填过的带回来 ---------------- */
/* doc.answers 就是当初 POST /api/fair/profile 的那份 state.answers，结构一致。
   用 blankAnswers() 打底再覆盖，避免老画像缺字段时后面读到 undefined。 */
function applyStoredProfile(doc) {
  if (!doc) return false;
  const base = blankAnswers();
  const a = doc.answers || {};
  state.answers = Object.assign(base, a);
  ['identity', 'fair', 'values', 'riasec'].forEach(function(k){
    if (a[k] && typeof a[k] === 'object') state.answers[k] = Object.assign(base[k] || {}, a[k]);
  });
  syncAnswers();
  state.resume = doc.resume || null;
  state.currentProfDoc = doc;
  return true;
}

let _eventsCache = null;
let _eventsPromise = null;
async function loadFairEvents(force) {
  if (!force && _eventsCache) return _eventsCache;
  if (!force && _eventsPromise) return _eventsPromise;
  _eventsPromise = (async function() {
    try {
      const resp = await fetch('/api/fair/events', { credentials: 'same-origin', cache: 'no-store' });
      if (!resp.ok) return null;
      const j = await resp.json();
      if (!j || !j.ok) return null;
      _eventsCache = { events: j.events || [], event_id: j.event_id || '' };
      state.events = _eventsCache.events;
      return _eventsCache;
    } catch (e) {
      return null;
    } finally {
      _eventsPromise = null;
    }
  })();
  return _eventsPromise;
}
function eventById(eid) {
  const arr = (state.events || []);
  for (let i = 0; i < arr.length; i++) {
    if (String(arr[i].event_id || '') === String(eid || '')) return arr[i];
  }
  return null;
}
function eventLabelOf(eid) {
  const ev = eventById(eid);
  if (!ev) return eid ? '当前场次' : '';
  return ev.name || ev.school || ev.event_id || '当前场次';
}
function eventSubLabelOf(ev) {
  if (!ev) return '';
  return [ev.held_on || '', ev.school || ''].filter(Boolean).join(' · ');
}
function fairGoMatch(eid) {
  const id = String(eid || state.eventId || (typeof fairEventId === 'function' ? fairEventId() : '') || '');
  let embedded = false;
  try { embedded = !!(window.parent && window.parent !== window); } catch (e) { embedded = true; }
  if (embedded) {
    try {
      window.parent.postMessage({ type: 'fair:open-tab', tab: 'match', event_id: id }, '*');
      return true;
    } catch (e) { /* 无法通知外层时退回同标签跳转 */ }
  }
  location.href = '/match.html' + (id ? ('?event_id=' + encodeURIComponent(id)) : '');
  return false;
}
function footprintFromMarks(items) {
  const arr = Array.isArray(items) ? items : [];
  const uniq = list => {
    const seen = new Set();
    const out = [];
    list.forEach(m => {
      const c = String((m && m.company) || '').trim();
      if (!c || seen.has(c)) return;
      seen.add(c); out.push(m);
    });
    return out;
  };
  const visited = arr.filter(m => m && m.mark === 'visited' && String(m.company || '').trim());
  const applied = arr.filter(m => m && m.mark === 'applied' && String(m.company || '').trim());
  const evs = new Set();
  visited.forEach(m => { const eid = String(m.event_id || '').trim(); if (eid) evs.add(eid); });
  return {
    events: evs.size,
    visited: uniq(visited).length,
    applied: uniq(applied).length,
    visitedList: uniq(visited),
    appliedList: uniq(applied),
  };
}
async function fetchMarks() {
  const resp = await fetch('/api/fair/marks', { credentials: 'same-origin', cache: 'no-store' });
  if (!resp.ok) throw new Error('HTTP ' + resp.status);
  const j = await resp.json();
  if (!j || !j.ok) throw new Error((j && j.error) || '记录加载失败');
  return j.items || [];
}
function renderFootprintStats(marks) {
  const fp = footprintFromMarks(marks);
  const set = (id, n) => { const el = document.getElementById(id); if (el) el.textContent = String(n); };
  set('fp-events', fp.events); set('fp-visited', fp.visited); set('fp-applied', fp.applied);
  const detail = document.getElementById('rc-footprint-detail');
  if (detail) {
    const line = (m, kind) => {
      const ev = eventById(m.event_id);
      const evName = ev ? (ev.name || ev.event_id) : (m.event_id || '');
      return `<div class="fp-item"><span class="fp-kind ${kind}">${kind === 'visited' ? '已去' : '已投递'}</span>`
        + `<span class="fp-company">${esc(m.company)}</span>`
        + `<span class="fp-event">${esc(evName)}</span></div>`;
    };
    const lines = fp.visitedList.map(m => line(m, 'visited'))
      .concat(fp.appliedList.map(m => line(m, 'applied')));
    detail.innerHTML = lines.length ? lines.join('') : '<div class="fp-empty">还没有逛展或投递记录。</div>';
  }
}

async function restoreCard(user, prof) {
  const doc = prof.document || {};
  const a = doc.answers || {};
  const id = a.identity || doc.identity || {};
  const who = id.major || prof.persona || '未填专业';
  const jobs = (Array.isArray(a.intended_jobs) && a.intended_jobs.length)
    ? a.intended_jobs : ((doc.answers && doc.answers.intended_jobs) || []);
  const hard = String(a.hard_filter || '').trim();
  const html = `<div class="saved-stack" id="saved-profile-card">
    <div class="chat-card saved-card">
      <div class="saved-head">
        <div class="saved-title">本场画像</div>
        <span class="tag ok saved-ok">已保存</span>
      </div>
      <div class="saved-rows">
        <div class="saved-row"><div class="saved-k">专业</div><div class="saved-v">${esc(who)}</div></div>
        <div class="saved-row"><div class="saved-k">意向岗位</div><div class="saved-v">${jobs.length ? esc(jobs.join('、')) : '<span class="muted">未设置</span>'}</div></div>
        <div class="saved-row"><div class="saved-k">硬性要求</div><div class="saved-v">${hard ? esc(hard) : '<span class="muted">未设置</span>'}</div></div>
      </div>
      <div class="saved-actions">
        <button type="button" class="btn btn-p saved-reuse" data-act="reuse">沿用画像，看本场岗位 <span aria-hidden="true">›</span></button>
        <div class="saved-secondary">
          <button type="button" class="btn saved-edit" data-act="edit-stored">改几项</button>
          <button type="button" class="btn saved-fresh" data-act="fresh">重新填写</button>
        </div>
      </div>
    </div>
    <div class="chat-card saved-foot-card">
      <button type="button" class="fp-head" data-act="toggle-footprint" aria-expanded="false">
        <span>我的逛展记录</span><span class="fp-chevron" aria-hidden="true">›</span>
      </button>
      <div class="fp-stats">
        <div class="fp-stat"><b id="fp-events">—</b><span>已去双选会</span></div>
        <div class="fp-stat"><b id="fp-visited">—</b><span>已逛企业</span></div>
        <div class="fp-stat"><b id="fp-applied">—</b><span>已投递</span></div>
      </div>
      <div class="fp-loading" id="rc-fp-msg" role="status"></div>
      <div class="fp-detail" id="rc-footprint-detail" hidden></div>
    </div>
  </div>`;
  return makeCard(html, function(root, done){
    root.querySelector('[data-act="reuse"]').onclick = function(){ done('reuse'); };
    root.querySelector('[data-act="edit-stored"]').onclick = function(){ done('edit'); };
    root.querySelector('[data-act="fresh"]').onclick = function(){ done('fresh'); };
    const fpHead = root.querySelector('[data-act="toggle-footprint"]');
    const detail = root.querySelector('#rc-footprint-detail');
    fpHead.onclick = function() {
      const open = detail.hidden;
      detail.hidden = !open;
      fpHead.setAttribute('aria-expanded', open ? 'true' : 'false');
      fpHead.querySelector('.fp-chevron').textContent = open ? '▾' : '›';
    };
    const msg = root.querySelector('#rc-fp-msg');
    const loadMarksUI = async function() {
      if (msg) { msg.className = 'fp-loading'; msg.textContent = '正在读取逛展记录…'; }
      try {
        const items = await fetchMarks();
        renderFootprintStats(items);
        if (msg) { msg.textContent = ''; msg.className = 'fp-loading'; }
      } catch (e) {
        if (msg) {
          msg.className = 'fp-loading fp-error';
          msg.innerHTML = '逛展记录加载失败（' + esc(e.message || '网络异常') + '）。'
            + '<button type="button" class="rec-link" data-act="retry-fp">重试</button>';
          const b = msg.querySelector('[data-act="retry-fp"]');
          if (b) b.onclick = function() { loadMarksUI(); };
        }
      }
    };
    loadMarksUI();
  }, { noAnim: true });
}

async function editStoredCard(doc) {
  const a = (doc && doc.answers) || {};
  const id = a.identity || {};
  const fair = a.fair || {};
  const jobsVal = (a.intended_jobs && a.intended_jobs.length)
    ? a.intended_jobs.join('、')
    : (a.direction_interest || '');
  const html = `<div class="chat-card">
    <div class="cc-title">改哪几项？其余照旧</div>
    <div class="grid g2" style="margin-top:8px">
      <div class="f"><label>专业</label><input data-k="major" type="text" maxlength="40" value="${esc(id.major || '')}"></div>
      <div class="f"><label>家乡 / 想留在哪</label><input data-k="home_city" type="text" maxlength="40" value="${esc(fair.home_city || '')}"></div>
    </div>
    <div class="f" style="margin-top:10px"><label>意向岗位</label><input data-k="jobs" type="text" maxlength="160" value="${esc(jobsVal)}" placeholder="例如 工艺工程师、研发管培生"></div>
    <div class="f" style="margin-top:10px"><label>硬性要求</label><input data-k="hard" type="text" maxlength="120" value="${esc(a.hard_filter || '')}" placeholder="例如 只要南京、不去教培"></div>
    <div class="cc-actions"><button type="button" class="btn btn-p" data-act="save">保存并更新推荐</button></div>
  </div>`;
  return makeCard(html, function(root, done){
    root.querySelector('[data-act="save"]').onclick = function(){
      const get = k => root.querySelector('[data-k="' + k + '"]').value.trim();
      const major = get('major');
      if (!major) {
        const mi = root.querySelector('[data-k="major"]');
        shakeEl(root.querySelector('.chat-card') || root);
        try { mi.style.borderColor = '#b91c1c'; mi.focus(); } catch (e) {}
        return;
      }
      const jobsRaw = get('jobs');
      const jobs = jobsRaw.split(/[、,，;；]+/).map(s => s.trim()).filter(Boolean);
      state.answers.identity.major = major;
      state.answers.major = major;
      state.answers.fair.home_city = get('home_city');
      state.answers.intended_jobs = jobs;
      state.answers.direction_interest = jobsRaw;
      state.answers.hard_filter = get('hard');
      syncAnswers();
      done('saved');
    };
  });
}

function resultHTML(doc, saved) {
  const q = doc.quality || {};
  const traits = (doc.summary && doc.summary.traits) || [];
  const fair = doc.fair || {};
  const identity = doc.identity || {};
  const exps = ((doc.resume || {}).extraction || {}).experiences || [];
  const skills = (doc.profile && doc.profile.skills) || [];
  const flagship = fair.flagship_experience || '';
  const missing = (q.missing || []).map(m => `<li>${esc(m.why)}</li>`).join('');
  const warnings = (q.warnings || []).map(w => `<li>${esc(w)}</li>`).join('');
  const honesty = (((doc.profile_card || {}).honesty_summary) || []).map(esc).join('<br>');

  const vMap = (doc.answers && doc.answers.values) || {};
  const vSum = Object.values(vMap).reduce((a, b) => a + b, 0);
  const vLabels = Object.fromEntries((Q.value_dimensions || []).map(([k, l]) => [k, l]));
  const prefText = vSum > 0
    ? Object.entries(vMap).filter(([, v]) => v > 0).sort((a, b) => b[1] - a[1])
        .map(([k, v]) => `${vLabels[k] || k} ${v}`).join(' · ')
    : '';
  const empText = ((fair.target_company_types) || []).join('、');
  const prefRows = (prefText ? `<div class="kv"><span class="k">偏好权重</span><span class="v">${esc(prefText)}</span></div>` : '')
    + (empText ? `<div class="kv"><span class="k">企业类型</span><span class="v">${esc(empText)}</span></div>` : '')
    + (fair.home_city ? `<div class="kv"><span class="k">家乡城市</span><span class="v">${esc(fair.home_city)}</span></div>` : '');
  /* 结构化经历（学生自己填的表）优先于简历抽取：这张卡上「方向」那行是拼成一句话的，
     这里分条列明细，两者视角不同；但如果没填表，仍然要用简历抽取兜底。 */
  const typedExps = [];
  [['internships', '实习'], ['competitions', '竞赛'], ['papers', '论文']].forEach(([k, name]) => {
    ((doc.answers || {})[k] || []).forEach(o => {
      let t = '';
      try { t = expLine(o, k); } catch (e) { t = ''; }
      if (t) typedExps.push({ text: name + ' · ' + t });
    });
  });
  const expSrc = typedExps.length ? typedExps : exps;
  const expList = expSrc.length
    ? expSrc.map(x => `<li class="${flagship && x.text === flagship ? 'flag' : ''}">${esc(x.text)}${flagship && x.text === flagship ? ' <span class="tag ok tiny">主经历</span>' : ''}</li>`).join('')
    : '<li class="muted">还没有填实习 / 竞赛 / 论文。</li>';
  const skillChips = skills.length
    ? skills.map(x => `<span class="tag ${x.evidence_state === 'artifact_provided' ? 'ok' : 'warn'}" title="${esc(x.evidence_text || '')}">${esc(x.name)}</span>`).join('')
    : '<span class="muted">无</span>';

  /* stage_detail 是「秋招校招」、target_stage 是「校招」，直接拼起来会显示成
     「秋招校招 · 校招」。去掉 detail 尾部的「校招」再拼。 */
  const stageText = (() => {
    const d = String(fair.stage_detail || '').replace(/校招$/, '').trim();
    return [d, fair.target_stage].filter(Boolean).join(' · ') || '—';
  })();

  /* 空字段不占一行：这一屏是给学生看的成品，一排「—」既占地方又像漏填。
     字段本身在 JSON 里仍然是空串，落库形态不变。 */
  const kv = (k, v) => (v ? `<div class="kv"><span class="k">${esc(k)}</span><span class="v">${esc(v)}</span></div>` : '');

  return `<div class="result-card">
    <div class="rc-head">
      <div class="eyebrow">本场求职画像</div>
      <h2>${esc((doc.summary && doc.summary.headline) || '画像')}</h2>
      <p class="muted small">${esc(doc.generated_at || '')}
        · 完整度 ${q.score || 0}/100 · ${saved ? '<span class="tag ok">已存入本机</span>' : '<span class="tag unk">仅浏览器内</span>'}</p>
      <div class="prog"><div class="bar"><i style="width:${q.score || 0}%"></i></div>
        <span><b>${q.score || 0}</b>/100 · ${esc(q.level || '')}</span></div>
    </div>
    <div class="rc-body">
      <div class="sec-t">这份画像的特点</div>
      <ul class="traitlist">${traits.map(t => `<li>${esc(t)}</li>`).join('')}</ul>

      <div class="sec-t">身份</div>
      ${kv('学校 / 专业', [identity.school, identity.major].filter(Boolean).join(' · '))}
      ${kv('姓名', identity.name)}
      ${kv('学历 / 年级', [identity.degree, identity.grade].filter(Boolean).join(' · '))}
      ${kv('联系方式', [identity.phone, identity.email].filter(Boolean).join(' · '))}

      <div class="sec-t">求职意向</div>
      <div class="kv"><span class="k">阶段</span><span class="v">${esc(stageText)}</span></div>
      ${typedExps.length ? '' : kv('方向', doc.answers.direction_interest)}
      ${kv('城市', doc.answers.region)}
      ${kv('时间窗', doc.answers.timeline)}
      <div class="kv"><span class="k">场次</span><span class="v">${esc(fair.event_date || '—')}</span></div>
      ${prefRows}

      <div class="sec-t">能力关键词</div>
      <div class="chips">${skillChips}</div>

      <div class="sec-t">项目 / 实习经历</div>
      <ul class="explist">${expList}</ul>

      ${missing ? `<div class="sec-t">还缺什么</div><ul class="misslist">${missing}</ul>` : ''}
      ${warnings ? `<div class="sec-t">需要注意</div><div class="note warn"><span class="ic">⚠</span><div><ul class="misslist">${warnings}</ul></div></div>` : ''}

      <div class="rc-actions">
        <button type="button" class="btn btn-p rc-go-match" onclick="fairGoMatch()">去岗位匹配，看本场企业 <span aria-hidden="true">›</span></button>
        <button type="button" class="btn btn-g" onclick="location.reload()">再采一份</button>
      </div>
    </div>
  </div>`;
}

/* ---------------- 账号面板 / 场次切换 / 入口兜底 ---------------- */

function accountKeyOf(u) {
  if (!u) return '';
  return String(u.user_id || u.id || u.account || u.username || u.nickname || '').trim();
}
function entrySkipKeyFor(user, eid) {
  const k = accountKeyOf(user);
  return (k && eid) ? ('fair_entry_skip:' + k + ':' + String(eid)) : '';
}
function readFlag(key) {
  if (!key) return false;
  try { return localStorage.getItem(key) === '1'; } catch (e) { return false; }
}
function writeFlag(key, on) {
  if (!key) return;
  try { if (on) localStorage.setItem(key, '1'); else localStorage.removeItem(key); } catch (e) { /* 仅影响提醒频控 */ }
}

async function fetchActiveProfile(eid) {
  if (!eid) return { status: 'error', error: '缺少当前场次' };
  let resp;
  try {
    resp = await fetch('/api/fair/active-profile?event_id=' + encodeURIComponent(eid),
      { credentials: 'same-origin', cache: 'no-store' });
  } catch (e) {
    return { status: 'error', error: '网络异常（' + (e.message || '连接失败') + '）' };
  }
  if (!resp.ok) return { status: 'error', error: '服务返回 HTTP ' + resp.status };
  let j;
  try { j = await resp.json(); } catch (e) { return { status: 'error', error: '返回内容无法解析' }; }
  if (j && j.ok && j.document) {
    return { status: 'found', event_id: String(j.event_id || eid), document: j.document };
  }
  if (j && j.ok === false && j.reason === '尚无画像') {
    return { status: 'empty', event_id: String(j.event_id || eid), reason: j.reason };
  }
  if (j && j.ok === false && j.reason) return { status: 'error', error: '画像读取失败：' + j.reason };
  return { status: 'error', error: (j && j.error) || '画像读取结果不完整' };
}

function profileErrorCard(message) {
  const html = `<div class="chat-card error-card" id="profile-error-card">
    <div class="cc-title">没能确认本场画像</div>
    <div class="cc-sub">${esc(message || '读取超时或网络异常')}。</div>
    <div class="cc-actions">
      <button type="button" class="btn btn-p" data-act="retry">重新加载</button>
      <button type="button" class="btn btn-g" data-act="login">去登录</button>
    </div>
  </div>`;
  return makeCard(html, (root, done) => {
    root.querySelector('[data-act="retry"]').onclick = () => done('retry');
    root.querySelector('[data-act="login"]').onclick = () => done('login');
  });
}

function deferredEntryCard() {
  const html = `<div class="chat-card entry-deferred" id="entry-deferred-card">
    <div class="cc-title">本场还没填画像</div>
    <div class="cc-actions">
      <button type="button" class="btn btn-p" data-act="open">填写本场画像</button>
      <button type="button" class="btn btn-g" data-act="match">先看岗位匹配</button>
    </div>
  </div>`;
  return makeCard(html, (root, done) => {
    root.querySelector('[data-act="open"]').onclick = () => done('open');
    root.querySelector('[data-act="match"]').onclick = () => done('match');
  });
}

function mountTopbar() {
  const topIn = document.querySelector('.topbar-in');
  if (!topIn) return;
  /* 被工作台 iframe 内嵌时，画像采集/岗位匹配页签与场次、账号按钮由外层统一承载 */
  let embedded = false;
  try { embedded = !!(window.parent && window.parent !== window); } catch (e) { embedded = false; }
  if (embedded && !document.getElementById('fair-embedded-css')) {
    const st = document.createElement('style');
    st.id = 'fair-embedded-css';
    st.textContent = '#fair-nav,#fair-event-btn,#fair-account-btn{display:none!important}';
    document.head.appendChild(st);
  }
  const brand = topIn.querySelector('.brand');
  if (brand) {
    brand.innerHTML = `<span class="brand-logo">${WING_SVG}</span><span class="brand-name">双选会助手</span>`;
  }
  if (!document.getElementById('fair-nav')) {
    const nav = document.createElement('nav');
    nav.id = 'fair-nav';
    nav.className = 'fair-nav';
    nav.setAttribute('aria-label', '学生端导航');
    if (brand && brand.parentNode) brand.parentNode.insertBefore(nav, brand.nextSibling);
    else topIn.insertBefore(nav, topIn.firstChild);
  }
  let tb = topIn.querySelector('.tb-right');
  if (!tb) {
    tb = document.createElement('div');
    tb.className = 'tb-right';
    topIn.appendChild(tb);
  }
  if (tb) {
    if (!document.getElementById('fair-event-btn')) {
      const eb = document.createElement('button');
      eb.type = 'button'; eb.id = 'fair-event-btn'; eb.className = 'fair-icon-btn';
      eb.title = '切换场次'; eb.setAttribute('aria-label', '切换场次');
      eb.innerHTML = '<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" focusable="false">'
        + '<rect x="3" y="5" width="18" height="16" rx="3" fill="none" stroke="currentColor" stroke-width="1.8"/>'
        + '<path d="M3 10h18M8 3v4m8-4v4" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>';
      tb.insertBefore(eb, tb.firstChild);
      eb.onclick = openEventSheet;
    }
    if (!document.getElementById('fair-account-btn')) {
      const ab = document.createElement('button');
      ab.type = 'button'; ab.id = 'fair-account-btn'; ab.className = 'fair-avatar-btn';
      ab.setAttribute('aria-label', '账号面板');
      const eb = document.getElementById('fair-event-btn');
      tb.insertBefore(ab, eb ? eb.nextSibling : tb.firstChild);
      ab.onclick = openAccountDrawer;
    }
  }
  updateNavLinks();
  updateAccountButton(state.me, state.currentProfDoc);
}

function updateNavLinks() {
  const nav = document.getElementById('fair-nav');
  if (!nav) return;
  const eid = state.eventId || (typeof fairEventId === 'function' ? fairEventId() : '');
  const q = eid ? ('?event_id=' + encodeURIComponent(eid)) : '';
  const isMatch = /match\.html$/.test(location.pathname || '');
  nav.innerHTML = `<a class="fair-tab${isMatch ? '' : ' on'}" href="/fair.html${esc(q)}">画像采集</a>`
    + `<a class="fair-tab${isMatch ? ' on' : ''}" href="/match.html${esc(q)}">岗位匹配</a>`;
  const toplink = document.querySelector('.topbar .toplink');
  if (toplink) toplink.textContent = '工作台';
}

function accountInitialOf(u) {
  if (!u) return '登录';
  const s = String(u.nickname || u.name || u.account || '我').trim();
  return s ? s.slice(0, 1) : '我';
}
function updateAccountButton(user, prof) {
  const ab = document.getElementById('fair-account-btn');
  if (!ab) return;
  ab.classList.toggle('guest', !user);
  ab.textContent = accountInitialOf(user);
  ab.title = user ? String(user.nickname || user.name || user.account || '我的账号') : '登录';
  ab.setAttribute('aria-label', user ? '打开账号面板' : '登录');
  if (prof) ab.classList.add('has-profile'); else ab.classList.remove('has-profile');
}

function ensureEventStrip() {
  let strip = document.getElementById('fair-event-strip');
  if (!strip) {
    strip = document.createElement('div');
    strip.id = 'fair-event-strip';
    strip.className = 'chat-event';
    const chat = document.getElementById('chat');
    if (chat && chat.parentNode) chat.parentNode.insertBefore(strip, chat);
    else return null;
  }
  if (!state.me || !state.eventId) { strip.hidden = true; strip.innerHTML = ''; return strip; }
  const ev = eventById(state.eventId);
  const name = ev ? (ev.name || ev.school || state.eventId) : (state.eventId || '当前场次');
  const sub = [ev && ev.held_on, ev && ev.school].filter(Boolean).join(' · ');
  strip.hidden = false;
  strip.innerHTML = '<div class="chat-event-main"><div class="chat-event-k">当前场次</div>'
    + '<div class="chat-event-name">' + esc(name) + '</div>'
    + (sub ? '<div class="chat-event-sub">' + esc(sub) + '</div>' : '') + '</div>'
    + '<button type="button" class="chat-event-switch" data-act="switch-event">切换 <span aria-hidden="true">›</span></button>';
  const btn = strip.querySelector('[data-act="switch-event"]');
  if (btn) btn.onclick = openEventSheet;
  return strip;
}

let _eventSheetSeq = 0;
function closeEventSheet() {
  const wrap = document.getElementById('fair-event-sheet');
  if (wrap) wrap.hidden = true;
}
function openEventSheet() {
  if (!state.me) {
    location.href = '/login.html?next=' + encodeURIComponent(location.pathname + location.search);
    return;
  }
  let wrap = document.getElementById('fair-event-sheet');
  if (!wrap) {
    wrap = document.createElement('div');
    wrap.id = 'fair-event-sheet';
    wrap.className = 'fair-sheet-wrap';
    wrap.innerHTML = '<div class="fair-sheet-scrim" data-act="close-sheet"></div>'
      + '<div class="fair-sheet" role="dialog" aria-modal="true" aria-label="切换场次">'
      + '<div class="fair-sheet-hd"><b>选择场次</b>'
      + '<button type="button" class="fair-sheet-x" data-act="close-sheet" aria-label="关闭">×</button></div>'
      + '<div class="fair-sheet-body" id="fair-event-list"></div></div>';
    document.body.appendChild(wrap);
    wrap.querySelectorAll('[data-act="close-sheet"]').forEach(x => { x.onclick = closeEventSheet; });
  }
  wrap.hidden = false;
  const list = wrap.querySelector('#fair-event-list');
  list.innerHTML = '<div class="fair-sheet-loading"><span class="spin"></span> 正在读取场次…</div>';
  const seq = ++_eventSheetSeq;
  loadFairEvents(true).then(res => {
    if (seq !== _eventSheetSeq) return;
    if (!res) {
      list.innerHTML = '<div class="fair-sheet-err">场次列表加载失败，请检查网络后重试。<br>'
        + '<button type="button" class="btn btn-g" data-act="retry-events">重试</button></div>';
      const b = list.querySelector('[data-act="retry-events"]');
      if (b) b.onclick = () => { openEventSheet(); };
      return;
    }
    const evs = res.events || [];
    if (!evs.length) { list.innerHTML = '<div class="fair-sheet-empty">暂无可用场次。</div>'; return; }
    list.innerHTML = evs.map(ev => {
      const id = String(ev.event_id || '');
      const on = id === String(state.eventId || '');
      const sub = [ev.held_on || '', ev.school || '', ev.state_label || ''].filter(Boolean).join(' · ');
      return `<button type="button" class="fair-event-item${on ? ' on' : ''}" data-eid="${esc(id)}">`
        + '<span class="fair-event-main"><span class="fair-event-name">' + esc(ev.name || ev.school || id) + '</span>'
        + '<span class="fair-event-sub">' + esc(sub) + '</span></span>'
        + '<span class="fair-event-check" aria-hidden="true">' + (on ? '✓' : '') + '</span></button>';
    }).join('');
    list.querySelectorAll('[data-eid]').forEach(b => {
      b.onclick = () => {
        const id = b.dataset.eid;
        if (id === String(state.eventId || '')) { closeEventSheet(); return; }
        try { localStorage.setItem('fair_event_id', id); } catch (e) { /* 存储不可用时仍走 URL 场次 */ }
        const u = new URL(location.href);
        u.searchParams.set('event_id', id);
        u.searchParams.delete('edit');
        location.href = u.toString();
      };
    });
  });
}

function closeAccountDrawer() {
  const wrap = document.getElementById('fair-account-wrap');
  if (wrap) wrap.hidden = true;
}
function openAccountDrawer() {
  if (!state.me) {
    location.href = '/login.html?next=' + encodeURIComponent(location.pathname + location.search);
    return;
  }
  let wrap = document.getElementById('fair-account-wrap');
  if (!wrap) {
    wrap = document.createElement('div');
    wrap.id = 'fair-account-wrap';
    wrap.className = 'fair-sheet-wrap fair-account-wrap';
    wrap.innerHTML = '<div class="fair-sheet-scrim" data-act="close-acc"></div>'
      + '<aside class="fair-drawer" role="dialog" aria-modal="true" aria-label="账号面板">'
      + '<div class="fair-drawer-hd"><div><div class="fair-drawer-name" id="acc-name"></div>'
      + '<div class="fair-drawer-sub" id="acc-sub"></div></div>'
      + '<button type="button" class="fair-sheet-x" data-act="close-acc" aria-label="关闭">×</button></div>'
      + '<div class="fair-drawer-body" id="acc-body"></div></aside>';
    document.body.appendChild(wrap);
    wrap.querySelectorAll('[data-act="close-acc"]').forEach(x => { x.onclick = closeAccountDrawer; });
  }
  wrap.hidden = false;
  renderAccountDrawer();
}
function renderAccountDrawer() {
  const u = state.me || {};
  const nameEl = document.getElementById('acc-name');
  const subEl = document.getElementById('acc-sub');
  if (nameEl) nameEl.textContent = u.nickname || u.name || u.account || '我的账号';
  if (subEl) subEl.textContent = [u.account, u.school, u.major].filter(Boolean).join(' · ');
  const body = document.getElementById('acc-body');
  if (!body) return;
  const doc = state.currentProfDoc || state.lastDoc || null;
  const a = (doc && doc.answers) || {};
  const id = a.identity || (doc && doc.identity) || {};
  const major = id.major || u.major || '';
  const jobs = Array.isArray(a.intended_jobs) ? a.intended_jobs : [];
  const hard = String(a.hard_filter || '').trim();
  const evName = eventLabelOf(state.eventId) || '未选择';
  body.innerHTML = `<section class="acc-sec">
      <div class="acc-sec-hd"><b>本场画像</b>${doc ? '<span class="tag ok">已保存</span>' : '<span class="tag unk">未填写</span>'}</div>
      <div class="acc-kv"><span>场次</span><b>${esc(evName)}</b></div>
      <div class="acc-kv"><span>专业</span><b>${esc(major || '未填')}</b></div>
      <div class="acc-kv"><span>意向岗位</span><b>${jobs.length ? esc(jobs.join('、')) : '未设置'}</b></div>
      <div class="acc-kv"><span>硬性要求</span><b>${hard ? esc(hard) : '未设置'}</b></div>
      <button type="button" class="btn btn-p acc-edit" data-act="edit-profile">${doc ? '修改画像' : '填写本场画像'}</button>
    </section>
    <section class="acc-sec">
      <div class="acc-sec-hd"><b>逛展记录</b></div>
      <div class="acc-stats">
        <div><b id="acc-fp-events">—</b><span>已去双选会</span></div>
        <div><b id="acc-fp-visited">—</b><span>已逛企业</span></div>
        <div><b id="acc-fp-applied">—</b><span>已投递</span></div>
      </div>
      <div class="acc-records" id="acc-records"><div class="fp-loading"><span class="spin"></span> 正在读取逛展记录…</div></div>
    </section>
    <section class="acc-sec">
      <div class="acc-sec-hd"><b>场次</b></div>
      <button type="button" class="btn btn-g acc-switch-event" data-act="switch-event">切换场次 <span aria-hidden="true">›</span></button>
    </section>
    <div class="acc-foot"><button type="button" class="btn btn-g acc-logout" data-act="logout">退出登录</button></div>`;
  const editBtn = body.querySelector('[data-act="edit-profile"]');
  if (editBtn) editBtn.onclick = () => {
    closeAccountDrawer();
    const q = state.eventId ? ('?event_id=' + encodeURIComponent(state.eventId)) : '';
    if (doc) {
      location.href = '/fair.html' + (state.eventId ? ('?event_id=' + encodeURIComponent(state.eventId) + '&edit=1') : '?edit=1');
      return;
    }
    const sk = entrySkipKeyFor(state.me, state.eventId);
    if (sk) writeFlag(sk, false);
    if (/match\.html$/.test(location.pathname || '')) location.href = '/fair.html' + q;
    else location.reload();
  };
  const swBtn = body.querySelector('[data-act="switch-event"]');
  if (swBtn) swBtn.onclick = () => { closeAccountDrawer(); openEventSheet(); };
  const loBtn = body.querySelector('[data-act="logout"]');
  if (loBtn) loBtn.onclick = async () => {
    if (loBtn.disabled) return;
    loBtn.disabled = true;
    try {
      const resp = await fetch('/api/auth/logout', { method: 'POST', credentials: 'same-origin' });
      if (!resp.ok) throw new Error('HTTP ' + resp.status);
      location.href = '/login.html';
    } catch (e) {
      loBtn.disabled = false;
      const foot = body.querySelector('.acc-foot');
      let msg = foot && foot.querySelector('.acc-err');
      if (foot && !msg) { msg = document.createElement('div'); msg.className = 'acc-err'; foot.appendChild(msg); }
      if (msg) msg.textContent = '退出失败：' + (e.message || '网络异常') + '，请重试。';
    }
  };
  fetchMarks().then(items => {
    const fp = footprintFromMarks(items);
    const set = (id, n) => { const el = document.getElementById(id); if (el) el.textContent = String(n); };
    set('acc-fp-events', fp.events); set('acc-fp-visited', fp.visited); set('acc-fp-applied', fp.applied);
    const box = document.getElementById('acc-records');
    if (!box) return;
    const line = (m, kind) => {
      const ev = eventById(m.event_id);
      const evName = ev ? (ev.name || ev.event_id) : (m.event_id || '');
      return '<div class="fp-item"><span class="fp-kind ' + kind + '">' + (kind === 'visited' ? '已去' : '已投递') + '</span>'
        + '<span class="fp-company">' + esc(m.company) + '</span>'
        + '<span class="fp-event">' + esc(evName) + '</span></div>';
    };
    const lines = fp.visitedList.map(m => line(m, 'visited')).concat(fp.appliedList.map(m => line(m, 'applied')));
    box.innerHTML = lines.length ? lines.join('')
      : '<div class="fp-empty">还没有逛展或投递记录。</div>';
  }).catch(err => {
    const box = document.getElementById('acc-records');
    if (!box) return;
    box.innerHTML = '<div class="fp-loading fp-error">逛展记录加载失败（' + esc(err.message || '网络异常') + '）。'
      + '<button type="button" class="rec-link" data-act="retry-marks">重试</button></div>';
    const b = box.querySelector('[data-act="retry-marks"]');
    if (b) b.onclick = () => { renderAccountDrawer(); };
  });
}

/* ---------------- 启动 ---------------- */

async function init() {
  /* v11.1 报告模式：新标签打开 ?detail= 时，本标签没有采集记录，
     原逻辑会把用户当新访客从头问一遍 —— 这里直接渲染报告。 */
  const _modeQ = new URLSearchParams(location.search);
  if (_modeQ.get('detail') || _modeQ.get('report') || window.__FORCE_REPORT) {
    document.body.classList.add('report-only');
    const _st = document.getElementById('status-t');
    if (_st) _st.textContent = '双选会匹配报告';
    document.title = (_modeQ.get('detail') ? _modeQ.get('detail') + ' · ' : '') + '双选会匹配报告';
    let _mounted = false, _refreshed = false, _tries = 0;
    const _go = function(){
      try {
        if (!_mounted && window.__mountMatch) {
          window.__mountMatch({});
          _mounted = true;
        }
        if (_mounted && !_refreshed && window.__triRefresh) {
          window.__triRefresh();
          _refreshed = true;
        }
      } catch (e) {}
    };
    _go();
    const _tk = setInterval(function(){
      _tries++; _go();
      if ((_mounted && _refreshed) || _tries > 60) clearInterval(_tk);
    }, 100);
    return;
  }
  try {
    Q = await api('/api/fair/questionnaire');
  } catch (e) {
    $('status-t').textContent = '后端未连接';
    return;
  }
  if (!Q || !Q.ok) {
    $('status-t').textContent = '问卷加载失败';
    $('status').querySelector('.dot').className = 'dot bad';
    return;
  }
  $('status-t').textContent = '在线服务已连接';
  $('status').querySelector('.dot').className = 'dot ok';
  $('ver').textContent = '';
  var bt = document.getElementById('build-tag');
  if (bt) bt.textContent = '';

  $('send').onclick = sendTyped;
  $('msg').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); sendTyped(); } });
  $('btn-back').onclick = goBack;
  $('btn-restart').onclick = () => location.reload();

  state.answers = blankAnswers();
  state.events = [];
  state.eventId = '';
  state.me = null;
  state.profState = 'guest';
  state.currentProfDoc = null;
  state.exploreJobs = false;
  disableComposer();
  mountTopbar();

  /* 学生端只走学生身份；账号读取失败单独报错，不能当成未登录或空画像。 */
  let _me = null;
  try { _me = await api('/api/auth/me'); } catch (e) { _me = null; }
  if (!_me || !_me.ok) {
    updateAccountButton(null, null);
    const act = await profileErrorCard('账号状态读取失败，请检查网络或重新登录');
    if (act === 'login') location.href = '/login.html?next=' + encodeURIComponent(location.pathname + location.search);
    else location.reload();
    return;
  }
  if (!_me.login) {
    state.me = null;
    updateAccountButton(null, null);
  } else {
    state.me = _me.user || {};
    const u = state.me;
    if (u.major || u.school) {
      state.answers.identity.major = u.major || '';
      state.answers.identity.school = u.school || '';
      if (u.major) state.answers.major = u.major;
      await say('学校和专业从你的账号里带出来了，不用再填。', { fast: true, cls: 'chatter' });
    }
    /* 场次以账号可选列表为准；本地或 URL 里的旧场次不在列表时回落到服务端默认场。 */
    const evRes = (await loadFairEvents(false))
      || (Array.isArray(_me.events) && _me.events.length
        ? { events: _me.events, event_id: _me.event_id || '' } : null);
    let fallbackNotice = '';
    if (evRes) {
      state.events = evRes.events || [];
      const want = String((typeof fairEventId === 'function' ? fairEventId() : '') || '');
      let eid = want && eventById(want) ? want : '';
      if (!eid) {
        const def = String(evRes.event_id || '') || ((state.events[0] && state.events[0].event_id) || '');
        if (def) {
          eid = def;
          try { localStorage.setItem('fair_event_id', eid); } catch (e) { /* 同步失败时仍可用 URL */ }
          try {
            const uUrl = new URL(location.href);
            uUrl.searchParams.set('event_id', eid);
            history.replaceState(null, '', uUrl.toString());
          } catch (e) { /* 地址栏同步失败不影响接口显式传 event_id */ }
          if (want && want !== eid) fallbackNotice = '原来的场次（' + want + '）已不可用，已切换到「' + eventLabelOf(eid) + '」。';
        }
      }
      state.eventId = eid;
    } else {
      state.eventId = String((typeof fairEventId === 'function' ? fairEventId() : '') || '');
    }
    updateAccountButton(state.me, null);
    updateNavLinks();
    ensureEventStrip();
    if (!state.eventId) {
      const act = await profileErrorCard('没有读取到可用场次，无法确认本场画像');
      if (act === 'login') location.href = '/login.html?next=' + encodeURIComponent(location.pathname + location.search);
      else location.reload();
      return;
    }
    if (fallbackNotice) await say(esc(fallbackNotice), { fast: true });
    const profRes = await fetchActiveProfile(state.eventId);
    if (profRes.status === 'error') {
      state.profState = 'error';
      const act = await profileErrorCard(profRes.error);
      if (act === 'login') location.href = '/login.html?next=' + encodeURIComponent(location.pathname + location.search);
      else location.reload();
      return;
    }
    if (profRes.status === 'found') {
      state.profState = 'saved';
      state.currentProfDoc = profRes.document;
      updateAccountButton(state.me, state.currentProfDoc);
    } else {
      state.profState = 'empty';
    }
  }

  const skipKey = (state.me && state.eventId) ? entrySkipKeyFor(state.me, state.eventId) : '';

  if (state.me && state.profState === 'saved') {
    const doc = state.currentProfDoc;
    const prof = {
      event_id: state.eventId,
      document: doc,
      persona: (doc.identity && doc.identity.major) || '',
      completeness: (doc.quality && doc.quality.score) || 0,
      updated_at: '',
    };
    const choice = _modeQ.get('edit') === '1' ? 'edit' : await restoreCard(state.me, prof);
    if (choice === 'reuse') {
      applyStoredProfile(prof.document);
      updateAccountButton(state.me, prof.document);
      await say('沿用上次那份，直接出清单。', { fast: true, cls: 'chatter' });
      showDoc(prof.document, true);
      return;
    }
    if (choice === 'edit') {
      applyStoredProfile(prof.document);
      await editStoredCard(prof.document);
      await generateProfile();
      return;
    }
    /* 重新填写：只保留账号已带的学校/专业，其余清空，不沿用本场旧画像。 */
    const carried = { major: state.answers.major || '', school: state.answers.identity.school || '' };
    state.answers = blankAnswers();
    state.answers.major = carried.major;
    state.answers.identity.major = carried.major;
    state.answers.identity.school = carried.school;
    state.resume = null;
    state.currentProfDoc = null;
    state.exploreJobs = false;
    state.flowMode = 'resume';
    if (skipKey) writeFlag(skipKey, false);
    updateAccountButton(state.me, null);
  }

  let needEntry = true;
  let entryAct = 'guided';
  const entryWant = String(_modeQ.get('entry') || '').trim();
  if (needEntry && entryWant === 'manual' && state.me && state.profState === 'empty') {
    needEntry = false;
    entryAct = 'manual';
  }
  if (needEntry && entryWant === 'upload' && state.me && state.profState === 'empty') {
    const wrap = appendMsg('bot', `<div class="chat-card entry-card" id="entry-card">
      <div class="entry-kicker">求职画像</div>
      <div id="upload-msg" class="cc-sub entry-msg" role="status" aria-live="polite"><span class="spin"></span> 正在准备简历…</div>
    </div>`, 'wide');
    const msg = wrap.querySelector('#upload-msg');
    const extFile = await takeExternalResume(2500);
    if (extFile) {
      const res = await uploadResumeFile(extFile, false, msg, { mergeOnly: false });
      if (res && res.ok) {
        needEntry = false;
        entryAct = 'uploaded';
        try { wrap.remove(); } catch (e) {}
      }
    } else {
      try { wrap.remove(); } catch (e) {}
    }
  }
  if (needEntry && state.me && state.profState === 'empty') {
    if (skipKey && readFlag(skipKey)) {
      await say('本场画像还没填，先不打扰你；需要时再开始。', { fast: true, cls: 'chatter' });
      const dc = await deferredEntryCard();
      if (dc === 'open') {
        writeFlag(skipKey, false);
        needEntry = true;
      } else {
        fairGoMatch();
        return;
      }
    }
  }

  if (needEntry) {
    await say('我是 CareerSafari。带上简历，写过的就不再问。', { cls: 'chatter' });
    for (;;) {
      const entryRes = await startCard();
      entryAct = (entryRes && entryRes.action) || 'guided';
      if (entryAct !== 'later') break;
      if (skipKey) writeFlag(skipKey, true);
      await say('好，先不填。需要时点下面进入本场画像，或者直接去岗位匹配。', { fast: true, cls: 'chatter' });
      const dc = await deferredEntryCard();
      if (dc === 'open') {
        if (skipKey) writeFlag(skipKey, false);
        continue;
      }
      fairGoMatch();
      return;
    }
  }

  if (entryAct === 'manual') {
    state.flowMode = 'builder';
    state.exploreJobs = true;
  } else if (entryAct === 'guided') {
    state.flowMode = 'guided';
  } else if (entryAct === 'uploaded') {
    state.flowMode = 'resume';
    await say('简历解析完了。', { fast: true, cls: 'chatter' });
    for (;;) {
      const act = await resumeSummaryCard();
      const code = (act && act.action) || 'ok';
      if (code === 'reuploaded') {
        await say('简历重新解析完了。', { fast: true, cls: 'chatter' });
        continue;
      }
      if (code === 'explore') state.exploreJobs = true;
      break;
    }
    const exps = state.resume.experiences || [];
    if (exps.length && !state.answers.fair.flagship_experience) {
      state.answers.fair.flagship_experience = exps[0].text;
      await say('经历直接用简历里的（共 ' + exps.length + ' 段，匹配优先看第 1 段），不再重复问你。', { fast: true, cls: 'chatter' });
    }
    const jobs = resumeIntendedJobs(state.resume);
    if (jobs.length) {
      state.answers.intended_jobs = jobs;
      if (state.exploreJobs) await say('意向岗位先用简历里的（' + jobs.join('、') + '）打底，再看看还有哪些适合你的岗位。', { fast: true, cls: 'chatter' });
      else await say('意向岗位直接用简历里的（' + jobs.join('、') + '），不再重复问你。', { fast: true, cls: 'chatter' });
    }
  } else {
    await say('那我们直接开始。', { cls: 'chatter' });
  }
  state.flow = buildFlow();
  updateProgress();
  runFlow(0);
}

init();
