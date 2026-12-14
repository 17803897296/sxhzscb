/* CareerSafari · 双选会画像采集端（对话式）
   一问一答：每题都能点选项或直接打字；能力/价值观/未知项用对话里的卡片收口。
   画像组装仍在 fair.py，前端只负责采集，保证前后端只有一套逻辑。 */

let Q = null;
const state = {
  answers: null,
  resume: null,
  resumeLLM: false,
  flow: [],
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
};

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

function appendMsg(kind, html, cls) {
  const el = document.createElement('div');
  el.className = 'msg ' + kind + (cls ? ' ' + cls : '');
  el.innerHTML = `<div class="avatar">${kind === 'bot' ? 'C' : '我'}</div><div class="bubble">${html}</div>`;
  $('chat').appendChild(el);
  scrollBottom();
  return el;
}

async function say(html, opts) {
  const o = opts || {};
  const temp = document.createElement('div');
  temp.className = 'msg bot';
  temp.innerHTML = '<div class="avatar">C</div><div class="bubble typing"><i></i><i></i><i></i></div>';
  $('chat').appendChild(temp);
  scrollBottom();
  await sleep(o.fast ? 120 : 240);
  temp.remove();
  return appendMsg('bot', html, o.wide ? 'wide' : '');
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
    if (parsed && parsed.error) { say(parsed.error, { fast: true }); return; }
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
    if (!matched) { say('没匹配到选项。可以点下面的多选项，选完点「选好了」。', { fast: true }); return; }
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
        <div class="cc-sub" data-err style="display:none;color:#b91c1c">请填专业全称或方向，例如「材料科学与工程」「会计」。岗位对口按它判定，不能为空。</div>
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

function makeCard(html, wire) {
  const el = appendMsg('bot', html, 'wide');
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

async function startCard() {
  const html = `<div class="chat-card">
    <div class="cc-title">先说说，有没有带简历？</div>
    <div class="cc-sub">有简历就先抽学校、专业和经历，抽不到的再问。手机拍照也能上传。</div>
    <div class="cc-actions">
      <button type="button" class="btn btn-p" data-act="upload">上传简历</button>
      <button type="button" class="btn btn-g" data-act="manual">没有简历，直接聊</button>
    </div>
    <input type="file" id="resume-file" accept=".docx,.pdf,.txt,.md,.markdown,.html,.htm,.jpg,.jpeg,.png,.webp,.bmp" hidden>
    <label class="check slim"><input type="checkbox" id="use-llm">
      <span>允许把简历文字发给模型增强抽取（默认本地规则）</span></label>
    <div id="upload-msg" class="cc-sub"></div>
  </div>`;
  return makeCard(html, (root, done) => {
    const fileInput = root.querySelector('#resume-file');
    const useLLM = root.querySelector('#use-llm');
    root.querySelector('[data-act="upload"]').onclick = () => fileInput.click();
    root.querySelector('[data-act="manual"]').onclick = () => { state.resumeLLM = false; done('manual'); };
    fileInput.onchange = async () => {
      let file = fileInput.files[0];
      if (!file) return;
      const msg = root.querySelector('#upload-msg');
      if (file.size > Q.fair.max_resume_bytes) {
        msg.innerHTML = note('bad', `文件超过 ${Math.round(Q.fair.max_resume_bytes / 1024 / 1024)} MB 上限。`);
        return;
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
          msg.innerHTML = '<span class="spin"></span> 正在压缩照片…';
          const small = await shrinkImage(file, 1600, 0.85, 900 * 1024);
          if (small && small.blob && small.blob.size < file.size) {
            file = small.blob; fname = small.name;
          }
        } catch (e) {
          // 压不了就原样上传，绝不在这里拦人：
          // APK 相机原图已在原生侧压到 1600px，浏览器这层解不开（HEIC/内存不足）
          // 也不影响上传；服务端读不了会自己说原因。只把体积露出来便于判断。
          if (!/^image\//i.test(file.type || '') && !/\.(jpe?g|png|webp|bmp|heic|heif)$/i.test(fname)) {
            /* 文档类本来就跳过压缩，这里不会走到 */
          }
          msg.innerHTML = '<span class="spin"></span> 正在解析简历（'
            + Math.round(file.size / 1024) + ' KB，未压缩）…';
        }
      }
      msg.innerHTML = '<span class="spin"></span> 正在解析简历（'
        + Math.round(file.size / 1024) + ' KB）…';
      const fd = new FormData();
      fd.append('file', file, fname);
      let r;
      try {
        r = await (await fetch(`/api/fair/resume?use_llm=${useLLM.checked ? 'true' : 'false'}`,
          { method: 'POST', body: fd })).json();
      } catch (e) {
        msg.innerHTML = note('bad', '上传失败，请重试或直接聊。');
        return;
      }
      if (!r.ok) {
        // 光显示「没读到文字」会让人干瞪眼，把服务端给的原因一并露出来。
        const why = (r.warnings || []).filter(Boolean).slice(0, 2).map(esc).join('<br>');
        msg.innerHTML = note('bad', esc(r.error || '解析失败') + (why ? '<br>' + why : ''));
        return;
      }
      state.resumeLLM = useLLM.checked;
      state.resume = {
        uploaded: true, filename: r.filename, chars: r.chars, sha256: r.sha256,
        method: r.method, model: r.model, fields: r.fields, skills: r.skills || [],
        experiences: r.experiences || [], certificates: r.certificates || [],
        warnings: r.warnings || [], llm: r.llm || {},
      };
      prefillFromResume(r.fields || {});
      done('uploaded');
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

function prefillFromResume(fields) {
  const map = { name: 'name', school: 'school', major: 'major', degree: 'degree',
    grade: 'grade', graduation: 'graduation', phone: 'phone', email: 'email' };
  Object.keys(map).forEach(key => {
    const f = fields[key];
    if (f && f.value && !state.answers.identity[map[key]]) state.answers.identity[map[key]] = f.value;
  });
  syncAnswers();
}

async function resumeSummaryCard() {
  const r = state.resume;
  const labels = [['name', '姓名'], ['school', '学校'], ['major', '专业'], ['degree', '学历'],
    ['grade', '年级'], ['graduation', '毕业时间'], ['phone', '手机'], ['email', '邮箱']];
  const rows = labels.map(([key, label]) => {
    const f = (r.fields || {})[key] || {};
    const val = f.value ? esc(f.value) : '<span class="muted">未识别</span>';
    const tag = f.source === 'missing' ? '' : `<span class="tag info tiny">${f.source === 'resume_llm' ? '模型' : '规则'}</span>`;
    return `<div class="kv two"><span class="k">${label}</span><span class="v">${val}</span>${tag}</div>`;
  }).join('');
  const skills = (r.skills || []).map(s => `<span class="tag ok" title="${esc(s.evidence || '')}">${esc(s.name)}</span>`).join('');
  const exps = (r.experiences || []).map(x => `<li>${esc(x.text)}</li>`).join('');
  const warn = (r.warnings || []).length ? note('warn', r.warnings.map(esc).join('<br>')) : '';
  const html = `<div class="chat-card">
    <div class="cc-title">从简历里抽到这些</div>
    <div class="cc-sub">抽不到的不猜，只问缺的项。</div>
    ${rows}
    ${skills ? `<div class="sec-t">能力关键词</div><div class="chips">${skills}</div>` : ''}
    ${exps ? `<div class="sec-t">经历</div><ul class="explist">${exps}</ul>` : ''}
    ${warn}
    <div class="cc-actions">
      <button type="button" class="btn btn-p" data-act="ok">都对，继续</button>
      <button type="button" class="btn btn-g" data-act="edit">我要改一下</button>
    </div>
  </div>`;
  return makeCard(html, (root, done) => {
    root.querySelector('[data-act="ok"]').onclick = () => done('ok');
    root.querySelector('[data-act="edit"]').onclick = () => done('edit');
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
    <div class="cc-sub">选中一段作为主经历，匹配时优先看它。跳过则取第一段。</div>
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
    </div>
    <div class="cc-actions"><button type="button" class="btn btn-p" data-act="save">保存</button></div>
  </div>`;
  return makeCard(html, (root, done) => {
    root.querySelector('[data-act="save"]').onclick = () => {
      root.querySelectorAll('[data-k]').forEach(el => { state.answers.identity[el.dataset.k] = el.value.trim(); });
      if (!state.answers.identity.major) {   // 专业必填：清空了就拦住，不落一个空专业给后段
        const mi = root.querySelector('[data-k="major"]');
        try { mi.style.borderColor = '#b91c1c'; mi.focus(); } catch (e) {}
        return;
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
        <div class="cc-sub">只影响排序权重；不勾按默认。</div>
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
          <span>存到本机数据库，供后段匹配使用；取消则只在浏览器里生成。</span></label>
        <label class="check"><input type="checkbox" id="c-ack">
          <span>我明白：技能只按自述算，未核实。</span></label>
        <div class="cc-actions"><button type="button" class="btn btn-p" data-act="gen">生成画像 JSON</button></div>
      </div>`;
      const el = appendMsg('bot', html, 'wide');
      const root = el.querySelector('.bubble');
      state.awaiting = { step: null, botEls: [el], resolve: () => {} };
      state.awaitingEls = (state.awaitingEls || []).concat([el]);
      return new Promise(resolve => {
        root.querySelector('[data-act="gen"]').onclick = () => {
          if (!root.querySelector('#c-ack').checked) {
            const label = root.querySelector('#c-ack').closest('.check');
            label.classList.add('shake');
            setTimeout(() => label.classList.remove('shake'), 500);
            return;
          }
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

/* ---------------- 流程 ---------------- */

function hardFilterStep() {
  return fairStep('hard_filter', '有硬性要求吗？比如「只要南京」。', {
    allowCustom: true,
    optional: true,
    placeholder: '例如：只要南京 / 只看互联网 / 不要外企',
    hint: '会当硬条件直接删企业，不是降权。',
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
    hint: '选「不考虑」会把这批企业从名单里去掉。',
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

function buildFlow() {
  const flow = [];
  /* 身份信息：三项分开填、都可空。简历已经抽到专业的就不再问；
     抽不到专业时补问一次（学校 / 年级即使已有也照常回填，可改可空）。 */
  /* 身份信息：三项分开填，专业必填、学校年级可空。简历已经抽到专业的就不再问；
     抽不到专业时补问一次（学校 / 年级即使已有也照常回填，可改可空）。 */
  const _idNow = state.answers.identity || {};
  if (!state.resume) {
    flow.push(identityFieldsStep());
  } else if (!String(_idNow.major || '').trim()) {
    flow.push(identityFieldsStep({
      ask: '简历里没抽到专业，补一下（必填）。',
    }));
  }
  
  /* v15：简历已抽到经历时跳过「实习/竞赛/论文」追问，直接用简历里的。 */
  const _resumeExpN = (function(){ const r = state.resume || {};
    return ((r.experiences || []).length + (r.competitions || []).length
      + (r.papers || []).length) || (((r.extraction || {}).experiences) || []).length;
  })();
  fairSteps().forEach(step => { if (step.id === 'internship' && _resumeExpN > 0) return; flow.push(step); });
  /* v13：先问完经历和教培接受度，再让大模型据此推荐岗位 */
  flow.push(noMajorAcceptStep());
  flow.push(jobRecommendStep());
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
      const botEl = await say(step.ask);
      if (runId !== state.runId) return;
      const botEls = [botEl];
      state.awaitingEls = botEls.slice();

      let res;
      if (step.kind === 'card') {
        res = await step.render();
        if (runId !== state.runId) return;
        state.awaitingEls.filter(el => el !== botEl).forEach(el => botEls.push(el));
      } else {
        res = await waitAnswer(step, botEls);
        if (runId !== state.runId) return;
      }

      const summary = step.summary ? step.summary(res) : (res.label || res.value || '');
      const userEl = appendMsg('user', esc(summary));
      step.apply(res);
      state.history.push({ idx: i, els: [...botEls, userEl], step });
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
  const typing = appendMsg('bot', '<div class="bubble typing"><i></i><i></i><i></i></div>');
  await sleep(320);
  typing.remove();
  $('progress').textContent = '正在整理…';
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
    await say(note('bad', '生成失败：网络或服务异常。'), { fast: true });
    return;
  }
  if (!r.ok) { await say(note('bad', esc(r.error || '生成失败')), { fast: true }); return; }
  showDoc(r.document, r.saved);
}

/* 生成完 / 沿用上次画像，都走这里收尾。抽出来是为了让「直接用上次那份」跳过问卷后
   还能拿到同样的结果卡、下载按钮和完成态。 */
function showDoc(doc, saved) {
  state.generated = true;
  $('composer').classList.add('done');
  state.lastDoc = doc;
  state.lastSaved = !!saved;
  $('progress').textContent = '已完成';
  const meter = $('collection-meter');
  if (meter) {
    meter.value = meter.max;
    meter.hidden = false;
  }
  $('btn-back').disabled = true;
  disableComposer();
  $('hint').textContent = '画像已就绪，可以下载 JSON，或去匹配端看清单。';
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
  return true;
}

async function restoreCard(user, prof) {
  const doc = prof.document || {};
  const a = doc.answers || {};
  const who = (a.identity || {}).major || prof.persona || '未填专业';
  const when = prof.updated_at || '';
  const html = `<div class="chat-card">
    <div class="cc-title">找到你上次填的画像</div>
    <div class="cc-sub">专业 ${esc(who)} · 保存于 ${esc(when)} · 完整度 ${prof.completeness || 0}。不用从头再写一遍。</div>
    <div class="cc-actions">
      <button type="button" class="btn btn-p" data-act="reuse">直接用这份出清单</button>
      <button type="button" class="btn btn-g" data-act="edit">改几项再出</button>
      <button type="button" class="btn btn-g" data-act="fresh">重新填</button>
    </div>
  </div>`;
  return makeCard(html, function(root, done){
    root.querySelector('[data-act="reuse"]').onclick = function(){ done('reuse'); };
    root.querySelector('[data-act="edit"]').onclick = function(){ done('edit'); };
    root.querySelector('[data-act="fresh"]').onclick = function(){ done('fresh'); };
  });
}

async function editStoredCard(doc) {
  const a = (doc && doc.answers) || {};
  const id = a.identity || {};
  const fair = a.fair || {};
  const html = `<div class="chat-card">
    <div class="cc-title">改哪几项？其余照旧</div>
    <div class="cc-sub">只改这里列出的，岗位方向、经历、偏好都沿用上次那份。</div>
    <div class="grid g2" style="margin-top:8px">
      <div class="f"><label>专业</label><input data-k="major" type="text" maxlength="40" value="${esc(id.major || '')}"></div>
      <div class="f"><label>家乡 / 想留在哪</label><input data-k="home_city" type="text" maxlength="40" value="${esc(fair.home_city || '')}"></div>
    </div>
    <div class="f" style="margin-top:10px"><label>意向岗位方向</label><input data-k="direction" type="text" maxlength="120" value="${esc(a.direction_interest || '')}" placeholder="例如 工艺工程师 / 研发管培生"></div>
    <div class="f" style="margin-top:10px"><label>硬约束（可空）</label><input data-k="hard" type="text" maxlength="120" value="${esc(a.hard_filter || '')}" placeholder="例如 只要南京、不去教培"></div>
    <div class="cc-actions"><button type="button" class="btn btn-p" data-act="save">保存并重算</button></div>
  </div>`;
  return makeCard(html, function(root, done){
    root.querySelector('[data-act="save"]').onclick = function(){
      const get = k => root.querySelector('[data-k="' + k + '"]').value.trim();
      const major = get('major');
      if (!major) {
        const mi = root.querySelector('[data-k="major"]');
        try { mi.style.borderColor = '#b91c1c'; mi.focus(); } catch (e) {}
        return;
      }
      state.answers.identity.major = major;
      state.answers.major = major;
      state.answers.fair.home_city = get('home_city');
      state.answers.direction_interest = get('direction');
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
  const prefRows = (prefText ? `<div class="kv"><span class="k">偏好权重</span><span class="v">${esc(prefText)}（自述，合计 100）</span></div>` : '')
    + (empText ? `<div class="kv"><span class="k">企业类型</span><span class="v">${esc(empText)}（软偏好）</span></div>` : '')
    + (fair.home_city ? `<div class="kv"><span class="k">家乡城市</span><span class="v">${esc(fair.home_city)}（离家近参考）</span></div>` : '');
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
      <div class="eyebrow">fair_profile · 双选会最小画像</div>
      <h2>${esc((doc.summary && doc.summary.headline) || '画像')}</h2>
      <p class="muted small"><span class="mono">${esc(doc.fair_id)}</span> · ${esc(doc.generated_at)}
        · v${esc(doc.document_version)} · ${saved ? '<span class="tag ok">已存入本机</span>' : '<span class="tag unk">仅浏览器内</span>'}</p>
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

      <div class="sec-t">能力关键词（简历/自述，未核实）</div>
      <div class="chips">${skillChips}</div>

      <div class="sec-t">项目 / 实习经历</div>
      <ul class="explist">${expList}</ul>

      <div class="sec-t">兴趣 / 价值观</div>
      <div class="note"><span class="ic">i</span><div>${vSum > 0
        ? 'RIASEC 未施测，兴趣记为「未测量」；价值观按偏好权重收集（合计 100，自述，仅用于排序）。'
        : '本次未施测 RIASEC，兴趣记为「未测量」；价值观本次不收集，记为「未收集」。都不是低分。'}</div></div>

      ${missing ? `<div class="sec-t">还缺什么（影响后段匹配）</div><ul class="misslist">${missing}</ul>` : ''}
      ${warnings ? `<div class="sec-t">需要注意</div><div class="note warn"><span class="ic">⚠</span><div><ul class="misslist">${warnings}</ul></div></div>` : ''}
      <div class="sec-t">诚实性摘要</div>
      <div class="note ok"><span class="ic">✓</span><div>${honesty || '信息来自本人陈述与简历抽取；未做任何能力核实。'}</div></div>

      <div class="json-actions">
        <button type="button" class="btn btn-p" onclick="downloadJson()">下载 JSON</button>
        <button type="button" class="btn btn-g" onclick="copyJson()">复制 JSON</button>
        <button type="button" class="btn btn-g" onclick="location.reload()">再采一份</button>
        <span class="muted small" id="copy-msg"></span>
      </div>
      <details style="margin-top:14px"><summary>机器可读 · 完整 JSON（doc v${esc(doc.document_version)}）</summary>
        <pre class="out" id="json-out">${esc(JSON.stringify(doc, null, 2))}</pre></details>
    </div>
  </div>`;
}

function downloadJson() {
  if (!state.lastDoc) return;
  const blob = new Blob([JSON.stringify(state.lastDoc, null, 2)], { type: 'application/json' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `${state.lastDoc.fair_id || 'fair-profile'}.fair-profile.json`;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

async function copyJson() {
  if (!state.lastDoc) return;
  try {
    await navigator.clipboard.writeText(JSON.stringify(state.lastDoc, null, 2));
    const m = $('copy-msg'); if (m) m.textContent = '已复制到剪贴板';
  } catch (e) {
    const m = $('copy-msg'); if (m) m.textContent = '复制失败，请从下面的 JSON 手动选择';
  }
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
  $('status-t').textContent = Q.fair.llm_configured ? '模型可用（可增强抽取）' : '仅本地规则抽取';
  $('status').querySelector('.dot').className = 'dot ' + (Q.fair.llm_configured ? 'ok' : 'warn');
  $('ver').textContent = 'fair_doc ' + Q.fair.doc_version + ' · schema ' + Q.schema_version;
  // 构建戳：一眼区分「线上是不是最新页面」。客户端缓存/旧包排查全靠它。
  // 2026-12-11 21:56：拍照压缩+服务端兜底版。
  var bt = document.getElementById('build-tag');
  if (bt) bt.textContent = '页面 1212-0146';

  $('send').onclick = sendTyped;
  $('msg').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); sendTyped(); } });
  $('btn-back').onclick = goBack;
  $('btn-restart').onclick = () => location.reload();

  state.answers = blankAnswers();
  disableComposer();

  /* 登录用户：账号里已经有学校/专业，先带进第一屏；上次填过整份画像的，
     直接给「沿用 / 改几项 / 重填」三条路，省掉从头再问一遍。未登录流程不变。 */
  let _me = null;
  try { _me = await api('/api/auth/me'); } catch (e) {}
  if (_me && _me.ok && _me.login) {
    const u = _me.user || {};
    if (u.major || u.school) {
      state.answers.identity.major = u.major || '';
      state.answers.identity.school = u.school || '';
      if (u.major) state.answers.major = u.major;
      await say('学校和专业从你的账号里带出来了，不用再填。', { fast: true });
    }
    const prof = _me.profile;
    if (prof && prof.document) {
      const choice = await restoreCard(u, prof);
      if (choice === 'reuse') {
        applyStoredProfile(prof.document);
        await say('沿用上次那份，直接出清单。', { fast: true });
        showDoc(prof.document, true);
        return;
      }
      if (choice === 'edit') {
        applyStoredProfile(prof.document);
        await editStoredCard(prof.document);
        await generateProfile();
        return;
      }
      // 重新填：只保留账号带出来的学校专业，其余回到空白
      const carried = { major: state.answers.major || '',
                        school: state.answers.identity.school || '' };
      state.answers = blankAnswers();
      state.answers.major = carried.major;
      state.answers.identity.major = carried.major;
      state.answers.identity.school = carried.school;
      state.resume = null;
    }
  }

  await say('我是 CareerSafari。带上简历，写过的就不再问。');
  const choice = await startCard();
  if (choice === 'uploaded') {
    await say(`简历解析完了（${state.resume.method === 'rules+llm' ? '规则 + 模型' : '本地规则'}）。`, { fast: true });
    const action = await resumeSummaryCard();
    if (action === 'edit') await identityEditCard();
    const exps = state.resume.experiences || [];
    /* v15：不再弹「哪段经历最想让我们看」。多段自动取第一段，消息里说明清楚。 */
    if (exps.length) {
      state.answers.fair.flagship_experience = exps[0].text;
      await say('经历直接用简历里的（共 ' + exps.length
        + ' 段，匹配优先看第 1 段），不再重复问你。', { fast: true });
    }
  } else {
    await say('那我们直接开始。');
  }
  state.flow = buildFlow();
  updateProgress();
  runFlow(0);
}

init();
