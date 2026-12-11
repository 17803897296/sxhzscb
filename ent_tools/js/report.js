(function(){
const D = __TRI_DATA__;

/* MatchDecision hydration（2026-11-28）：payload 里决策只剩一份 decision 对象，
   这里在唯一入口把它展开成运行时视图。下游 state/reason/guard 等 31+ 处读取
   保持原样，既拿到单一权威来源，又不改任何展示逻辑。展开是纯函数式还原：
   同一 decision 展开两次结果相同，中文文案一字不改。 */
function hydrateDecision(rows){
  (rows||[]).forEach(function(r){
    if(!r.decision) return;   /* 兼容旧快照：已有平铺字段的照旧用 */
    var d=r.decision, by={};
    (d.reasons||[]).forEach(function(x){ (by[x.kind]=by[x.kind]||[]).push(x.text); });
    r.state=d.state;
    r.original_state=d.original_state;
    r.matched_jobs=(d.matched_jobs||[]).slice();
    r.original_matched_jobs=(d.original_matched_jobs||[]).slice();
    r.dropped_jobs=(d.rejected_jobs||[]).slice();
    r.reason=(by.primary&&by.primary[0])||'';
    r.check_notes=(by.note||[]).slice();
    r.verify_question=(by.verify&&by.verify[0])||'';
    r.provenance=Object.assign({},d.provenance||{});
    r.questions=(d.questions||[]).slice();
    r.guard={action:d.action||'none', bad_jobs:(d.masked_jobs||[]).slice(),
             display_jobs:(d.display_jobs||[]).slice(), ask_jobs:(d.ask_job_names||[]).slice(),
             note:(by.guard&&by.guard[0])||'', state_fix:!!d.state_fix,
             original_state:d.original_state};
  });
  return rows;
}
hydrateDecision(D.rows);
let BASE = D.rows, W0 = D.weights;
/* 2026-11-29：去掉离线运行。本地引擎 A/B/C 已整块删除，打分/判定恒走服务端。 */
// ORDER 已停用：名次只按排序分，岗位状态不再参与比较（见 recompute）
const WMAP = {岗位:'industry', 行业:'industry', 职责:'scale', 阶段:'scale',
              薪资:'scale', 人数:'scale', 城市:'city', 性质:'company_type',
              作息:'city', 证据:'scale'};
let injected=false, suppress=false, timer=null, lastSig='', filter='all';
let wOverride=null, visited=0, remainMin=210, currentRows=[], visitedSet={};
let feedback={}, sortMode='hit';            // v7：现场核实回流 + 展位动线排序（默认明确命中优先）
/* v11：完整报告是另一个页面（新标签 fair.html?detail=企业名）；列表页只显示两行摘要 */
const DETAIL_NAME = new URLSearchParams(location.search).get('detail') || '';
const DIM_LABEL={city:'城市条件',home:'离家近',company_type:'企业类型',
                 industry:'行业',scale:'企业规模档',
                 industry_status:'行业地位',growth:'成长性'};

__RULES_JS__


/* ---------- v6：同源服务下从服务端拉最新 payload ----------
   采集端写库 -> fair_ingest 重建 fair_payload.json -> 报告层换掉 BASE/W0，
   实现「学生提交画像 -> 匹配端报告换一份」的跨会话闭环。
   file:// 打开时不发请求（双击模式已于 2026-11-29 停用，页面顶部有拦截条）。 */
/* 服务端正在按新画像重算（或换画像预览没算出来）时，绝不展示排行：
   旧画像的名次一旦显示出来，学生就会当成新结果看（2026-11-29 用户明确要求
   「算不出来就不给看」）。三态：idle 正常 / busy 重算中 / failed 重算失败超时。 */
var COMPUTE_STATE='idle';
function showComputing(p){
  COMPUTE_STATE='busy';
  var el=document.getElementById('recompute-note');
  if(!el){
    el=document.createElement('div'); el.id='recompute-note';
    el.style.cssText='position:fixed;left:50%;top:14px;transform:translateX(-50%);z-index:9999;'
      +'background:#1f6feb;color:#fff;padding:9px 16px;border-radius:9px;font-size:13px;'
      +'box-shadow:0 2px 10px rgba(0,0,0,.25);max-width:90vw;text-align:center';
    document.body.appendChild(el);
  }
  el.textContent=(p&&p.note)?p.note:'正在按你的画像重算企业匹配，请稍候……';
}
function hideComputing(){ COMPUTE_STATE='idle'; var el=document.getElementById('recompute-note'); if(el) el.remove(); }

/* ---------- 按需语义补判：payload 没覆盖的意向，现场问一次大模型 ----------
   payload 的 intent_semantics 只覆盖**构建时那份生效画像**的意向。学生换画像 /
   现场新勾一个岗位后，前端拿不到映射，只能退回本地字面规则，报告里如实写
   「本地规则判定」。这里把缺的意向发给服务端补判（每个意向 3–10 秒），拿到后
   并进 D.intent_semantics 再重渲染。服务不可用 / 模型超时 → 保持文字未补判状态，
   不阻塞页面、不编结论。试过的意向记在 semTried 里，避免同一个意向反复打接口。 */
let semTried={}, semNoteTimer=null;
/* 语义服务基址。http(s) 页面一律同源取数（哪个端口就请求哪个端口，
   多实例 8102/8103 各自正确）；file:// 打开才回退本机 8102（兼容保留，
   双击模式已停用，正常入口一律同源取数），
   服务端已开 Access-Control-Allow-Origin: *。 */
const SEM_BASE=(function(){
  try{
    if(/^https?:$/.test(location.protocol)) return '';
  }catch(e){}
  return 'http://127.0.0.1:8102';
})();
/* 判定结果在本机存一份：换画像切回来、刷新页面都不用再等模型。 */
const SEM_LS='fair_sem_v1:';
function semLoad(x){
  try{
    const s=localStorage.getItem(SEM_LS+x);
    if(!s) return null;
    const v=JSON.parse(s);
    return (v && v.via==='llm' && (v.titles||[]).length) ? v : null;
  }catch(e){ return null; }
}
function semStore(x,v){ try{ localStorage.setItem(SEM_LS+x, JSON.stringify(v)); }catch(e){} }
function semMissing(intents){
  const out=[];
  (intents||[]).forEach(function(x){
    if(!x) return;
    const m=(D.intent_semantics||{})[x];
    if(m && m.via==='llm') return;
    const ls=semLoad(x);
    if(ls){ D.intent_semantics=D.intent_semantics||{}; D.intent_semantics[x]=ls; return; }
    if(semTried[x]) return;
    out.push(x);
  });
  return out;
}
function semNote(txt){
  let el=document.getElementById('sem-note');
  if(!txt){ if(el) el.remove(); return; }
  if(!el){
    el=document.createElement('div'); el.id='sem-note';
    el.style.cssText='position:fixed;left:50%;top:14px;transform:translateX(-50%);z-index:9998;'
      +'background:#0f766e;color:#fff;padding:7px 14px;border-radius:9px;font-size:12.5px;'
      +'box-shadow:0 2px 10px rgba(0,0,0,.2);max-width:90vw;text-align:center';
    document.body.appendChild(el);
  }
  el.textContent=txt;
  clearTimeout(semNoteTimer);
  semNoteTimer=setTimeout(function(){ const n=document.getElementById('sem-note'); if(n) n.remove(); },9000);
}
function ensureSemantics(intents){
  const miss=semMissing(intents);
  if(!miss.length) return;
  miss.forEach(function(x){ semTried[x]=1; });
  semNote('正在让大模型判定：'+miss.join('、')+'（每个约 3–10 秒）');
  function once(isRetry){
    fetch(SEM_BASE+'/api/fair/semantics',
          {method:'POST',headers:{'Content-Type':'application/json'},
           body:JSON.stringify({intents:miss})})
      .then(function(r){ if(!r.ok) throw new Error('HTTP '+r.status); return r.json(); })
      .then(function(j){
        const got=(j&&j.map)||{}; let n=0, names=[];
        Object.keys(got).forEach(function(k){
          if(got[k]&&(got[k].titles||[]).length){
            D.intent_semantics=D.intent_semantics||{};
            D.intent_semantics[k]=got[k]; semStore(k,got[k]); n++; names.push(k);
          }
        });
        if(n){ semNote('大模型已判定：'+names.join('、')); lastSig=''; render(); }
        else semNote('这次没问到大模型（'+((j&&j.failed&&j.failed.length)?j.failed.join('、'):'模型不可用')
                     +'），先按本地规则判定');
      })
      .catch(function(){
        if(!isRetry){ setTimeout(function(){ once(true); },900); return; }
        /* 如实说清楚是哪一步断了，别让学生以为是模型判成了这样。 */
        const host=SEM_BASE?SEM_BASE.split('//')[1]:location.host;
        semNote('连不上语义服务 '+host+'：这些意向先按本地规则判定。'
                +'要跑大模型，请在 ent_tools 目录启动 fair_server.py --port 8102');
      });
  }
  once(false);
}
window.__ensureSemantics=ensureSemantics;

/* 命中复核（按需）：页面按本地规则判成命中、但 payload 里没有复核结论的对子
   （现场新填意向 / 不在候选集），成批送服务端复核一次。
   只发「未复核」的对子，结果并进同一张 hit_verdicts；拿不到就保持「未复核」，
   不编结论、不阻塞首屏。服务端同样是「一次调用判一批 + pair 级缓存」。 */
var hvTried={};
function ensureVerify(pairs){
  const todo=[];
  (pairs||[]).forEach(function(p){
    const k=String(p[0])+'||'+String(p[1]);
    if(hvTried[k]) return;
    hvTried[k]=1;
    todo.push([p[0],p[1]]);
  });
  if(!todo.length||!SEM_BASE) return;
  fetch(SEM_BASE+'/api/fair/verify',{method:'POST',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({pairs:todo})})
    .then(function(r){ if(!r.ok) throw new Error('HTTP '+r.status); return r.json(); })
    .then(function(j){
      const v=(j&&j.verdicts)||{};
      const ks=Object.keys(v);
      if(!ks.length) return;
      D.hit_verdicts=D.hit_verdicts||{};
      ks.forEach(function(k){ D.hit_verdicts[k]=v[k]; });
      lastSig=''; render();
    })
    .catch(function(){ /* 复核失败：保持「未复核」标注，不改判、不编结论 */ });
}

function refreshFromServer(){
  if(!/^https?:$/.test(location.protocol)) return;
  var tries=0;
  function go(){
    fetch('/api/fair/payload').then(function(r){return r.json();}).then(function(p){
      /* 提交画像后服务端正在按新画像重算命中/排除，前端轮询直到算完，
         期间绝不把上一个学生的意向岗位结论当成当前结果展示。 */
      if(p && p.computing){
        showComputing(p);
        if(tries===0) render();          /* 立刻切到「算不出来不给看」的遮罩 */
        if(tries++<45) setTimeout(go,4000);
        else { COMPUTE_STATE='failed'; render(); }   /* 3 分钟还没算完：明说失败，不给旧榜 */
        return;
      }
      hideComputing();
      /* 必须同步 generated_at：否则 15 秒版本轮询会永远认为「数据已更新」，
         每轮都提示一次（甚至反复刷新），用户在匹配端看到的就是「一直刷」。 */
      if(p && p.generated_at) D.generated_at=p.generated_at;
      if(!p || !p.rows || !p.rows.length){ COMPUTE_STATE='failed'; render(); return; }
      D.rows=hydrateDecision(p.rows); D.weights=p.weights||D.weights; D.profile=p.profile||D.profile;
      D.stats=p.stats||D.stats; D.sources=p.sources||D.sources;
      /* 提交新画像后服务端会按新的 intended_jobs 重算语义映射；
         这里必须同步刷新，否则学生刚勾的岗位查不到映射、静默退化成字面匹配。 */
      if(p.intent_semantics) D.intent_semantics=p.intent_semantics;
      if(p.hard_filter) D.hard_filter=p.hard_filter;
      if(p.roster) D.roster=p.roster;
      if(p.active_fair_id) D.active_fair_id=p.active_fair_id;
      if(p.province_map) D.province_map=p.province_map;   /* 旧 PM 变量已死，只透传 */
      BASE=D.rows; W0=D.weights;
      lastSig=''; render();
    }).catch(function(){
      if(tries++<45){ setTimeout(go,4000); return; }
      /* 服务连不上 / 一直超时：同样不给旧榜，明确告知失败。 */
      COMPUTE_STATE='failed'; render();
    });
  }
  go();
}
window.__triRefresh=refreshFromServer;

/* ---------- 打分/判定全部走服务端 ----------
   payload 的 score/parts/questions/*_backend 都是 fair_bridge 预计算的终值，
   前端零重复计算（「打分双实现」就此收敛为服务端一份）。唯一剩下的动态
   场景是「换画像」：引擎已剥离，改 POST /api/fair/preview 让服务端按任意
   画像重算（不动生效画像），拿到行再合并渲染。离线全量变体已于 2026-11-29 移除。 */
function thinCalcOne(r,P){
  const matches=r.intent_matches_backend||[];
  return {score:(typeof r.score==='number')?r.score:(Number(r.score)||0),
          effective_weight:(typeof r.effective_weight==='number')?r.effective_weight:(Number(r.effective_weight)||0),
          parts:r.parts||[],
          /* verify 排在非 verify 之后、不占前 2 名额：先取非 verify 的前 2，再追加 verify */
          questions:(r.questions||[]).filter(function(q){return q.kind!=='verify';}).slice(0,2)
            .concat((r.questions||[]).filter(function(q){return q.kind==='verify';})),
          intent_hit:matches.map(function(m){return m.intent;}),
          intent_matches:matches,
          infer_matches:r.infer_matches_backend||[]};
}
var PREVIEW=null;          // {sig, byName, inflight}
function _psig(P){
  /* 换画像请求的指纹：意向/专业/家乡/权重任一变了都要重算 */
  return [P.major||'', (P.intended_jobs||[]).join('|'), P.home_city||'', P.region||'',
          Object.keys(P.weights||{}).map(function(k){return k+'='+P.weights[k];}).sort().join(','),
          JSON.stringify(P.city_rank||{}), JSON.stringify(P.company_type_rank||{}),
          JSON.stringify(P.industry_rank||{})].join('~');
}
function previewFromServer(P){
  const sig=_psig(P);
  const doc={fair_id:P.fair_id||'',
             identity:{major:P.major||''},
             answers:{intended_jobs:P.intended_jobs||[], tri_weights:P.weights||{},
                      city_rank:P.city_rank||{}, company_type_rank:P.company_type_rank||{},
                      industry_rank:P.industry_rank||{}, region:P.region||''},
             fair:{home_city:P.home_city||''}};
  PREVIEW={sig:sig, byName:{}, inflight:true};
  window.__previewState='requested';   /* 诊断探针 */
  semNote('换画像预览：正在让服务端按新画像重算全部分企业与打分……');
  fetch(SEM_BASE+'/api/fair/preview',{method:'POST',
        headers:{'Content-Type':'application/json'},
        body:JSON.stringify({document:doc})})
    .then(function(r){ if(!r.ok) throw new Error('HTTP '+r.status); return r.json(); })
    .then(function(j){
      if(!j||!j.ok) throw new Error(j&&j.error||'preview failed');
      const byName={};
      (j.rows||[]).forEach(function(rw){ byName[rw.name]=rw; });
      /* 新画像的语义映射并进 D，报告里「语义命中」的口径跟着换画像走 */
      if(j.intent_semantics&&Object.keys(j.intent_semantics).length){
        D.intent_semantics=D.intent_semantics||{};
        Object.keys(j.intent_semantics).forEach(function(k){ D.intent_semantics[k]=j.intent_semantics[k]; });
      }
      PREVIEW={sig:sig, byName:byName, inflight:false};
      window.__previewState='done rows='+(j.rows||[]).length;   /* 诊断探针 */
      semNote('换画像预览完成：已按服务端重算结果展示（生效画像未变）。');
      lastSig=''; render();
    })
    .catch(function(err){
      PREVIEW={sig:sig, byName:{}, inflight:false};
      window.__previewState='failed: '+(err&&err.message||err);   /* 诊断探针 */
      semNote('换画像预览失败（'+(err&&err.message||err)+'）：仍显示生效画像的结果。'
              +'薄页面打分走服务端，需要 fair_server 在线。');
    });
}

/* ---------- v7：现场「招 / 不招」核实结果 ----------
   本地缓存写 localStorage（重开页面仍在），同源服务同时写 fair_feedback 表并重建 payload。
   结果会反向修正企业端证据等级，形成 采集端→企业端→匹配端→现场→企业端 的闭环。 */
function loadFeedback(){
  try{ feedback=JSON.parse(localStorage.getItem('fair_feedback')||'{}')||{}; }catch(err){feedback={};}
  if(!/^https?:$/.test(location.protocol)) return;
  fetch('/api/fair/feedback').then(function(r){return r.json();}).then(function(j){
    if(j&&j.items&&Object.keys(j.items).length){ feedback=j.items; render(); }
  }).catch(function(){});
}
function saveFeedback(name,result){
  if(!name) return;
  feedback[name]={result:result,note:'',updated_at:new Date().toISOString().slice(0,19)};
  try{ localStorage.setItem('fair_feedback',JSON.stringify(feedback)); }catch(err){}
  visitedSet[name]=1; visited++; remainMin=Math.max(0,remainMin-1);
  if(/^https?:$/.test(location.protocol)){
    fetch('/api/fair/feedback',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({name:name,result:result})}).catch(function(){});
  }
  render();
}

/* 意向岗位 vs 企业真实岗位名：优先用大模型语义映射判定「是否符合」，
   模型没覆盖到时退回字面/关键词匹配。返回 [{intent, job, via, reason}]。
   jobTitles = 企业校招公告里的真实岗位名（不是模型预生成的 matched_jobs），
   这样报告里显示的命中岗位才和采集端勾选的岗位对得上。 */

function e(s){ return String(s==null?'':s).replace(/[&<>"']/g, function(c){
  return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); }
function short(s,n){ s=String(s||''); return s.length>n ? s.slice(0,n)+'…' : s; }
/* 对口理由逐对用「；」隔开，超长时在**对与对之间**截断：按字数硬切会把
   「供应链事业群管培生-工…」这种岗位名切断，读起来像数据坏了。 */
function shortAt(s,n){
  s=String(s||'');
  if(s.length<=n) return s;
  const i=s.lastIndexOf('；',n);
  return (i>n*0.5 ? s.slice(0,i) : s.slice(0,n))+'…';
}
function stateLabel(s){ return s==='hit'?'明确命中':s==='inferred'?'推断待核实':'不对口'; }

/* ---------- 现场重点 + 现场薪酬回流（2026-12-04） ----------
   两件事严格分开：
   ① 关注项（薪酬 / 作息）只决定报告突出显示什么、提问怎么排，不进 calcOne 的权重，
      否则「选了薪酬」会变成「薪酬权重变高」，等于偷偷改分；
   ② 现场薪酬由学生提交、项目组审核，只有审核通过的记录才对外显示，并注明
      「展位口述 · 学生转述」，与公开招聘来源分开，不混成一条证据。 */
var FIELD_LABEL={salary:'薪酬',schedule:'作息'};
var FIELD_API='/api/fair/field-feedback';
var publishedSalary={};       // 企业名 → 审核通过的现场记录[]
var publishedSig='';
var fieldOverride=null;       // {scope, fields} 本次会话内临时切换

function fieldScope(P){ return String((P&&P.fair_id)||''); }

function fieldPriorities(P){
  let f=(P&&Array.isArray(P.field_priorities))?P.field_priorities.slice():[];
  try{
    const saved=JSON.parse(localStorage.getItem('fair_field_priorities:'+fieldScope(P))||'null');
    if(Array.isArray(saved)) f=saved;
  }catch(err){}
  if(fieldOverride&&fieldOverride.scope===fieldScope(P)) f=fieldOverride.fields;
  return f.filter(function(k){ return Object.prototype.hasOwnProperty.call(FIELD_LABEL,k); })
          .filter(function(k,i,a){ return a.indexOf(k)===i; });
}

function fbAmount(x){
  const n=function(v){ return String(v).replace(/\B(?=(\d{3})+(?!\d))/g,','); };
  return n(x.amount_min)+(x.amount_min===x.amount_max?'':'–'+n(x.amount_max))
    +(x.pay_period==='year'?' 元/年':' 元/月');
}
function fbScope(x){
  const tax={before:'税前',after:'税后',unknown:'税前税后待确认'}[x.tax]||'';
  const pay={base:'仅基本工资',total:'含绩效或奖金',unknown:'构成待确认'}[x.pay_scope]||'';
  return [x.job,x.city,x.batch,tax,pay].filter(Boolean).join(' · ');
}

/* 一张卡第一屏只放三件事：本岗薪资、福利、培养。
   其余（来源、口碑、逐岗薪资、大模型判断依据）全部折叠——学生扫一眼要知道
   「这家给多少、有什么、怎么长」，不是读一份采集报告。 */
function _clue(r, names){
  const list = r.clues || [];
  for (let i = 0; i < names.length; i++){
    const hit = list.filter(function(x){ return x && x.field === names[i]; })[0];
    if (hit) return hit;
  }
  return null;
}

function _salaryTargets(r){
  const m = (r.salary_target_jobs || r.matched_jobs || []).filter(Boolean);
  const uniq = m.filter(function(v, i){ return m.indexOf(v) === i; });
  if (uniq.length) return uniq;
  const jt = r.job_titles || [];
  return jt.length === 1 ? jt : [];
}

function _coreSalary(r){
  const cands = _salaryTargets(r);
  const hit = function(job){ return !cands.length || cands.indexOf(job) >= 0; };
  const fieldRecs = (publishedSalary[r.name] || []).filter(function(x){ return hit(x.job); });
  /* 2026-12-06：招聘网站对隐藏薪资的岗位给的是 "**-**元" 这类脱敏占位，
     一个数字都没有。它被原样抓进了 salary_jobs，页面就当「本岗薪资」显示
     成 **，看着像坏数据。这里要求必须有数字才算薪资。 */
  const online = (r.salary_jobs || []).filter(function(j){
    return hit(j.title) && j.salary && /\d/.test(String(j.salary));
  });
  const answered = {};
  fieldRecs.forEach(function(x){ answered[x.job] = 1; });
  online.forEach(function(j){ answered[j.title] = 1; });
  const missing = cands.filter(function(t){ return !answered[t]; });
  if (fieldRecs.length) return {text: fbAmount(fieldRecs[0]), state: '现场已核实', tone: 'ok', job: fieldRecs[0].job};
  if (online.length) return {text: online[0].salary, state: '招聘来源', tone: 'ok', job: online[0].title};
  /* 2026-12-06：线索层（clues）里常有明确薪资——招聘会岗位表原文
     「电气工程师8000元/月」。以前「本岗薪资」只读 salary_jobs，这类企业
     明明有数却显示待确认，而下面折叠区的「岗位薪资」线索又写着 8000，
     前后矛盾。这里从线索兜底，抽出「岗位名 + 金额」。 */
  const cs = _clue(r, ['岗位薪资', '薪酬', '薪资']);
  if (cs && cs.value){
    const txt = String(cs.value);
    /* 常见写法：8000元/月、8000-11000元/月、8K-12K、12.8万-20.4万 */
    const m = txt.match(/([\u4e00-\u9fa5A-Za-z（）()]{2,16})\s*[:：]?\s*([\d,]+(?:\.\d+)?\s*[Kk]?(?:\s*[-~—至]\s*[\d,]+(?:\.\d+)?\s*[Kk]?)?)\s*(元|万|[Kk])?\s*\/?\s*(月|年)?/);
    if (m){
      const amount = (m[2] + ' ' + (m[3] || '')).trim() + (m[4] ? '/' + m[4] : '');
      return {text: amount, state: '招聘来源', tone: 'ok', job: m[1]};
    }
    return {text: short(txt, 34), state: '招聘来源', tone: 'ok', job: ''};
  }
  return {text: (missing.length ? missing.slice(0, 2).join('、') : '目标岗位') + ' 的薪酬',
          state: '待现场确认', tone: 'ask', job: ''};
}

function salaryFormHTML(r){
  const opts=(r.job_titles||[]).slice(0,30).map(function(t){
    return '<option value="'+e(t)+'">'+e(t)+'</option>';
  }).join('');
  const today=new Date().toISOString().slice(0,10);
  return '<form class="fform" data-fb-form hidden data-company="'+e(r.name)+'">'
   + '<div class="frow"><label>岗位<select name="job" required>'+(opts||'<option value="">（这家没有岗位名，请从完整报告进入）</option>')+'</select></label>'
   + '<label>工作城市<input name="city" required maxlength="40" value="'+e(r.city||'')+'"></label></div>'
   + '<div class="frow"><label>招聘批次<input name="batch" required maxlength="48" placeholder="如 2026 秋招 / 补录"></label>'
   + '<label>双选会日期<input name="event_date" type="date" required value="'+today+'"></label></div>'
   + '<div class="frow"><label>月薪下限（元）<input name="amount_min" type="number" min="1" max="99999999" required></label>'
   + '<label>月薪上限（元）<input name="amount_max" type="number" min="1" max="99999999" required></label></div>'
   + '<div class="frow"><label>周期<select name="pay_period"><option value="month">月薪</option><option value="year">年薪</option></select></label>'
   + '<label>税前 / 税后<select name="tax"><option value="before">税前</option><option value="after">税后</option><option value="unknown">不确定</option></select></label></div>'
   + '<div class="frow"><label>金额包含<select name="pay_scope"><option value="base">仅基本工资</option><option value="total">含绩效或奖金</option><option value="unknown">不确定</option></select></label>'
   + '<label>备注（仅项目组可见）<input name="note" maxlength="240"></label></div>'
   + '<div class="frow fsub"><button type="submit">提交，等待审核</button>'
   + '<button type="button" data-fb-close>取消</button>'
   + '<span class="fmsg" data-fb-msg></span></div>'
   + '</form>';
}

function _verdictLine(r){
  /* 2026-12-09 用户口径：不排除就全按「明确命中」算——不再标有限对口，
     也不再挂「口径分歧」；两层判断仍留在 payload（biz_recheck / xcheck）里备查。 */
  const st = stateLabel(r.state);
  const _xcTag = '';
  const h = (r.hits || []).filter(Boolean);
  if (h.length){
    const n = r.hit_total || h.length;
    return st + ' · 命中「' + short(h[0], 22) + '」' + (n > 1 ? '等 ' + n + ' 个岗位' : '') + _xcTag;
  }
  if (r.state === 'inferred'){
    const inf = (r.inferred_jobs || []).filter(Boolean).slice(0, 2);
    if (inf.length) return st + ' · 按主营推断「' + inf.join('、') + '」，现场核实' + _xcTag;
    const ask = (r.ask_jobs || []).map(function(a){ return a && a.job; }).filter(Boolean).slice(0, 2);
    if (ask.length) return st + ' · 大类岗「' + ask.join('、') + '」，方向待核实' + _xcTag;
  }
  return st + _xcTag;
}

function coreBlockHTML(r, P){
  const pri = fieldPriorities(P);
  const chips = Object.keys(FIELD_LABEL).map(function(k){
    const on = pri.indexOf(k) >= 0;
    return '<button type="button" class="fchip' + (on ? ' on' : '') + '" data-focus-toggle="' + k
      + '" aria-pressed="' + on + '">' + FIELD_LABEL[k] + '</button>';
  }).join('');

  const salary = _coreSalary(r);
  const rows = [];
  rows.push({label: '本岗薪资', text: salary.text, state: salary.state,
             tone: salary.tone, sub: salary.job && salary.state === '招聘来源' ? salary.job : ''});

  const wel = _clue(r, ['福利']);
  rows.push({label: '福利', text: wel ? short(wel.value, 58) : '公告里没写具体福利',
             state: wel ? '原文' : '待现场确认', tone: wel ? 'ok' : 'ask'});

  const grow = _clue(r, ['培养与晋升']);
  rows.push({label: '培养', text: grow ? short(grow.value, 58) : '没查到培养与晋升通道',
             state: grow ? '原文' : '待现场确认', tone: grow ? 'ok' : 'ask'});

  if (pri.indexOf('schedule') >= 0){
    const rest = _clue(r, ['口碑·工作强度', '作息']);
    rows.push({label: '作息', text: rest ? short(rest.value, 58) : '双休与加班安排',
               state: rest ? '已有线索' : '待现场确认', tone: rest ? 'ok' : 'ask'});
  }

  const rowHTMLs = rows.map(function(x){
    return '<div class="core-row"><b>' + e(x.label) + '</b>'
      + '<span>' + e(x.text)
      + (x.sub ? ' <em>' + e(x.sub) + '</em>' : '') + '</span>'
      + '<i class="' + (x.tone || '') + '">' + e(x.state) + '</i></div>';
  }).join('');

  const recs = (publishedSalary[r.name] || []);
  const clueTotal = (r.clues || []).length;
  return '<div class="core">'
   + '<div class="core-h"><b>这家给什么</b><span class="focus-chips">' + chips + '</span>'
   +   '<button type="button" class="fbtn" data-fb-open="' + e(r.name) + '">记录现场答案</button></div>'
   + rowHTMLs
   + (recs.length ? '<div class="focus-recs"><div class="focus-sub">已审核的现场薪酬 · '
       + recs.length + ' 条</div>' + recs.map(function(x){
         return '<div class="frec"><b>' + e(fbAmount(x)) + '</b><span>' + e(fbScope(x)) + '</span>'
           + '<i>' + e(x.event_date) + ' · 展位口述 · 学生转述</i></div>';
       }).join('') + '</div>' : '')
   + (clueTotal ? '<div class="core-more">另有 ' + clueTotal + ' 条补充信息（住宿、落户、口碑、'
       + '逐岗薪资原文等）在下方「补充信息与出处」里，需要核对时再展开。</div>' : '')
   + salaryFormHTML(r)
   + '</div>';
}

function loadPublishedSalary(){
  if(!/^https?:$/.test(location.protocol||'')) return;   // 本地双击打开时没有服务端
  fetch(FIELD_API,{cache:'no-store'}).then(function(res){
    if(!res.ok) throw new Error('HTTP '+res.status);
    return res.json();
  }).then(function(d){
    if(!d||!d.ok||!Array.isArray(d.items)) return;
    const sig=JSON.stringify(d.items);
    if(sig===publishedSig) return;
    publishedSig=sig;
    const g={};
    d.items.forEach(function(x){ (g[x.company]=g[x.company]||[]).push(x); });
    publishedSalary=g;
    if(injected) render();          // 数据变了才重绘，避免自触发
  }).catch(function(){ /* 读不到就保持上一次的结果，下一轮再试 */ });
}

function fbMsg(form,txt){
  const el=form.querySelector('[data-fb-msg]');
  if(el) el.textContent=txt||'';
}

function fbSubmit(form){
  const body={};
  new FormData(form).forEach(function(v,k){ body[k]=v; });
  body.company=form.getAttribute('data-company')||'';
  body.amount_min=Number(body.amount_min); body.amount_max=Number(body.amount_max);
  body.submission_id=(window.crypto&&crypto.randomUUID)?crypto.randomUUID()
    :('fb-'+Date.now()+'-'+Math.random().toString(16).slice(2));
  if(!body.amount_min||!body.amount_max){ fbMsg(form,'请填写金额上下限。'); return; }
  if(body.amount_max<body.amount_min){ fbMsg(form,'上限应不小于下限。'); return; }
  const btn=form.querySelector('button[type=submit]');
  if(btn) btn.disabled=true;
  fbMsg(form,'提交中…');
  fetch(FIELD_API,{method:'POST',headers:{'Content-Type':'application/json'},
                   body:JSON.stringify(body)})
   .then(function(res){ return res.json().then(function(j){ return {ok:res.ok,j:j}; }); })
   .then(function(r){
     if(btn) btn.disabled=false;
     if(!r.ok||!r.j||!r.j.ok){ fbMsg(form,(r.j&&r.j.error)||'提交失败，请重试。'); return; }
     form.reset(); form.hidden=true;
     fbMsg(form,'已提交（编号 '+r.j.id+'），等待项目组审核；审核通过后其他同学才能看到。');
   })
   .catch(function(){ if(btn) btn.disabled=false; fbMsg(form,'网络不通，未提交成功。'); });
}

function bindFieldUI(){
  if(window.__fieldUI) return;
  window.__fieldUI=1;
  document.addEventListener('click',function(ev){
    const el=ev.target&&ev.target.closest?ev.target.closest('[data-focus-toggle],[data-fb-open],[data-fb-close]'):null;
    if(!el) return;
    if(el.hasAttribute('data-focus-toggle')){
      const P=getProfile(), k=el.getAttribute('data-focus-toggle');
      let f=fieldPriorities(P);
      f=f.indexOf(k)>=0?f.filter(function(x){ return x!==k; }):f.concat([k]);
      fieldOverride={scope:fieldScope(P),fields:f};
      try{ localStorage.setItem('fair_field_priorities:'+fieldScope(P),JSON.stringify(f)); }catch(err){}
      render();
      return;
    }
    if(el.hasAttribute('data-fb-open')){
      const sec=el.closest('.core');
      const form=sec&&sec.querySelector('[data-fb-form]');
      if(form){ form.hidden=!form.hidden; if(!form.hidden) form.scrollIntoView({block:'nearest'}); }
      return;
    }
    if(el.hasAttribute('data-fb-close')){
      const form=el.closest('[data-fb-form]');
      if(form) form.hidden=true;
    }
  });
  document.addEventListener('submit',function(ev){
    const form=ev.target&&ev.target.closest?ev.target.closest('[data-fb-form]'):null;
    if(!form) return;
    ev.preventDefault();
    fbSubmit(form);
  });
}

/* 「只有大类岗 ask」的企业（2026-11-17 用户定口径）：没有真实命中、没有推断
   命中，仅靠无方向的管培生/储备干部 ↔ 具体意向撑着——照常显示但全部后置
   到队尾。管培生↔管培生（意向本身是大类）算真命中，不进这条；有其他命中的
   企业也不进这条。 */
function onlyAsk(r){
  return r.state!=='hit'
    && !(r.infer_matches&&r.infer_matches.length)
    && !!(r.ask_jobs&&r.ask_jobs.length);
}
/* ---------- 复检分层（2026-11-18 用户定的规矩） ----------
   起因：材料专业榜单第 1 名是家半导体企业，它按行业推断出来的对口，复检
   判的却是「行业码有限对口，只放通用职能岗」——复检自己都没确认对口，却
   凭城市/性质/行业地位攒的 85.2 分压过一堆有真实岗位名单的企业。
   用户原话：「推断有岗命中的正常排，而是复检判断有限对口的这个，复检失效
   了，他不确定的往后排，正常的没岗位推断的，和我的方向一致，岗位一致，
   那就正常排」。

   所以分层依据是**复检结论**，不是「有没有岗位名」：
   0 正常     —— code_core / name_dir / 没有复检结论。推断来的也算，
                 只要方向和岗位对得上。
   1 不确定   —— code_edge（有限对口）/ code_out（不是这个方向）/
                 biz_other（主营是别的行业）：复检没能确认，往后排。
   2 管培生类 —— 看得见的岗全是管培生/储备干部/轮岗，垫最后。

   **必须与后端 fair_bridge.rank_tier() 逐条同规则**，否则页面自己重排
   一遍之后，同一家企业前后端名次会对不上。 */
const GENERIC_ROLE=['管培','培训生','储备干部','储干','储备生','轮岗','校招生','见习'];
/* 2026-12-09 用户口径：不排除就全按明确命中算——code_edge 不再单独下沉，
   只留 code_out / biz_other（这两种本就不会进榜）。 */
const UNCERTAIN_RECHECK=['code_edge','code_out','biz_other'];
const CONFIRMED_RECHECK=['code_core','name_dir'];
function isGenericRole(t){
  t=String(t==null?'':t).trim();
  if(!t) return false;
  return GENERIC_ROLE.some(function(g){ return t.indexOf(g)>=0; });
}
/* 推断态、却一条岗位证据都没有（2026-11-18 用户实测：榜上第 2 名茶饮、第 5 名
   跨境电商、第 7/8 名教育机构、第 12 名人事考试中心，卡片上只有「推断待核实」
   四个字）。判据与后端 fair_bridge._no_job_evidence 逐条同源。 */
function noJobEvidence(r){
  if(r.state==='hit') return false;
  if((r.intent_matches||[]).length||(r.infer_matches||[]).length) return false;
  if((r.intent_matches_backend||[]).length||(r.infer_matches_backend||[]).length) return false;
  if((r.ask_jobs||[]).length||(r.hits||[]).length||(r.dir_hit_jobs||[]).length) return false;
  return CONFIRMED_RECHECK.indexOf(String((r.biz_recheck||{}).code||''))<0;
}
function fitTier(r){
  const js=(r.matched_jobs||[]).map(function(j){
    return String(j&&j.title?j.title:j||'').trim();
  }).filter(Boolean);
  if(js.length && js.every(isGenericRole)) return 2;
  const code=String((r.biz_recheck||{}).code||'');
  if(UNCERTAIN_RECHECK.indexOf(code)>=0) return 1;
  if(noJobEvidence(r)) return 3;
  return 0;
}
/* groupTitle 已删（2026-11-17 死代码清理）：无任何调用方，分组标题由 render
   按 state 直出。 */

/* ---------- 采集端：读学生当前画像 ---------- */
function getProfile(){
  let p=null;
  /* 画像也可以直接从地址栏带进来：?p=<base64(JSON)>。
     测试页「用这套画像看排行」走的是这条路——不写 localStorage、不依赖服务端，
     同源页面打开就能看（之前用绝对路径 /fair.html + localStorage，服务一停就白屏）。
     双击本地 html 的路径已于 2026-11-29 停用。 */
  try{
    const m=/[?&]p=([^&]+)/.exec(location.search||'');
    if(m){
      const bin=decodeURIComponent(m[1]);
      const txt=decodeURIComponent(escape(atob(bin)));
      p=JSON.parse(txt);
    }
  }catch(err){}
  if(!p){ try { p=JSON.parse(localStorage.getItem('fair_profile')||'null'); } catch(err){} }
  const a=(p&&p.answers)||{}, f=(p&&p.fair)||{}, id=(p&&p.identity)||{};
  let w=a.tri_weights;
  if(!w||!Object.keys(w).length) w=W0;
  if(wOverride) w=wOverride;
  return {
    major:id.major||D.profile.major||'管理科学与工程',
    intended_jobs:(a.intended_jobs&&a.intended_jobs.length)?a.intended_jobs:(D.profile.intended_jobs||[]),
    /* 2026-11-29：去掉 ||'南京' 兜底。后端 profile_from 已改空就是空，前端若还在这里
       补「南京」，换画像请求体（下方 fair.home_city）会把空家乡送成南京，南京企业照样
       吃 +8，等于后端白改。空家乡就记 0，展示也如实留空。 */
    home_city:f.home_city||a.home_city||D.profile.home_city||'',
    region:a.region||D.profile.region||'',
    weights:w,
    field_priorities:(Array.isArray(a.field_priorities)?a.field_priorities:[]),
    city_rank:a.city_rank||RULES.city_rank_def,
    company_type_rank:a.company_type_rank||RULES.ct_rank_def,
    industry_rank:a.industry_rank||RULES.ind_rank_def,
    sem:D.intent_semantics||{},
    fair_id:(p&&p.fair_id)||D.active_fair_id||'（尚未生成画像，用默认画像演示）',
    is_live:!!(p||D.active_fair_id),
    is_session:!!p,
    is_server:(!p&&!!D.active_fair_id),
    saved_to_db:!!(p&&p.saved_to_db),
    db_fair_id:(p&&p.saved_to_db&&p.saved_to_db.fair_id)||(D.active_fair_id||'')
  };
}

/* ---------- 匹配端：按当前画像实时重算 ---------- */
function calcOne(r,P){
  /* 打分恒走服务端：payload 的 score/parts/questions/裁决都是 fair_bridge
     预计算的终值，前端零重算（本地引擎删除后服务端是唯一实现）。 */
  return thinCalcOne(r,P);
}



/* 同一份画像判定：只看内容（专业 / 意向岗位 / 五项权重），不看 fair_id。
   原先只比 fair_id，而用户自己的 event_id 和服务端 active_fair_id 天然不同，
   同一份画像也会被判成"换了画像"——于是每开一次「完整报告」（新标签页）都要
   现场 POST 一次 /api/fair/preview，白等好几秒，标记还全落到「不对口」上
   （2026-12-09 用户实测）。改成按内容比，一致就直接用 payload 的结论。 */
function _pvW(o){
  const k=Object.keys(o||{}).sort();
  return k.map(function(x){return x+':'+(+o[x]||0);}).join(',');
}
function profileSameAsServer(P){
  const pf=(D.profile||{});
  if(String(P.major||'')!==String(pf.major||'')) return false;
  if((P.intended_jobs||[]).join('|')!==((pf.intended_jobs)||[]).join('|')) return false;
  /* 权重只在两边都拿得到时才比：payload 里的 weights 与画像文档里的 tri_weights
     键名一致但来源不同，缺一边就当作一致，不要因为读不到又把整榜判成"换了画像"。 */
  const a=_pvW(P.weights), b=_pvW(D.weights);
  if(a && b) return a===b;
  return true;
}
function isCustomProfile(P){
  return !!(P && P.fair_id && D.active_fair_id
            && String(P.fair_id)!==String(D.active_fair_id))
         && !profileSameAsServer(P);
}

function recompute(P){
  /* 换了画像（本地切换测试画像 / 学生现场改勾选）时，payload 里的 state 与
     matched_jobs 是按**上一个画像**算好冻住的。不重算就会出现「换专业后
     明确命中还是 24 家」——分数变了、命中口径没变，是假结果。
     这里用与后端同源的规则重算（parity 测试盯的就是这两套规则的一致性），
     并把原因文案改成按当前意向描述，不冒用服务端结论。 */
  const _custom = isCustomProfile(P);
  const rows=BASE.map(function(r){
    const c=calcOne(r,P);
    const x=Object.assign({}, r, c);
    if(_custom){
      /* 薄变体：引擎已剥离，换画像改走服务端预览。拿到 PREVIEW 前先用
         服务端冻结值渲染（如实展示，不本地重算冒充）。 */
      const pv=(PREVIEW&&PREVIEW.sig===_psig(P))?(PREVIEW.byName[r.name]||null):null;
      if(pv){
        /* /api/fair/preview 返回的行与 payload 同形状：判定在 decision.state，
           行上没有顶层 state。此前只读 pv.state，拿到 undefined，stateLabel()
           一律回「不对口」——换画像预览时整榜全是不对口（2026-12-09 用户实测）。
           这里优先读 decision.state，两级都取不到才保留原值。 */
        const _pvd=(pv.decision||{});
        x.state=pv.state||_pvd.state||x.state;
        x.matched_jobs=pv.matched_jobs||_pvd.matched_jobs||[];
        x.intent_hit=(pv.intent_matches||[]).map(function(m){return m.intent;});
        x.intent_matches=pv.intent_matches||[];
        x.infer_matches=pv.infer_matches||[];
        x.level_blocked=pv.level_blocked||[]; x.ask_jobs=pv.ask_jobs||[];
        x.score=pv.score; x.parts=pv.parts||[];
        x.questions=(pv.questions||[]).filter(function(q){return q.kind!=='verify';}).slice(0,2)
          .concat((pv.questions||[]).filter(function(q){return q.kind==='verify';}));
        x.reason=pv.reason; x.infer_notice=pv.infer_notice;
        x.state_recalc=true;
        if(pv.check_notes) x.check_notes=pv.check_notes;
      } else {
        x.preview_pending=true;
      }
    }

    const fb=feedback[r.name];            // v7：现场核实优先于模型推断
    if(fb){
      x.feedback=fb;
      if(fb.result==='yes'){
        if(x.state==='inferred') x.state='hit';
        x.check_notes=(x.check_notes||[]).concat(['现场已确认招此岗位，推断升级为明确命中']);
        x.infer_notice='';
        x.questions=(x.questions||[]).filter(function(q){return !q.infer;});
      }
    }
    return x;
  });
  rows.sort(function(a,b){
    // 名次规则（2026-11-18 改）：先看「对口有多少实据」，层内才比分数。
    // 旧口径「名次只由排序分决定」（2026-11-13）会让没有对口岗位的推断企业
    // 凭 85.2 分排到有实岗的企业前面——材料专业那家半导体公司就是这么来的。
    // 排序分只衡量城市/性质/行业地位，本来就不含岗位匹配度，不能跨层压人。
    // 与后端 fair_bridge.assemble() 的排序键逐条同规则。
    const an=(feedback[a.name]||{}).result==='no'?1:0;
    const bn=(feedback[b.name]||{}).result==='no'?1:0;
    const fn=function(x){return x.fit==='no'&&x.biz_fit&&x.biz_fit.via==='llm'
        &&x.state==='inferred'&&!x.state_recalc?1:0;};
    const afn=fn(a), bfn=fn(b);
    const ao=onlyAsk(a)?1:0, bo=onlyAsk(b)?1:0;
    const at=fitTier(a), bt=fitTier(b);
    /* 细分产业带（2026-11-18）：行业枚举里「医药」只有一格，但生物对的是生物药、
       化学对的是原料药与制剂。同层内先把同一条产业带聚在一起，再比分数。
       不分带的专业全是 0，等于规则不变。与后端 fair_bridge.sector_rank 同规则。 */
    const as=(a.sector&&a.sector.rank!=null)?a.sector.rank:0;
    const bs=(b.sector&&b.sector.rank!=null)?b.sector.rank:0;
    const ah=a.state==='hit'?0:1, bh=b.state==='hit'?0:1;
    return (an-bn) || (afn-bfn) || (at-bt) || (ao-bo) || (as-bs) || (b.score-a.score) || (ah-bh)
        || String(a.booth||'999').localeCompare(String(b.booth||'999'))
        || a.name.localeCompare(b.name);
  });
  rows.forEach(function(r,i){
    r.rank=i+1;
    r.next=rows[i+1]?rows[i+1].name:'';
    // 与后端 rank_reason 同口径：先说复检分层，再给分数。
    const _st=({hit:'明确命中（有真实 JD）',inferred:'推断命中，待现场核实',miss:'无对口岗位'})[r.state];
    const _t=fitTier(r);
    const _tier=_t===1 ? ({
        code_edge:'复核备注：只放通用职能岗，不算确定对口',
        code_out:'行业码复核：与你的方向不交叉，不算对口',
        biz_other:'行业码复核：主营是别的行业，不算对口'
      }[String((r.biz_recheck||{}).code||'')]
        || '复核备注：'+String(((r.biz_recheck||{}).label)||'仅通用职能岗').replace('有限对口','仅通用职能岗')+'，不算确定对口')
      : (_t===2 ? '只看得见管培生类岗位，不算对口'
      : (_t===3 ? '只按行业推断，没有任何岗位证据（不当作对口）' : '对口（'+_st+'）'));
    r.rank_reason='第 '+(i+1)+' 位：'+_tier+' / 排序分 '+r.score;
    const fb=feedback[r.name];
    if(fb&&fb.result==='yes') r.rank_reason+='；现场已确认招，推断升级为明确命中';
    if(fb&&fb.result==='no') r.rank_reason+='；现场确认不招，已顺延（保留在队尾供核对）';
    if(r.fit==='no'&&r.biz_fit&&r.biz_fit.via==='llm'&&r.state==='inferred'&&!r.state_recalc)
      r.rank_reason+='；主营方向与你的意向不交叉，已顺延到队尾';
    if(onlyAsk(r)) r.rank_reason+='；仅「管培生/储备干部」大类岗待问方向，已后置';
    /* 细分产业带：同一条带上先排，理由要能念出来（「这家是化学药，隔一层」），
       否则学生看不出为什么同分的两家一前一后。与后端 assemble 同口径。 */
    if(r.sector&&r.sector.band&&r.sector.rank!=null)
      r.rank_reason+='；细分 '+(r.sector.why||r.sector.band);
  });
  /* 薄变体：有行等待换画像预览且没有进行中的请求 → 触发一次 */
  if(P && !(PREVIEW&&PREVIEW.inflight)
     && rows.some(function(r){return r.preview_pending;})) previewFromServer(P);
  return rows;
}

/* ---------- 报告内容（复用原 CSS 类） ---------- */
/* 2026-11-29：trustBadge（高/中/低三档）已删。
   理由：三档既不影响排名，又与岗位来源权威度无关（校招公告能是 medium、
   websearch 能是 high），low 的串用判定多由系统自补推断岗通用名撞车造成。
   改为「现场要确认的」区块里按类型（缺口/推断/核实/追问/大类）显著标出，
   具体 note 仍留在事实校验块，用户自己判断。 */
function fbBadge(r){
  const fb=feedback[r.name];
  if(!fb) return '';
  return fb.result==='yes'
    ? '<span style="color:#0f9960;font-weight:650">✓ 现场确认招（已升级）</span>'
    : '<span style="color:#c0392b;font-weight:650">✗ 现场确认不招（已顺延）</span>';
}
/* 补充信息 · 原文与出处（2026-11-24 用户要求）：把线索层里四类新拆出的维度
   （落户与补贴 / 培养与晋升 / 住宿与通勤 / 招聘流程线索）单独成块，其余线索
   （福利 / 企业背景 / 经营健康度 / 薪资口径）折叠在后。
   **只展示、不参与打分**：calcOne 不读 r.clues，名次与上一版逐位一致。
   每条尽量带真实采集来源 URL；原文没有出处的如实标「无出处」，不编造。
   2026-11-25：抽成顶层函数，完整报告与「榜外企业档案页」共用。 */
const _CLUE_TOP=['落户与补贴','培养与晋升','住宿与通勤','招聘流程线索'];
/* 第二优先：口碑 / 薪资 / 福利 / 风险这类学生真会看的，也展开（排在四类之后）。
   2026-11-25：新增职Q结构化 7 字段（综合评分 + 6 个口碑主题），以及风险类关键词匹配。 */
const _CLUE_KEY=['员工口碑','面试体验','员工自曝工资','薪酬概况','校招薪资','岗位薪资',
  '福利待遇','企业荣誉','业务规模(企业自述)','出海进展','经营健康度(风险提示)','口径差异提示',
  '职Q综合评分','口碑·薪酬福利','口碑·成长发展','口碑·团队氛围',
  '口碑·工作强度','口碑·稳定与试用','口碑·后勤保障',
  /* 2026-11-29：双休/五险一金/加班是学生最关心的福利项，之前落在 rest 被二次折叠，
     完整报告里看不到。提到展开层，字段值照 evidence 原文精确匹配。 */
  '福利标签(双休作息)','福利标签(五险一金)','福利标签(加班)','福利标签(年终奖)',
  '福利标签(带教培训)','福利标签(餐补房补交通)',
  '经营效益'];  /* 2026-11-25：营收/净利/毛利率等同比数字，从带URL原文抽取 */
/* 风险类字段名有 22 种变体（经营健康度(负面/预警)/财务风险(负面)/裁员信号…），
   用关键词匹配，避免硬编码漏掉。只展开负向/风险，正向的"稳健/增长/正面"仍留折叠。 */
const _isRiskField=function(f){
  return /负面|承压|风险|监管|裁员|违规|现金流预警|预警|亏损|债务|杠杆|回款/.test(String(f||''))
    && !/正面|稳健|增长|风险化解|监管指标稳健|改善|扭亏/.test(String(f||''));
};
const _CLUE_SKIP=['city','nature','industry','scale_tier','work_cities',
  'segment','segment_leader','matched_jobs','rank_hits','growth_hits','growth_tier'];
function cluesHTML(r){
  const all=((r&&r.clues)||[]).filter(function(c){
    return c && c.field && c.value && String(c.value).trim();
  });
  if(!all.length) return '';
  const line=function(c){
    /* 薪资类且来源是平台在招岗：明说口径，不让社招行情冒充校招薪资 */
    const plat=/薪|薪酬|收入|定薪/.test(String(c.field||''))
      && (/智联|前程|猎聘|BOSS|boss|58同城/.test(String(c.field||'')) || _isPlatUrl(c.url));
    return '<div class="job-req" style="margin:3px 0">· <b>'+e(c.field)+'</b>：'
      +e(short(c.value,140))
      +(c.url?'　<a href="'+e(c.url)+'" target="_blank" rel="noopener">出处 ↗</a>'
            :'　<span style="color:#98a2b3;font-size:11.5px">无出处</span>')
      +(plat?'　<span style="color:#8b6d1f;font-size:11.5px">平台在招岗（社招为主）</span>':'')+'</div>';
  };
  const _isTop=function(c){return _CLUE_TOP.indexOf(c.field)>=0;};
  const _isKey=function(c){return _CLUE_KEY.indexOf(c.field)>=0 || _isRiskField(c.field);};
  const top=all.filter(_isTop);
  const key=all.filter(function(c){return _isKey(c)&&!_isTop(c);});
  const rest=all.filter(function(c){
    return !_isTop(c) && !_isKey(c) && _CLUE_SKIP.indexOf(c.field)<0;
  });
  if(!top.length && !key.length && !rest.length) return '';
  return '<div class="job-req" style="font-weight:700;margin-top:8px">补充信息 · 原文与出处'
    +'<span style="font-weight:400;color:#7b8492;font-size:11.5px">'
    +'（落户补贴 / 培养带教 / 住宿通勤 / 招聘流程 / 职Q评分口碑 / 经营效益 / 风险提示 —— 只展示，不参与打分）</span></div>'
    +(top.length?top.map(line).join('')
      :'<div class="job-req" style="color:#98a2b3">这家暂时没有拆出分类线索</div>')
    +key.map(line).join('')
    +(rest.length?'<details style="margin:4px 0"><summary style="cursor:pointer;font-size:12px">'
      +'其它线索（其余福利 / 背景 / 薪资口径，'+rest.length+' 条）</summary>'
      +rest.map(line).join('')+'</details>':'');
}

/* ---------- 提问建议：减法 + 加法（2026-11-28 用户拍板） ----------
   减法：线索层已经给出答案的维度，不再让学生去现场问那个「已知」的基础问题
        （典型病灶：已有加班/双休线索还问「加班多不多」——榜单 49 家里 29 家这样）。
   加法：信息越完整，越该给「基于已知去确认细节」的追问，而不是补缺口的客套问。
   两条都只在展示层做，calcOne 不读，名次逐位不变。 */
/* 某个 gap kind 是否已被线索层覆盖：判据是「线索字段命中 + value 非空」，
   只看补充信息，不碰岗位原文（岗位原文的空缺由 gap 自己判）。 */
function _gapCovered(r, kind){
  const clues=(r&&r.clues)||[];
  const valid=clues.filter(function(c){ return c && String(c.value||'').trim(); });
  const hasField=function(re){ return valid.some(function(c){ return re.test(String(c.field||'')); }); };
  const hasValue=function(re){ return valid.some(function(c){ return re.test(String(c.value||'')); }); };
  if(kind==='作息'){
    /* 字段名明确（工作强度/加班/双休作息），或福利类线索正文里明写了作息，都算已知。
       后者覆盖"周末双休 / 不加班 / 八小时工作制"这类写在福利字段里的情况。 */
    return hasField(/工作强度|加班|双休作息/)
        || hasValue(/周末双休|双休|不加班|八小时工作制|965|995/);
  }
  if(kind==='薪资') return hasField(/薪资|薪酬|月薪|年薪|工资/);
  if(kind==='城市') return hasField(/^work_cities$/);
  return false;
}
/* 加法：基于已有线索生成「值得当面确认」的追问。
   句式固定为「补充信息查到了 X（见出处），能确认下 Y 吗」——已知与待确认分开，
   绝不把口碑/评分当事实断言；每条挂真实出处 URL，最多 3 条。 */
const _FOLLOW_UP=[
  {re:/薪资|薪酬|月薪|年薪|工资/,rank:1,topic:'薪资口径',
   q:'补充信息里查到了薪资数字（见出处），能确认下是税前还是税后、含不含绩效和年终吗？'},
  {re:/工作强度|加班|双休作息/,rank:2,topic:'作息与加班',
   q:'补充信息里查到了加班/作息的记录（见出处），能再确认下这个岗实际是双休还是大小周、加班有没有加班费吗？'},
  {re:/培养与晋升|带教培训|晋升调薪/,rank:3,topic:'培养与晋升',
   q:'资料提到有带教/调薪晋升机制（见出处），能问下应届生是一对一导师带吗、多久调薪一次？'},
  {re:/落户与补贴|餐补房补交通|宿舍班车|五险一金|节日福利|体检/,rank:4,topic:'福利与补贴',
   q:'资料里列了补贴/福利（见出处），能确认下应届生具体能享受哪些、申请条件是什么吗？'},
  {re:/招聘流程线索|面试体验/,rank:5,topic:'招聘流程',
   q:'资料里提到面试流程的反馈（见出处），能问下今年这个岗几轮面试、大概多久出结果吗？'},
  {re:/经营效益|增长|经营健康度\(风险提示/,rank:6,topic:'经营与 HC',
   q:'资料里有经营数据（见出处），能顺带问下这个岗今年 HC 多不多、团队是在扩还是在缩吗？'},
  {re:/稳定与试用/,rank:7,topic:'稳定与试用',
   q:'口碑里提到试用期/稳定性（见出处），能问下试用期多久、转正标准是什么吗？'},
];
function followUps(r){
  const clues=((r&&r.clues)||[]).filter(function(c){ return c&&c.field&&String(c.value||'').trim(); });
  const out=[];
  _FOLLOW_UP.forEach(function(t){
    if(out.length>=3) return;
    const c=clues.filter(function(x){ return t.re.test(String(x.field)); })[0];
    if(!c) return;
    out.push({topic:t.topic,q:t.q,rank:t.rank,field:c.field,url:c.url||''});
  });
  out.sort(function(a,b){ return a.rank-b.rank; });
  return out.slice(0,3);
}
function followUpsHTML(r){
  const f=followUps(r);
  if(!f.length) return '';
  return '<div class="job-req" style="font-weight:700;margin-top:8px">值得当面确认（基于已查到的信息追问 · 只展示，不参与打分）</div>'
    +f.map(function(x){
      return '<div class="job" style="margin:3px 0"><div class="job-h"><b>'+e(x.topic)+'</b>'
        +'<span>'+e(short(x.field,18))+'</span></div>'
        +'<div class="job-req">'+e(x.q)+'</div>'
        +'<div class="job-req">'+(x.url
            ?'<a href="'+e(x.url)+'" target="_blank" rel="noopener">追问依据 · 出处 ↗</a>'
            :'<span style="color:#98a2b3;font-size:11.5px">追问依据 · 无出处</span>')+'</div></div>';
    }).join('');
}

/* 2026-11-29：薪资口径辅助。平台在招岗（智联/前程/猎聘…）的薪资不是校招官方口径，
   岗位行与线索行都要讲清楚，避免学生把社招行情当成校招 offer。只展示。 */
const _isPlatUrl=function(u){
  return /zhaopin|51job|liepin|zhipin|58\.com|kanzhun|yingjiesheng|shixiseng|guopin/.test(String(u||''));
};
const _salClues=function(co){
  return ((co&&co.clues)||[]).filter(function(c){
    return /薪|薪酬|收入|定薪/.test(String((c&&c.field)||''));
  }).length;
};
/* 2026-12-01：学历要求（只展示，不改分/不排序）。
   仅从岗位 requirements 原文抽取学历词，不推断、不编造；
   「211/985」是学校要求不是学历，不收；「学历专业见原文」无具体学历，不显示。
   多学历并列（如「本科,博士,硕士」）保留原文全部层次，不自作主张取最低门槛。 */
function _eduOf(req){
  const s=String(req||'');
  if(!s) return '';
  const i=s.indexOf('要求：');
  const seg=i>=0?s.slice(i+3):s;
  if(/学历不限/.test(seg)) return '学历不限';
  const found=[];
  const re=/(博士研究生|硕士研究生|研究生|博士|硕士|本科|大专|专科)(及以上|以上|优先)?/g;
  let m;
  while((m=re.exec(seg))!==null){
    const t=m[1]+(m[2]||'');
    if(found.indexOf(t)<0) found.push(t);
  }
  /* 原文常重复表述（「本科及以上学历……本科」），同一层次只留信息量最大的那条：
     带「及以上/以上」优先于光秃的层次词。不同层次（本科 vs 硕士）都保留。 */
  const RANK=['博士','硕士','本科','大专'];
  const levelOf=function(t){
    for(let i=0;i<RANK.length;i++) if(t.indexOf(RANK[i])>=0) return i;
    return 99;
  };
  const best={};
  found.forEach(function(t){
    const lv=levelOf(t);
    if(best[lv]===undefined || t.length>best[lv].length) best[lv]=t;
  });
  const out=Object.keys(best).sort(function(a,b){return Number(a)-Number(b);}).map(function(k){return best[k];});
  return out.slice(0,3).join('·');
}
/* 榜外企业档案页（2026-11-25）：完整报告过去只认「当前画像匹配榜单」里的公司，
   榜单外的 96 家在页面上根本打不开 —— 补了线索也看不到。这里给榜外企业一个
   简版档案：公司基本信息 + 岗位清单 + 补充线索，**不显示匹配分/排名**
   （没有匹配就没有分，不伪造）。 */
function offBoardCard(name){
  let co=null;
  try{ if(typeof COMPANIES!=='undefined'&&COMPANIES) co=COMPANIES.filter(function(x){return x.name===name;})[0]||null; }catch(err){}
  if(!co) return '';
  const jobs=(co.jobs||[]).slice(0,24);
  const jobRows=jobs.map(function(j){
    const edu=_eduOf(j.requirements);
    return '<div class="job"><div class="job-h"><b>'+e(j.title||'未知')+'</b>'
      +'<span>'+e(j.salary||'薪资未知')+'</span></div>'
      +(edu?'<div class="job-req">学历要求（岗位原文）：'+e(edu)+'</div>':'')
      +(j.source_url?'<div class="job-req"><a href="'+e(j.source_url)+'" target="_blank" rel="noopener">岗位原文 ↗</a></div>':'')
      /* 2026-11-29：薪资出处（回填自岗位采集页 / 逐岗薪资证据），只展示不改分 */
      +(j.salary_source_url?'<div class="job-req"><a href="'+e(j.salary_source_url)+'" target="_blank" rel="noopener" style="color:#1a56db">薪资出处 ↗</a>'
        +(j.salary_source?'<span style="color:#98a2b3"> '+e(j.salary_source)+'</span>':'')+'</div>':'')
      +(j.salary && j.salary!=='未知' && _isPlatUrl(j.salary_source_url)
        ?'<div class="job-req" style="color:#8b6d1f">薪资来自平台在招岗（社招为主），不是校招官方口径</div>':'')
      +((!j.salary||j.salary==='未知') && _salClues(co)
        ?'<div class="job-req" style="color:#98a2b3">这家公司另有 '+_salClues(co)+' 条薪资参考（见下方「补充信息 · 原文与出处」）</div>':'')
      +'</div>';
  }).join('')||'<div class="job-empty">没有岗位记录</div>';
  return '<div class="row">'
    +'<div class="rowhead"><div class="nm"><b>'+e(co.name)+'</b>'
    +  '<span class="meta">展位 '+e(co.booth||'—')+' · '+e(co.industry||'未知行业')+' · '
    +  e(co.nature||'性质未知')+' · '+e(short(co.city||'城市未知',14))+' · '
    +(co.jobs||[]).length+' 条岗位记录</span>'
    +  '<span class="line">这家不在你当前方向的匹配榜单里（方向不对口或没有对口岗位），'
    +  '所以不显示匹配分与排名；下面只列它的档案、岗位与补充线索。</span>'
    +'</div></div>'
    +'<div class="jobbox"><div class="job-req" style="font-weight:700">岗位清单'
    +  ((co.jobs||[]).length>24?'（前 24 / 共 '+(co.jobs||[]).length+' 条）':'')+'</div>'
    +  jobRows+'</div>'
    +'<div class="jobbox">'+cluesHTML(co)+'</div>'
    +(followUps(co)?'<div class="jobbox">'+followUpsHTML(co)+'</div>':'')
    +'</div>';
}

function rowHTML(r,idx,P){
  const ev=r.evidence, parts=r.parts||[];
  /* 减法（2026-11-28）：线索层已给出答案的维度，不再列入现场提问。
     coveredGaps 收集被覆盖的缺口，下面单独留痕，避免"凭空少了一条"的错觉。 */
  const coveredGaps=(r.gaps||[]).filter(function(g){ return _gapCovered(r,g.kind); });
  const _coveredWhy=coveredGaps.map(function(g){ return g.why; });
  const partRows=parts.map(function(p){
    return '<tr><td>'+e(p.name)+'</td><td>'+p.weight+' 分</td><td>'+p.value+'</td>'
      +'<td>+'+p.contribution+'</td><td>'+e(short(p.basis,42))+'</td></tr>';
  }).join('')||'<tr><td colspan="5">该企业没有可计算维度</td></tr>';

  /* 2026-11-29：现场要确认的——五类同归一个区块、统一格式、每条自带类型标签。
     类型即事实性质：缺口=我方没查到；推断=按主营推定非公告；核实=模型给的已知待验证；
     追问=查到线索再确认细节；大类=岗位名不带方向。颜色只提示性质，不参与打分。
     过去分散成「建议现场问 / 值得当面确认 / 大类岗位名 / 信息缺口清单 / 事实校验」
     五个小标题，同一种"证据不够"被摆成五件事，主开发者都看不清——现合并。 */
  const confirm=[];
  const _push=function(kind,label,color,text,sub,why){
    confirm.push({kind:kind,label:label,color:color,text:text,sub:sub||'',why:why||''});
  };
  /* ① 推断说明（infer=true）：不是问句，是"这个岗怎么来的"，显著提示 */
  (r.questions||[]).filter(function(q){return q.infer;}).forEach(function(q){
    _push('推断','推断','#b7791f',q.q,'非招聘公告','按主营业务推定');
  });
  /* ①.5 有限对口（kind=edge）：行业码 / 主营远段判「有限对口」的命中。
     它不是「证据不足」，而是「这家主行业与你的方向不是一条线，但岗位名写了你的
     方向」——单独一档，用砖红，别混进红色缺口里（2026-12-10 用户要求）。 */
  (r.questions||[]).filter(function(q){return q.kind==='edge';}).forEach(function(q){
    _push('有限','有限对口','#B24A33',q.q,'行业不同线',q.why||'');
  });
  /* ①.6 交流建议（kind=advice）：按「这个学生的专业/经历 × 这家的 JD 写法」算出来的
     「该不该投、会不会被专业或实习卡」——不是信息缺口，单独一档（2026-12-10）。 */
  (r.questions||[]).filter(function(q){return q.kind==='advice';}).forEach(function(q){
    _push('建议','交流建议','#17293B',q.q,q.tag||'按画像',q.why||'');
  });
  /* ② 缺口问句：我方没查到的基础项，线索已覆盖的不再列（减法） */
  (r.questions||[]).filter(function(q){return !q.infer && q.kind!=='verify'
      && q.kind!=='edge' && q.kind!=='advice' && !(_gapCovered(r,q.kind||''));}).forEach(function(q){
    _push('缺口','缺口·'+(q.kind||'信息'), '#c0392b',q.q,'证据不足',q.why||'');
  });
  /* ③ 核实句：模型给出的待确认问句，性质是"验证已知"，不占缺口名额 */
  (r.questions||[]).filter(function(q){return q.kind==='verify';}).forEach(function(q){
    _push('核实','核实','#185FA5',q.q,'模型给出',q.why||'');
  });
  /* ④ 追问：基于已查到的线索再确认细节（加法，前端现造） */
  followUps(r).forEach(function(f){
    _push('追问','追问·'+f.topic,'#0F6E56',f.q,'已查到线索',f.field
      +(f.url?' · 有出处':' · 无出处'));
  });
  /* ⑤ 大类岗位名：名字不带方向，不能当对口证据 */
  (r.ask_jobs||[]).forEach(function(a){
    _push('大类','大类岗','#6b5b95','问一句：「'+a.job+'」是这个方向吗',
          '名字不带方向',a.why||'');
  });
  const confirmRows=confirm.map(function(x,i){
    return '<div class="job"><div class="job-h"><b>'
      +'<span style="color:'+x.color+'">['+e(x.label)+']</span> '+e(x.text)+'</b>'
      +'<span style="color:'+x.color+'">'+e(x.sub)+'</span></div>'
      +(x.why?'<div class="job-req">起因：'+e(x.why)+'</div>':'')+'</div>';
  }).join('')||'<div class="job-empty">没有需要现场确认的项</div>';
  /* 缺口留痕：被补充信息覆盖的，说明为何不再问（不是凭空少了） */
  const coveredNote=coveredGaps.length
    ? '<div class="job-req" style="color:#1a6b4f;margin:4px 0">补充信息已覆盖 '
      +coveredGaps.length+' 项，不再重复问：'+e(short(_coveredWhy.join('；'),90))
      +'（见下方补充信息 · 原文与出处）</div>' : '';
  /* 事实校验说明（check_notes）不是"要问的话"，是决策依据，原样留在事实校验块 */
  const notes=(r.check_notes||[]).map(function(n){return '<div class="job-req">· '+e(n)+'</div>';}).join('');
  const notice=r.infer_notice
    ? '<div style="margin:8px 0;padding:8px 10px;background:#fdecea;border-left:3px solid #c0392b;'
      +'color:#c0392b;font-size:13px;font-weight:650;border-radius:0 5px 5px 0">⚠ '
      +e(r.infer_notice)+'</div>' : '';
  const intentLine=(r.intent_matches&&r.intent_matches.length)
    ? '<span class="hits">岗位语义命中：'+e(r.intent_matches.map(function(m){
        // 模型已经把「即另一种说法 / 大模型判断二者类似工作内容」写进 reason，
        // 这类以「大模型判断 / 大模型判定」开头的就直接原样展示，避免再套一层「大模型判定：」。
        const tail = m.via==='literal' ? '（字面近似）'
          : m.via==='llm-verify' ? '（大模型复核：同类，可投）'
          : m.via==='rule' ? '（'+m.reason+'）'
          : (/^大模型(判断|判定|复核)/.test(m.reason||'') ? '（'+m.reason+'）' : '（大模型判定：'+m.reason+'）');
        return m.job+' ↔ 你选的「'+m.intent+'」'+tail;
      }).join('；'))+'</span>'
    : ((r.intent_hit&&r.intent_hit.length)
        ? '<span class="hits">你勾选的岗位命中：'+e(r.intent_hit.join('、'))+'</span>' : '');
  /* 推断命中：与真实命中同一箭头格式，但显式标「推断」、用橙色调区分——
     这些岗位名来自大模型按主营业务的推断（业务链 / 画像补全），不是招聘
     公告原文。学生拿着这对去现场核实，核实了（feedback=yes）才升级成真命中。 */
  const inferLine=(r.infer_matches&&r.infer_matches.length)
    ? '<span class="hits" style="color:#b7791f">推断命中：'
      +e(r.infer_matches.slice(0,2).map(function(m){
        return m.job+' ↔ 你选的「'+m.intent+'」'
          +(m.weak?'（复核后排序靠后）':'');
      }).join('；'))+(r.infer_matches.length>2?' 等 '+r.infer_matches.length+' 对':'')
      +'（大模型按主营业务推断，非企业公告，现场核实）</span>'
    : '';
  /* 画像×主营复核展示（2026-11-17 用户要求）：完整报告里明示这层复核做过、
     结论如何——不是黑箱。结论优先读 payload 的 biz_recheck：后端 diagnose
     已经把「为什么没有方向词」分成 岗位名自带方向 / 主营缺失 / 词表未覆盖 /
     证据太薄 / 别的行业 五类，前端只负责照说，不再自己重算一套分类。
     老 payload 没有这个字段时退回本地判定（强词一票制）。 */
  const _bk=r.biz_recheck||null;
  /* 复核判定「不对口」的行：复核说明 + 对口理由一起折进 <details>。
     这类行本来就是「岗位名对上了、但行业线不对，已撤为现场待问」，
     把红字和鼓励句一起铺在主行上既占地方又自相矛盾（一边说同名、
     一边说不通过）。结论留一行可点开的摘要，原因收进去。 */
  const _neg=!!(_bk&&(_bk.code==='code_out'||_bk.code==='biz_other'));
  let _rkFold='';
  const _fold=function(title,detail,cnt,extra){
    return '<details class="rkfold" style="margin:6px 0"><summary style="cursor:pointer;font-size:13px">'
      +'<span class="hits" style="color:#c0392b">'+e(title)+(cnt||'')+' · 点开看原因</span></summary>'
      +'<div class="line" style="color:#c0392b;font-size:12.5px">'+detail+'</div>'
      +(extra||'')+'</details>';
  };
  /* 对口理由：一句话说清「这家做什么（细分行业）+ 对上了哪个岗位 + 你学什么 +
     你勾了什么」，末尾给一句鼓励。兜底句以前只有「本家岗位名与你的意向岗位同名」，
     学生看了等于没说，还带股机器腔。撤下的行不写鼓励——理由进折叠，跟复核放一起。 */
  const _majorNow=(P&&((P.profile&&P.profile.major)||P.major))||'';
  const _intentsNow=(P&&P.intended_jobs)||[];
  const _ENC=['这条线值得走一趟，问的时候直接报专业就行。',
              '同一条线，放心去问，顺带确认一句岗位归属。',
              '别跳过这家，聊三分钟比看十张海报管用。'];
  const _encOf=function(r){
    const k=(String(r.name||'').length+String(r.booth||'').length)%_ENC.length;
    return _ENC[k];
  };
  /* 鼓励只在「公告原文命中、且理由里没有存疑」时给。
     睿创微纳那条理由写的是「尚未找到明确对口证据，建议现场确认」，
     再补一句「别跳过这家」就是自相矛盾——先看结论，再决定要不要鼓励。 */
  const _strong=function(r){
    if(r.state!=='hit') return false;
    return !/推断|尚未找到|未查到|建议现场确认|暂无|待核实/.test(String(r.reason||''));
  };
  const reasonLine=function(r){
    if(!r.reason) return '';
    const ind=r.ind_name||'';
    const jobs=(r.hits&&r.hits.length)?r.hits:(r.intent_hit||[]);
    // 意向要取**这条命中对应的那个**，不能拿画像里第一个意向顶包
    // （菲沃泰对上的是「材料研发工程师」，写成「化学检验工程师」就成了错配）。
    const _im=(r.intent_matches&&r.intent_matches.length)?r.intent_matches[0]:null;
    const job=(_im&&_im.job)||jobs[0]||'';
    const it=(_im&&_im.intent)||(_intentsNow[0]||'');
    const terse=/^本家岗位名与你的意向岗位同名$/.test(String(r.reason).trim());
    if(!terse){
      // 模型/规则已经写清依据的（多对、方向细分），保留原话，只补主语和落点
      return '<span class="line">对口理由：'+(ind?e('这家做的是「'+ind+'」；'):'')
        +e(shortAt(r.reason,150))+(/。$/.test(r.reason)?'':'。')+(_strong(r)?e(_encOf(r)):'')+'</span>';
    }
    const parts=[];
    if(ind) parts.push('这家做的是「'+ind+'」');
    if(job&&it&&job===it) parts.push('公告里就有「'+job+'」这个岗位名，正是你勾的那个，属于公告原文、不是推断');
    else if(job) parts.push('公告里写明了「'+job+'」，和你勾的「'+it+'」是同一条线');
    else if(it) parts.push('和你的意向「'+it+'」是同一条线');
    if(_majorNow) parts.push('你学的是'+_majorNow+'，方向对得上');
    if(!parts.length) return '<span class="line">对口理由：'+e(short(r.reason,90))+'</span>';
    return '<span class="line">对口理由：'+e(parts.join('，')+'。')+(_strong(r)?e(_encOf(r)):'')+'</span>';
  };
  const _reasonFold=function(r){
    if(!r.reason) return '';
    return '<div class="line" style="color:#7b8492;font-size:12.5px">对口理由（已随命中撤下）：'
      +e(shortAt(r.reason,110))+'</div>';
  };
  /* 主营「沾边但没有任何命中/推断」的行：这类企业唯一的入口是轮岗类岗位
     （管培生 / 储备干部），需要在主行把它写出来，见下面的 _rotLine。 */
  let _nearOnly=false;
  const _rk=(function(){
    const mj=(P&&((P.profile&&P.profile.major)||P.major))||'';
    /* 主营复核行只吃服务端 biz_recheck 结论
       （payload 行必带；老 payload 缺失时不显示这一行，不本地重算冒充）。 */
    if(!_bk) return '';   // 恒走服务端 biz_recheck 结论，无本地重算
    const _d=(_bk&&_bk.detail)?e(_bk.detail):'';
    const _cnt=(_bk&&(_bk.n_watch||_bk.n_blocked))
      ? '（'+(_bk.n_watch?('暂留待补 '+_bk.n_watch+' 对'):'')
        +((_bk.n_watch&&_bk.n_blocked)?'、':'')
        +(_bk.n_blocked?('撤下 '+_bk.n_blocked+' 对'):'')+'）'
      : '';
    const _code=_bk&&_bk.code;
    if(_code==='exp_bypass')
      return '<span class="hits" style="color:#1a6b4f">'+e(_bk.label||'经历岗放行')+'——'+_d+'</span>';
    if(_code==='name_dir')
      return '<span class="hits" style="color:#1a6b4f">'+e(_bk.label||'公告自证')+'——'+_d+'</span>';
    if(_code==='biz_missing')
      return '<span class="hits" style="color:#b7791f">主营复核：暂无法判定（待补数据）——'+_d
        +'；按公告岗位暂留，补齐主营后再复检'+_cnt+'</span>';
    if(_code==='biz_no_word')
      return '<span class="hits" style="color:#b7791f">主营复核：词表未覆盖（待补词表）——'+_d+_cnt+'</span>';
    if(_code==='biz_weak')
      return '<span class="hits" style="color:#b7791f">主营复核：证据太薄（待人工核）——'+_d+_cnt+'</span>';
    if(_code==='biz_other'){
      _rkFold=_fold('主营复核：不通过', _d+'；无方向的同名命中已撤为现场待问', _cnt, _reasonFold(r));
      return '';
    }
    /* 查表判据的三种结论（2026-11-17）：码是枚举，说清「这家是什么行业、
       为什么对/不对口」，比再念一遍主营文本好懂。 */
    if(_code==='code_out'){
      _rkFold=_fold('行业码复核：不通过', _d+'；这条命中已撤为现场待问', _cnt, _reasonFold(r));
      return '';
    }
    if(_code==='code_edge')
      return '<span class="hits" style="color:#b7791f">复核备注：仅通用职能岗——'+_d
        +_cnt+'</span>';
    if(_code==='code_core')
      return '<span class="hits" style="color:#1a6b4f">行业码复核：对口——'+_d+'</span>';
  })();
  /* 轮岗入口（2026-11-17 用户要求）：管培生 / 储备干部这类只写大类、不写方向的
     岗位，是「方向沾边」的企业最现实的一条路。以前只在复核那句的括号里带一句
     「（管培生/储备干部培养方向）」，学生看不到具体该问什么。现在用与命中同一套
     箭头格式写出来，括号里明说「培养方向待核实」，排在所有箭头对的最后——
     它不是命中，是现场要问的那一句。有真实轮岗岗名就问那个岗名；公告里连岗名
     都没有（0 岗企业）时，写通用问法并注明「这家公告没写」。 */
  const _rotLine=(function(){
    if(r.state==='hit') return '';
    /* 政府机关、事业单位、学校不办「管培生」：这类单位走考试 / 编制招录，
       套一句「管培生培养方向待核实」是把企业话术按到体制内头上，纯误导。
       （呼市行政审批局、人事考试中心、水文地质大队、精英中学都在推断层里。） */
    const _rotOff=/政府|事业|科研/.test(String(r.ind_name||''))
      || /(中学|小学|大学|学院|学校|教育局|考试中心|政务|管理局|研究所|研究院|大队|人才服务中心)/.test(String(r.name||''));
    if(_rotOff) return '';
    const _dft=(_intentsNow[0]||'');
    const rot=(r.ask_jobs||[]).filter(function(a){
      return /管培|储备干部|培训生|轮岗/.test(String((a&&a.job)||''));
    });
    if(rot.length){
      return '<span class="hits" style="color:#b7791f">轮岗入口：'
        +e(rot.slice(0,2).map(function(a){
            return a.job+'（培养方向待核实）→ 你选的「'+(a.intent||_dft)+'」';
          }).join('；'))+'</span>';
    }
    if(!_nearOnly||!_dft) return '';
    return '<span class="hits" style="color:#b7791f">轮岗入口：'
      +e('管培生 / 储备干部（这家公告没写，培养方向待核实）→ 你选的「'+_dft+'」')
      +'</span>';
  })();
  /* 层级提示：同一职能但写着主管 / 资深 / 经理的岗位，校招投不进这一档。
     不假装对口、也不说人家不招——企业照常留榜，给学生一句现场可问的话。 */
  const lvb=(r.level_blocked||[]);
  const levelLine=lvb.length
    ? '<span class="line" style="color:#8a6d3b">层级提示：'+e(lvb.slice(0,2).map(function(x){
        return '「'+x.job+'」属'+x.level+'档，与你选的「'+x.intent+'」不同档，校招投不进';
      }).join('；'))+(lvb.length>2?' 等 '+lvb.length+' 个岗位':'')
      +' · 企业照常留在榜上，可现场问是否按应届招</span>'
    : '';

  /* v4.2 企业画像：行业地位(多榜) / 成长 / 细分领域 / 4 列岗位来源。
     复用现有 .job-req 样式，只往折叠区追加内容，不改页面骨架与布局。 */
  const v=r.v42||{};
  const vhits=(v.rank_hits||[]).map(function(h){
    return '<div class="job-req">· '+e(h.list||'')+(h.year?'（'+e(h.year)+'）':'')
      +' 第 '+e(h.rank==null?'—':h.rank)+' 名 · '
      +e(h.rank_dim==='industry'?'行业榜':'综合规模榜')
      +(h.rank_tier?' / '+e(h.rank_tier):'')
      +(h.group_scope==='group'?' · 集团口径（非本主体）':'')
      +(h.source_url?' · <a href="'+e(h.source_url)+'" target="_blank" rel="noopener">来源</a>':'')
      +'</div>';
  }).join('');
  const vjs=v.job_sources||{};
  const srcLine='校招官网 '+((vjs.official||[]).length)
    +' / 招聘软件 '+((vjs.platform||[]).length)
    +' / 联网兜底 '+((vjs.websearch||[]).length)
    +' / 并集 '+((vjs.total||[]).length);
  const v42Block=Object.keys(v).length
    ? '<div class="job-req"><b>企业画像（145 家增补档案 · 2026-11-15）</b>'
      +'<span style="color:#8a6d3b">行业地位 / 成长性参与打分；细分、榜单明细、岗位来源只展示</span></div>'
      +'<div class="job-req">行业地位：'+e(v.industry_rank_label||'未查')
        +(v.rank_tier?' / '+e(v.rank_tier)+'（'
          +((RULES.industry_status_tiers||{})[v.rank_tier]!=null
            ? '本项得 '+RULES.industry_status_tiers[v.rank_tier] : '—')+'）':'')
        +(v.industry_rank_label==='不适用（非企业主体）'
          ? ' · 学校/党政/事业单位，本项不参与打分':'' )+'</div>'
      +(vhits||'<div class="job-req">· 无榜单条目（不代表不是龙头）</div>')
      +'<div class="job-req">成长：'+e(v.growth_tier||'—')
        +(v.growth_tier==='unknown'?'（未查到，记 0）':'')
        +(v.growth_note?' · '+e(short(v.growth_note,90)):'')
        +'</div>'
      +(r.growth_flag?'<div class="job-req" style="color:#b3261e">⚠ '+e(r.growth_flag)+'</div>':'')
      +'<div class="job-req">细分领域：'+e(short(v.segment||'—',80))
        +(v.segment_leader?' · 细分领先 '+e(v.segment_leader)
          +(v.segment_leader==='self_claim'?'（企业自述，不作认定）':''):'')
        +'</div>'
      +(srcLine.indexOf('并集 0')>=0?'':'<div class="job-req">岗位来源（三步流程保留）：'+srcLine+'</div>')
    : '';

  /* 补充信息 · 原文与出处：公共函数 cluesHTML() 见 rowHTML 上方，
     完整报告与「榜外企业档案页」共用同一套渲染。 */
  const clueBlock=cluesHTML(r);

  /* 2026-12-04：来源、推断说明、岗位情况、学历概览、大模型判断依据统一收进折叠区。
     卡片第一屏只留「这家给什么」和「为什么排在这」，这些是核对用的，不是决策用的。 */
  /* 2026-12-05：判定过程（语义命中、行业码复核、对口理由、未对口示例）原文收进折叠。
     卡片顶部只留一句人话结论——学生要的是「这家对不对口、为什么」，不是判定日志。 */
  const judgeLines=
      '<div class="job-req"><b>判定说明（原文）</b></div>'
   +  '<span class="line">'+e(r.rank_reason)+'</span>'
   +  (r.hits.length?'<span class="hits">命中岗位：'+e(r.hits.join('、'))
        +((r.hit_total||r.hits.length)>r.hits.length?' 等 '+r.hit_total+' 个（判定到此，仅列前 '+r.hits.length+' 个）':'')
        +'</span>':'')
   +  intentLine
   +  inferLine
   +  _rotLine
   +  _rk
   +  (r.misses.length?'<span class="misses">未对口'
        +((r.miss_total||r.misses.length)>r.misses.length?'（示例 '+r.misses.length+'/'+r.miss_total+' 个）':'')
        +'：'+e(short(r.misses.join('、'),70))
        +((r.job_title_total||0)>r.misses.length+r.hits.length?' · 这家共 '+r.job_title_total+' 个岗位名，其余未逐一列出':'')
        +'</span>':'')
   +  (_neg?'':reasonLine(r));

  const evLines=
      '<span class="line">来源 '+e(short(ev.source,54))+' · '+e(ev.date)+' · 岗位来源 '+e(ev.jobSource)+'</span>'
   +  (r.inferred_job_notice?'<span class="line" style="color:#8a6d3b">'+e(r.inferred_job_notice)
        +(r.inferred_jobs&&r.inferred_jobs.length?'：'+e(r.inferred_jobs.slice(0,6).join('、')):'')+'</span>':'')
   +  (r.job_brief?'<span class="line" style="color:#8a6d3b">岗位情况：'+e(short(r.job_brief,160))+'</span>':'')
   +  (function(){
        let co=null;
        try{ if(typeof COMPANIES!=='undefined'&&COMPANIES) co=COMPANIES.filter(function(x){return x.name===r.name;})[0]||null; }catch(err){}
        if(!co||!co.jobs) return '';
        const m={};
        (co.jobs||[]).forEach(function(j){ const d=_eduOf(j.requirements); if(d) m[d]=(m[d]||0)+1; });
        const ks=Object.keys(m).sort(function(a,b){return m[b]-m[a];});
        if(!ks.length) return '';
        return '<span class="line">岗位学历要求（原文）：'+e(ks.slice(0,4).map(function(k){return k+' '+m[k]+' 岗';}).join(' · '))+'</span>';
      })()
   +  (r.llm_basis?'<span class="line" style="color:#1a6b4f">'+e(short(r.llm_basis,240))+'</span>':'');

  return '<div class="row" id="tri-'+idx+'"'+(visitedSet[r.name]?' style="opacity:.45"':'')+'>'
   + '<div class="rowhead"><div class="nm"><b>'+e(r.name)+'</b> '
   +   fbBadge(r)
   +   '<span class="meta">展位 '+e(r.booth||'—')+' · '+e(r.industry)+' · '+e(r.nature)
   +     ' · '+e(short(r.city,14))+' · '+r.job_count+' 个岗位</span>'
   +   '<span class="hits">'+e(_verdictLine(r))+'</span>'
   +   levelLine
   + '</div><div class="sc">'+r.score+'</div></div>'
   + _rkFold
   + notice
   + coreBlockHTML(r,P)
   + '<div class="calc"><details><summary>算分依据（七项 100 · 按你当前画像实时重算）</summary>'
   +   '<div class="calc-sub">七维权重全部计入（合计 100）；缺数据的维度记 0 分，'
   +     '既不给中性底板，也不从分母里拿掉——否则缺数据反而会把分数抬上去。'
   +     '分值只用于排序，不代表企业好坏。</div>'
   +   '<table style="width:100%;border-collapse:collapse;font-size:11.5px;margin-top:6px">'
   +   '<tr style="color:#7b8492"><td>维度</td><td>你的权重</td><td>档位值</td><td>贡献</td><td>依据</td></tr>'
   +   partRows+'</table></details></div>'
   /* 2026-11-29：补充信息线索块放在算分依据之后、「现场要确认」之前，
      完整报告打开就先看到（之前塞在 details 里、后又错放到按钮下面，用户都看不到）。只展示不打分。 */
   +   (clueBlock?'<div class="jobbox"><details><summary>补充信息 · 原文与出处（'
        +((r.clues||[]).length)+' 条：住宿落户、口碑、逐岗薪资等，只展示不参与排序）</summary>'
        +clueBlock+'</details></div>':'')
   + '<div class="jobbox"><details><summary>细节与出处 · 现场要确认 · 事实校验（'
        +confirm.length+' 项待确认'
        +(coveredGaps.length?' · '+coveredGaps.length+' 项补充信息已覆盖':'')+'）</summary>'
   +   '<div class="job-req"><b>现场要确认的（'+confirm.length+'）</b>'
        +'<span style="font-weight:400;color:#7b8492;font-size:11.5px">'
        +'缺口=我方没查到 · 推断=按主营推定 · 核实=模型给的问句 · 追问=查到线索再确认'
        +'（只展示，不参与打分）</span></div>'
   +   confirmRows
   +   coveredNote
   +   '<div class="job-req"><b>企业端事实校验</b></div>'+notes
   +   ((r.guard&&r.guard.note)?'<div class="job-req" style="color:#c0392b"><b>幻觉拦截</b>：'
        +e(r.guard.note)+'</div>':'')
   +   judgeLines
   +   '<div class="job-req"><b>数据来源与判断依据</b></div>'+evLines
   +   '<div class="job-req"><b>证据溯源</b>：'+e(ev.source||'无来源 URL')+' · '+e(ev.date)
   +     ' · 岗位证据 '+e(short(ev.jobEvidence,60))+'</div>'
   +   v42Block
   +   (r.nearby&&r.nearby.length?'<div class="job-req"><b>顺路动线</b>：展位相邻 '
   +     +e(r.nearby.join('、'))+'，路过可一起问</div>':'')
   +   '<div class="btns" style="margin-top:8px">'
   +     '<button type="button" class="btn btn-g" data-fb="no" data-name="'+e(r.name)+'">这家不招</button>'
   +     '<button type="button" class="btn btn-p" data-fb="yes" data-name="'+e(r.name)+'">这家在招</button>'
   +     (r.next?'<button type="button" class="btn btn-g" data-name="'+e(r.name)+'" data-next="'+e(r.next)+'">下一家：'+e(short(r.next,14))+'</button>':'')
   +     '<button type="button" class="btn btn-p" data-name="'+e(r.name)+'" data-done="'+idx+'">聊完了</button>'
   +   '</div></details></div>'
   + '</div>';
}

/* v11 列表页：每家企业最多两行说明——亮点 + 命中用户关注的标准；
   完整细节不删，放到另一个页面（?detail=企业名）看。 */
function rowBrief(r, idx, P){
  const v=r.v42||{}, sm=r.intent_matches||[];
  const top=(r.parts||[]).slice().sort(function(a,b){return b.contribution-a.contribution;})
    .slice(0,2).map(function(p){return p.name+' '+p.value;});
  const bright=[];
  if(v.industry_rank_label==='榜单在列') bright.push('榜单在列'+(v.rank_tier?' · '+v.rank_tier:''));
  if(v.growth_tier==='rising_star') bright.push('行业新星');
  const _noEv=noJobEvidence(r);
  /* 2026-12-09 用户口径：不排除就全按「明确命中」算，不再区分有限对口/口径分歧。 */
  const line1='展位 '+e(r.booth||'—')+' · '+e(r.industry)+' · '+e(r.nature)
    +' · '+e(short(r.city,10))
    +(bright.length?' · <b>'+e(bright.join(' / '))+'</b>':'')
    +' · '+e(_noEv?'推断（无岗位证据）':stateLabel(r.state));
  const hit=sm.slice(0,2).map(function(m){return m.job+' ↔ '+m.intent;});
  /* 推断命中也用同一箭头格式上列表（2026-11-17 用户要求）：优先用后端/
     本地现算的推断对；推断对为空但有大类岗位名（管培生之类）时，用
     「大类岗 ↔ 意向」垫上——这类企业本来就只剩「问一句」这一条线索，
     列表上不给学生箭头对，学生就只会看到「推断待核实」三个字没东西可看。 */
  /* 箭头一律保留（2026-11-18 用户口径）：命中、推断、排到队尾的推断都要
     「岗位 ↔ 意向」。即使两边同词也照画——箭头本身就是「这条岗位对应你勾的
     哪个意向」的定位标记，省掉就看不出对应关系。 */
  function _pairTxt(m){
    const j=String((m&&m.job)||''), it=String((m&&m.intent)||'');
    return j+' ↔ '+it;
  }
  const _infAll=(r.infer_matches||[]);
  const _infStrong=_infAll.filter(function(m){return !m.weak;});
  const imb=_infStrong.slice(0,2).map(_pairTxt);
  /* 经历岗（实习/竞赛推出来的线）：不放「大模型推断」的话术，讲清放行依据。 */
  const _expHit=_infStrong.some(function(m){return m.exp;});
  /* 复检判有限对口的推断对：照样上列表，后面写明复检结论——学生要能看见
     「推断的是什么岗」，否则只看到「推断待核实」等于没有判断依据。 */
  const imbw=_infAll.filter(function(m){return m.weak;}).slice(0,2).map(_pairTxt);
  /* 大类岗位（无方向的管培生/储备干部）不是命中：不上箭头行，只留在💬问句行；
     只有这类 ask 证据的企业整体后置到队尾（见排序里的 onlyAsk）。 */
  const focus=top.concat(
    hit.length?['岗位命中：'+hit.join('；')]:[],
    imb.length?['推断命中：'+imb.join('；')+(_expHit?'（你实习/竞赛做过这条线，不按专业复检）':'（大模型按主营业务推断，现场核实）')]:[],
    imbw.length?['推断命中：'+imbw.join('；')+'（按主营推断，非公告原文；复核后排序靠后）']:[]);
  const line2=focus.length?e(focus.join(' · '))
    :(_noEv?'没有任何岗位证据：只按「'+e(r.industry)+'」行业推断，没拿到岗位公告，现场问一句'
      :'按当前画像计算，暂无特别突出的命中项');
  /* 无岗位证据的行（上面那种）：至少要让学生看见「凭什么把它排在榜上」——
     主营一句话 + 「这是推断、不是公告」。原来这里一片空白，学生只看到
     「推断待核实」，等于让人信一个没有依据的结论（2026-11-18 用户实测）。 */
  const evBasis=(_noEv&&r.biz_fit&&r.biz_fit.basis)
    ? '<div class="line" style="color:#8a6d3b">推断依据：'+e(short(r.biz_fit.basis,110))
      +'（按主营推断，非企业公告；未取得对口岗位证据）</div>' : '';
  const basisLine=r.llm_basis
    ? '<div class="line" style="color:#1a6b4f"><b>'+e(short(r.llm_basis,120))+'</b></div>' : '';
  /* 层级提示要出现在列表上，不能只藏在「完整报告」里：
     学生扫榜时就得知道「这家有同职能岗位，但写着主管/资深/经理，校招投不进」，
     否则会把排行榜当成「这些岗位我都能投」。 */
  const lvb=(r.level_blocked||[]);
  const lvlLine=lvb.length
    ? '<div class="line" style="color:#8a6d3b">⚠ 层级提示：'
      + e(lvb.slice(0,2).map(function(x){return x.job+'（'+x.level+'）';}).join('、'))
      + (lvb.length>2?' 等 '+lvb.length+' 个':'')
      + ' 与「'+e(lvb[0].intent)+'」不同档，校招投不进这一档</div>'
    : '';
  /* 大类岗位名（管培生 / 储备干部 / 研究员）：不是对口证据，但值得问一句。
     制造业企业的管培生不一定按供应链培养 —— 大类不能反推小类。 */
  const avb=(r.ask_jobs||[]);
  const askLine=avb.length
    ? '<div class="line" style="color:#8a6d3b">💬 值得问一句：有「'
      + e(avb.slice(0,2).map(function(x){return x.job;}).join('、'))
      + '」但没写业务方向，问一句是否按「'+e(avb[0].intent)+'」方向培养</div>'
    : '';
  return '<div class="row" id="tri-'+idx+'">'
   + '<div class="rowhead"><div class="nm"><b>'+e(r.name)+'</b></div>'
   +   '<div class="sc">'+r.score+'</div></div>'
   + '<div class="line">'+line1+'</div>'
   + '<div class="line">'+line2+'</div>'
   + evBasis
   + basisLine
   + lvlLine
   + askLine
   + '<div class="btns" style="margin-top:6px">'
   +   '<button type="button" class="btn btn-p" data-detail="'+e(r.name)+'">查看完整报告 →</button>'
   + '</div></div>';
}

/* ---------- v12 硬约束：条件必须可见 ---------- */
// 硬约束会直接删企业，删了却不说等于骗人。这里把「因你的条件删掉了哪些」摆出来。
function hardFilterNote(custom){
  var hf=D.hard_filter||{};
  var em=D.excluded_miss||{};
  var ec=D.excluded_campus||{};
  if(!hf.raw_text && !hf.dropped_count && hf.accept_no_major && !em.count && !ec.count) return '';
  var p=hf.parsed||{};
  var bits=[];
  if((p.cities||[]).length) bits.push('城市：'+p.cities.join('、'));
  if((p.industries||[]).length) bits.push('行业：'+p.industries.join('、'));
  if((p.exclude_natures||[]).length) bits.push('排除性质：'+p.exclude_natures.join('、'));
  var txt=[];
  if(hf.raw_text) txt.push('你的要求「'+e(hf.raw_text)+'」'+(bits.length?'（已理解为 '+e(bits.join('；'))+'）':''));
  if(!hf.accept_no_major) txt.push('未接受教培类企业');
  if(!txt.length && !em.count && !ec.count) return '';
  var names=(hf.dropped||[]).slice(0,6).map(function(d){return e(d.name);}).join('、');
  var more=(hf.dropped||[]).length>6?' 等':'';
  var condLine=txt.length
    ? '<b>已按你的条件筛掉 '+ (hf.dropped_count||0) +' 家企业</b>：'+txt.join('，')
    : '';
  var missLine=em.count
    ? '<br><b>已排除 '+em.count+' 家岗位不对口的企业</b>（模型判定不对口；0 岗与推断待核实的企业仍保留，「没查到」不等于「不招」）'
    : '';
  var campusLine=ec.count
    ? '<br><b>已排除 '+ec.count+' 家校招公告里没有对口岗位的企业</b>（校招公告岗位齐全，不必去现场碰运气；其他来源不保证齐全的仍保留并提示现场确认）'
    : '';
  /* 2026-12-06：这一块原是常显黄条，首屏很吵。改默认折叠——信息留着（排除企业
     必须告诉学生），但不占首屏。黄色底一并去掉，避免误读成警告。 */
  var _why=[];
  if(hf.dropped_count) _why.push('不符条件 '+(hf.dropped_count||0));
  if(em.count) _why.push('岗位不对口 '+em.count);
  if(ec.count) _why.push('校招无对口岗 '+ec.count);
  var _summary=_why.length
    ? '已排除 '+_why.join(' / ')+' 家 · 展开看名单与原因'
    : '筛选说明 · 展开看排除名单与原因';
  return '<details style="margin:0 0 10px">'
    + '<summary style="cursor:pointer;font-size:12px;color:#6b7280;padding:3px 0">'
    + _summary+'</summary>'
    + '<div class="note" style="font-size:12px;margin:6px 0 0;padding:8px 10px;'
    + 'background:#f7f8fa;border-left:3px solid #c9d0da;border-radius:0 5px 5px 0">'
    + condLine + missLine + campusLine
    + ((hf.dropped||[]).length? '<br><span style="color:#8a94a6">排除名单：'+names+more+'</span>' : '')
    + '<br><span style="color:#8a94a6">这是硬条件，不是降权——不满足的企业不会出现在任何排名里。</span>'
    + (custom ? '<br><span style="color:#b7791f">注意：这份「已排除」名单是服务端按库内画像'
        + e(D.active_fair_id||'') + '预筛的，切换本地测试画像不会重算；'
        + '它只决定谁不进榜，不影响榜内企业的分数与名次。</span>' : '')
    + '</div></details>';
}

/* ---------- 结束使用：一键把本次测试存进测试记录 ----------
   原来的「保存到测试库」埋在折叠区里还要手填标签，实测学生测完没人去点，
   测试记录页就一直是空的。现在榜单下面放一个醒目的「结束使用」：
   自动生成标签、自动带上浏览器当前的画像与排名快照，点一下就落库。 */
function fmtGen(t){
  t=String(t||'');
  return t? t.replace('T',' ').slice(0,19) : '未知';
}
function endSessionBar(){
  return '<div style="margin:16px 0 6px;border-top:1px dashed #cfd6e4;padding-top:12px;'
    +'display:flex;gap:10px;align-items:center;flex-wrap:wrap">'
    + '<button type="button" class="btn btn-p" data-end-session '
    +   'style="font-size:13px;padding:8px 18px">结束使用</button>'
    + '<span style="font-size:12px;color:#41506b">点这里把本次填写与排名结果存进测试记录'
    + '（自动记录，不用填标签）</span>'
    + '<a href="/tests.html" target="_blank" style="font-size:12px;color:#2563eb">'
    + '查看测试记录 →</a>'
    + '<span id="end-msg" style="font-size:12px"></span>'
    + '</div>';
}
function bindEndSession(box){
  var btn=box.querySelector('[data-end-session]');
  if(!btn) return;
  btn.onclick=function(){
    var msg=box.querySelector('#end-msg');
    var P=getProfile();
    var top=(currentRows||[]).slice(0,12).map(function(r){
      return {name:r.name,score:r.score,city:r.city,industry:r.industry,state:r.state};});
    var now=new Date(), pad=function(n){return (n<10?'0':'')+n;};
    var tag='结束使用 '+now.getFullYear()+'-'+pad(now.getMonth()+1)+'-'+pad(now.getDate())
      +' '+pad(now.getHours())+':'+pad(now.getMinutes());
    btn.disabled=true;
    if(msg){msg.style.color='#8a94a6';msg.textContent='保存中…';}
    fetch(SEM_BASE+'/api/fair/test-save',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({tag:tag,top_n:12,
        browser:{profile:{major:P.major,home_city:P.home_city,region:P.region,
                          fair_id:P.fair_id,intended_jobs:P.intended_jobs,
                          weights:(wOverride||P.weights)},
                 top:top},
        note:P.fair_id?('会话画像 '+P.fair_id):''})})
    .then(function(r){return r.json();}).then(function(d){
      if(msg){
        msg.style.color=d&&d.ok?'#0f9960':'#c0392b';
        msg.textContent=d&&d.ok?('已存入测试记录 #'+d.id+'（'+d.n_rows+' 家企业）')
          :('保存失败：'+((d&&d.error)||'未知原因'));
      }
      btn.disabled=false;
    }).catch(function(){
      if(msg){msg.style.color='#c0392b';msg.textContent='保存失败：连不上服务';}
      btn.disabled=false;
    });
  };
}

/* ---------- v12 测试数据库：保存本次填写 + 排序结果 ---------- */
function testSaveBox(rows){
  var hf=D.hard_filter||{};
  var hfLine=hf.raw_text
    ? '硬约束「'+e(hf.raw_text)+'」已剔除 <b>'+hf.dropped_count+'</b> 家'
    : '未设硬约束';
  return '<details style="margin:18px 0 0;border-top:1px dashed #cfd6e4;padding-top:10px">'
    + '<summary style="cursor:pointer;font-size:12px;color:#41506b">'
    + '实验记录：保存本次填写与排序结果 / 查看并删除历史记录</summary>'
    + '<div class="note" style="font-size:12px;margin:8px 0">'
    + '当前共 '+rows.length+' 家企业参与排名；'+hfLine
    + '；教培类：'+(hf.accept_no_major?'已纳入':'已剔除')
    + '<br>测试跑出来的记录可逐条删除，只保留真人跑的；删除不影响企业库和画像。'
    + ' <a href="/tests.html" target="_blank" style="color:#2563eb">打开独立测试记录页 →</a>'
    + '</div>'
    + '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">'
    + '<input id="tst-tag" placeholder="标签：会场名 / 组别，如 南大场-A组" '
    +   'style="flex:1;min-width:180px;padding:6px 8px;border:1px solid #cfd6e4;border-radius:5px;font-size:12px">'
    + '<input id="tst-sid" placeholder="问卷编号（选填）" '
    +   'style="width:130px;padding:6px 8px;border:1px solid #cfd6e4;border-radius:5px;font-size:12px">'
    + '<button type="button" class="btn btn-p" data-test-save>保存到测试库</button>'
    + '<span id="tst-msg" style="font-size:12px;color:#0f9960"></span>'
    + '</div>'
    + '<div id="tst-list" style="margin-top:10px"></div>'
    + '</details>';
}
function bindTestSave(box){
  var btn=box.querySelector('[data-test-save]');
  if(!btn) return;
  var list=box.querySelector('#tst-list');

  // 历史记录列表：逐条查看「填了什么 / 排出了什么」，逐条删除测试脏数据
  function loadList(){
    if(!list) return;
    list.innerHTML='<span style="font-size:12px;color:#8a94a6">读取记录中…</span>';
    fetch('/api/fair/test-list?limit=50').then(function(r){return r.json();}).then(function(d){
      var items=(d&&d.items)||[];
      if(!items.length){ list.innerHTML='<div class="note" style="font-size:12px">暂无测试记录。</div>'; return; }
      var h='<div style="font-size:12px;color:#41506b;margin:4px 0 6px">共 '+items.length+' 条（最新在前）</div>'
        + '<div style="max-height:280px;overflow:auto;border:1px solid #e2e7f0;border-radius:6px">';
      items.forEach(function(it){
        h+='<div style="display:flex;gap:8px;align-items:center;padding:6px 8px;border-bottom:1px solid #eef1f6;font-size:12px;flex-wrap:wrap">'
          + '<span style="color:#8a94a6;min-width:30px">#'+it.id+'</span>'
          + '<span style="color:#8a94a6;min-width:118px">'+e(it.created_at)+'</span>'
          + '<b style="min-width:120px;max-width:190px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">'+e(it.tag||'未命名')+'</b>'
          + '<span style="min-width:100px">'+e(it.major||'—')+'</span>'
          + '<span style="color:#8a94a6">'+it.n_rows+' 家</span>'
          + (it.hard_filter?'<span style="color:#b7791f" title="'+e(it.hard_filter)+'">硬约束</span>':'')
          + '<button type="button" class="btn btn-g" data-test-view="'+it.id+'">查看</button>'
          + '<button type="button" class="btn btn-g" data-test-del="'+it.id+'" style="color:#c0392b;border-color:#e6b3b3">删除</button>'
          + '</div>'
          + '<div id="tst-detail-'+it.id+'" style="display:none;padding:8px 10px;background:#f7f9fc;font-size:12px;line-height:1.7"></div>';
      });
      h+='</div>';
      list.innerHTML=h;
      list.querySelectorAll('[data-test-view]').forEach(function(b){
        b.onclick=function(){
          var pane=list.querySelector('#tst-detail-'+b.dataset.testView);
          if(!pane) return;
          if(pane.style.display!=='none'){ pane.style.display='none'; return; }
          pane.style.display='block'; pane.textContent='读取中…';
          fetch('/api/fair/test-detail?id='+b.dataset.testView).then(function(r){return r.json();}).then(function(dd){
            var it=(dd&&dd.item)||{}, top=it.top||[];
            pane.innerHTML='<div><b>输入</b>：专业 '+e(it.major||'—')
              +'；权重 '+e(JSON.stringify(it.weights||{}))+'</div>'
              +'<div>意向岗位 '+e((it.intended||[]).join('、')||'—')
              +'；硬约束 '+e(it.hard_filter||'无')+'</div>'
              +'<div style="margin-top:4px"><b>输出前 '+top.length+' 名</b>：'
              + top.map(function(t,i){ return (i+1)+'. '+e(t.name)+' ('+t.score+')'; }).join('　')
              +'</div>'
              +'<div>硬约束剔除 '+((it.dropped||[]).length)+' 家；备注 '+e(it.note||'—')+'</div>';
          }).catch(function(){ pane.textContent='读取失败'; });
        };
      });
      list.querySelectorAll('[data-test-del]').forEach(function(b){
        b.onclick=function(){
          var id=b.dataset.testDel;
          if(!window.confirm('确定删除测试记录 #'+id+'？删除后不可恢复，真人跑的记录请保留。')) return;
          b.disabled=true;
          fetch('/api/fair/test-delete',{method:'POST',headers:{'Content-Type':'application/json'},
            body:JSON.stringify({id:id})}).then(function(r){return r.json();}).then(function(dd){
            if(dd&&dd.ok){ loadList(); }
            else { b.disabled=false; window.alert('删除失败：'+((dd&&dd.error)||'未知原因')); }
          }).catch(function(){ b.disabled=false; window.alert('删除失败：连不上服务'); });
        };
      });
    }).catch(function(){
      if(list) list.innerHTML='<span style="font-size:12px;color:#c0392b">读取失败（连不上服务）</span>';
    });
  }
  loadList();

  btn.onclick=function(){
    var tagEl=box.querySelector('#tst-tag'), sidEl=box.querySelector('#tst-sid');
    var msg=box.querySelector('#tst-msg');
    var tag=(tagEl&&tagEl.value||'').trim();
    if(!tag){
      if(msg){msg.style.color='#c0392b';msg.textContent='先填个标签，否则以后分不清是哪一场';}
      return;
    }
    btn.disabled=true;
    if(msg){msg.style.color='#8a94a6';msg.textContent='保存中…';}
    fetch('/api/fair/test-save',{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({tag:tag,sid:(sidEl&&sidEl.value||'').trim(),top_n:12})
    }).then(function(r){return r.json();}).then(function(d){
      if(msg){
        msg.style.color=d&&d.ok?'#0f9960':'#c0392b';
        msg.textContent=d&&d.ok
          ? ('已保存（记录 #'+d.id+'，'+d.n_rows+' 家企业）')
          : ('保存失败：'+((d&&d.error)||'未知原因'));
      }
      if(d&&d.ok) loadList();
      btn.disabled=false;
    }).catch(function(err){
      if(msg){msg.style.color='#c0392b';msg.textContent='保存失败：连不上服务';}
      btn.disabled=false;
    });
  };
}

/* 「算不出来就不给看」的占位块。busy 类是等结果，failed 类给重试入口。
   这里绝不渲染任何企业行——旧榜一旦出现就会被当成本次结论。 */
function blockHtml(kind){
  var busy=(kind==='busy'||kind==='preview-busy');
  var accent=busy?'#1f6feb':'#c0392b';
  var border=busy?'#cfe3ff':'#ffd7d7';
  var bg=busy?'#f5f9ff':'#fff8f8';
  var title=busy?'正在按你的画像重算':'这次没算出来';
  var desc=busy
    ? ('这轮要重新判定命中 / 排除、复核岗位对口度，通常 1–3 分钟，算完会自动显示排行。'
       +'<br><span style="color:#7b8492">算完之前不显示排行 —— 不把上一个画像的名次当成你的结果。</span>')
    : ('重算失败、超时或连不上服务，所以这里不显示排行。'
       +'<br><span style="color:#7b8492">没有结果就不给看旧画像的榜单，避免误当成本次结论。</span>');
  var btn=busy?''
    :'<button type="button" id="block-retry" style="margin-top:16px;padding:8px 20px;border:0;'
     +'border-radius:8px;background:#1f6feb;color:#fff;font-size:14px;cursor:pointer">重新算一次</button>';
  return '<div style="max-width:560px;margin:56px auto;padding:30px 26px;border:1px solid '+border
    +';border-radius:14px;background:'+bg+';text-align:center;font-size:14px;color:#33404f;line-height:1.8">'
    +'<div style="font-size:17px;font-weight:700;margin-bottom:10px;color:'+accent+'">'+title+'</div>'
    +'<div>'+desc+'</div>'+btn+'</div>';
}
function bindBlock(box){
  var b=box.querySelector('#block-retry');
  if(!b) return;
  b.onclick=function(){
    b.disabled=true; b.textContent='正在重试……';
    /* 清掉预览缓存再拉一次：signature 相同会被当成“已请求过”，必须重置。 */
    PREVIEW=null; COMPUTE_STATE='idle'; lastSig='';
    refreshFromServer(); render();
  };
}

/* 2026-12-06：重绘保住展开状态。
   render() 每次都 box.innerHTML=html 全量重建，<details> 的 open 会全部丢失。
   而版本轮询（15s）、薪资轮询（60s）、画像 sig 轮询（1.2s）、MutationObserver
   都会触发重绘——学生刚点开的「补充信息 / 细节与出处」过几秒就自己合上，
   甚至点开瞬间被冲掉，看着像「展开不动」。这里重绘前记下哪些是展开的，
   重绘后按同样位置恢复；默认折叠的仍然默认折叠，只有用户点过的才复原。 */
function foldKey(d){
  var row=d.closest?d.closest('.row'):null;
  var scope=(row&&row.id)?row.id:'root';
  var sm=d.querySelector('summary');
  var label=sm?String(sm.textContent||'').replace(/\s+/g,' ').replace(/\d+/g,'#').trim().slice(0,60):'';
  return scope+'|'+label;
}
function captureFolds(box){
  var s={};
  box.querySelectorAll('details').forEach(function(d){ if(d.open) s[foldKey(d)]=1; });
  return s;
}
function restoreFolds(box,s){
  if(!s) return;
  box.querySelectorAll('details').forEach(function(d){ if(s[foldKey(d)]) d.open=true; });
}

function render(){
  const box=document.getElementById('mres');
  if(!box) return;
  /* 报告视图（?report=1 / ?detail=）下，采集流程留下的「导入名单」卡片只剩一个
     白色空壳（标题和输入框都被隐藏了，padding 还留着），首屏看着像没加载完。
     这里按「有没有可见子元素」判断，有内容的卡片不动。 */
  (function(){
    const q=new URLSearchParams(location.search);
    if(q.get('report')!=='1' && !q.get('detail')) return;
    document.querySelectorAll('.mb-card').forEach(function(el){
      const any=Array.prototype.some.call(el.children, function(ch){
        return ch.getBoundingClientRect().height>2;
      });
      if(!any) el.style.display='none';
    });
  })();
  const P=getProfile();
  /* 当前画像的意向若不在 payload 的语义映射里（换画像 / 现场新勾），
     先让服务端补判；拿不到就用本地规则兜底，不阻塞首屏。 */
  ensureSemantics(P.intended_jobs);
  const allRows=recompute(P);
  /* 本地规则判成命中、payload 里没有复核结论的对子（现场新填意向）→ 成批补复核。
     只收 via='rule' 的：语义映射命中的本来就来自大模型，不重复判。 */
  const _unv=[];
  allRows.forEach(function(r){
    (r.intent_matches||[]).forEach(function(m){
      if(m.via==='rule' && hvGet(m.intent,m.job)===null) _unv.push([m.intent,m.job]);
    });
  });
  if(_unv.length) ensureVerify(_unv);
  /* 换画像后 payload 里的 hit/inferred 统计是按旧画像的，这里按当前结果重数 */
  const _hitN=allRows.filter(function(r){return r.state==='hit';}).length;
  const _infN=allRows.filter(function(r){return r.state==='inferred';}).length;
  const _customNow=isCustomProfile(P);
  /* ── 算不出来就不给看（2026-11-29 用户拍板）──
    三种情况一律遮住排行，只显示状态：
      ① 服务端正按新画像重算（COMPUTE_STATE=busy）
      ② 重算失败 / 超时 / 连不上（failed）
      ③ 换画像但预览还没算出来（preview-busy / preview-failed）
    理由：把上一个画像的名次显示出来，学生就会当成这次的结果读。 */
  if(_customNow || COMPUTE_STATE!=='idle'){
    var _pvSame=(PREVIEW && PREVIEW.sig===_psig(P));
    var _pvReady=_pvSame && PREVIEW.byName && Object.keys(PREVIEW.byName).length;
    var _block=null;
    if(COMPUTE_STATE==='busy') _block='busy';
    else if(COMPUTE_STATE==='failed') _block='failed';
    else if(_customNow && !_pvReady) _block=(_pvSame && !PREVIEW.inflight)?'preview-failed':'preview-busy';
    if(_block){
      box.innerHTML=blockHtml(_block);
      bindBlock(box);
      currentRows=[];
      return;
    }
  }
  const rows=allRows.filter(function(r){
    /* 2026-11-29：删高可信/校验异常两个筛选项——前者读的 r.trust 在
       MatchDecision 重构后已不存在（永远是 undefined，筛不出东西），后者依赖
       已删的 confidence。换成真实维度：缺口 / 来源类型。 */
    if(filter==='gap') return (r.gaps||[]).length>0;
    if(filter==='infer') return r.state==='inferred';
    return true;
  });
  /* 与你的方向无关的家数（业务判定 no）：只用于顶部计数，卡片渲染见下方折叠组 */
  const _noN=rows.filter(function(r){
    return r.biz_fit && r.biz_fit.fit==='no' && !r.state_recalc;
  }).length;
  /* 复检判 no 的**总家数**：后端已撤出榜单、只留在 payload.biz_fit_no 的那批，
     加上换画像后本地才判出 no、还没被撤掉的那几行（去重后相加）。 */
  const _noArch=(D.biz_fit_no&&D.biz_fit_no.items)||[];
  const _noArchNames={};
  _noArch.forEach(function(it){ if(it&&it.name) _noArchNames[it.name]=1; });
  const _noAll=_noArch.length
    + rows.filter(function(r){
        return r.biz_fit && r.biz_fit.fit==='no' && !r.state_recalc && !_noArchNames[r.name];
      }).length;
  if(sortMode==='booth'){
    rows.sort(function(a,b){
      return String(a.booth||'zzz').localeCompare(String(b.booth||'zzz'),'zh',{numeric:true});
    });
    // 导逛模式下补站位，避免卡片仍写「队列第 N 位」与实际位置不符。
    rows.forEach(function(r,i){ r.tour_pos=i+1; });
  }
  if(sortMode==='hit'){
    // 「只看命中」模式：对口分层提到最前（2026-11-18），层内先排 state=hit，
    // 再按分。推断企业分数再高也不越过有实岗的企业；只看得见管培生的垫层。
    // 现场确认不招的照旧垫底；层内同分用 展位号→名称 定确定性次序。
    rows.sort(function(a,b){
      const an=(feedback[a.name]||{}).result==='no'?1:0;
      const bn=(feedback[b.name]||{}).result==='no'?1:0;
      const ao=onlyAsk(a)?1:0, bo=onlyAsk(b)?1:0;
      const at=fitTier(a), bt=fitTier(b);
      const ah=a.state==='hit'?0:1, bh=b.state==='hit'?0:1;
      const as=(a.sector&&a.sector.rank!=null)?a.sector.rank:0;
      const bs=(b.sector&&b.sector.rank!=null)?b.sector.rank:0;
      return (an-bn) || (at-bt) || (ah-bh) || (ao-bo) || (as-bs) || (b.score-a.score)
        || String(a.booth||'999').localeCompare(String(b.booth||'999'))
        || a.name.localeCompare(b.name);
    });
    rows.forEach(function(r,i){ r.hit_pos=i+1; });
  }
  const fbKeys=Object.keys(feedback);
  const fbYes=fbKeys.filter(function(k){return feedback[k].result==='yes';}).length;
  const fbNo=fbKeys.length-fbYes;
  const live=P.is_session?'<span style="color:#0f9960">● 已接入本次采集画像 '+e(P.fair_id)+'</span>'
                      :(P.is_server?'<span style="color:#0f9960">● 正在使用服务端最近一次采集的画像 '+e(P.fair_id)+'（本标签页未走采集流程，结果已按该画像算好）</span>'
                      :'<span style="color:#b7791f">○ 尚未生成画像，正在用默认画像演示</span>');
  // 缓存体检：payload 里带着每一项结论是不是「本版代码」算出来的。
  // 以前改完规则忘了清缓存，页面照旧显示旧结论且完全看不出来；现在摆在明面上。
  const _cacheNote=(function(){
    const cs=D.cache_status||{}, ks=Object.keys(cs);
    if(!ks.length) return '';
    const ok=ks.filter(function(k){return cs[k].ok;}).length;
    const bad=ks.filter(function(k){return !cs[k].ok;});
    return '<b>缓存体检</b>：'+ks.length+' 项，本版代码生成 '+ok+' 项'
      +(bad.length ? '；<span style="color:#b7791f">需注意：'+bad.map(function(k){
          return k+'（'+cs[k].why+'）';}).join('；')+'</span>'
        : '；全部与当前代码一致')+'<br>';
  })();
  const _infoHtml='<div class="note" style="background:#eff4ff;border:1px solid #d6e4ff;border-radius:8px;'
    +'padding:9px 12px;margin:0 0 14px;font-size:12px;line-height:1.8">'
    +'<b>三端协调报告 · v7 现场回流 / 展位动线</b>　'+live+'<br>'
    +'数据生成于 '+e(fmtGen(D.generated_at))+'<br>'
    +(_customNow
      ? '<span style="color:#b7791f">⚠ 当前画像来自浏览器本地（'+e(P.fair_id)+'），'
        +'<b>分数、岗位命中/层级提示已按这套画像重算</b>；企业理由、现场提问、'
        +'缺口说明仍是服务端「'+e(D.active_fair_id)+'」那份，只作展示。'
        +'要跑完整链路（含大模型重判命中）请把这套 JSON 提交到 /api/fair/profile。</span><br>'
      : '')
    +'写库：'+(P.saved_to_db
        ? '✓ 本次画像已写入 careersafari.db（'+e(P.db_fair_id)+'），匹配端已按它重建'
        : (P.db_fair_id ? '库内生效画像 '+e(P.db_fair_id)+'；本次会话尚未提交新画像'
                        : '未连接服务：点下载 JSON 后运行 fair_ingest.py --file 即可入库'))+'<br>'
    +'采集端：'+e(P.major)+' / 勾选岗位 '+e((P.intended_jobs||[]).join('、')||'—')
      +' / 家乡 '+e(P.home_city)+' / 期望城市 '+e(P.region)
      +' / 权重 '+Object.keys(P.weights).map(function(k){return k+':'+P.weights[k];}).join('、')+'<br>'
    +'企业端：'+e(D.sources['企业端'])+'<br>匹配端：'+e(D.sources['匹配端'])
      +'；结论已与企业端 JD / 行业做事实校验<br>'
    +_cacheNote
    +((D.roster&&D.roster.count)
        ? '名单口径：本榜只排这场名单里的 <b>'+D.roster.count+'</b> 家，已进榜 '
          +(D.roster.in_rank||0)+' 家'
          +((D.roster.missing||[]).length
              ? '；另有 <b>'+(D.roster.missing||[]).length+'</b> 家没进榜'
                +'（<span title="'+e((D.roster.missing||[]).slice(0,12).map(function(m){return m.name+'：'+(m.why||'');}).join('\n'))+'">悬停看企业名</span>）'
              : '')+'<br>'
        : '')
    +'共 '+D.stats.companies+' 家 / '+D.stats.jobs+' 条岗位；明确命中 '+_hitN
      +' · 推断 '+_infN
      +(_customNow?'（按当前画像重算）':'')
      +'；待确认项按类型标出（缺口/推断/核实/追问/大类），用户自己判断'
      +'；已拦截可疑岗位名 '+(D.stats.masked_job_names||0)+' 个、证据等级纠错 '
      +(D.stats.state_fixes||0)+' 家（企业照常排序，不删功能）<br>'
    +'现场回流：'+e(D.sources['现场回流']||'fair_feedback 表')
      +'；本次已核实 '+fbKeys.length+' 家（招 '+fbYes+' / 不招 '+fbNo+'），'
      +'不招的排到队尾但不删除<br>'
    +'<b>改了画像或权重，这份报告会自动重算</b>（分数、算分依据、现场提问、队列位次与顺延目标）。<br>'
    +'<b>现场进度</b>：已逛 '+visited+' 家 · 剩余 '+remainMin+' 分钟 · 队列还有 '
      +Math.max(0,rows.length-visited)+' 家待看。点卡片里的按钮会同步推进。'
    +'</div>'
    +'<div class="note" style="font-size:12px;margin:0 0 10px">'
    +'<b>各维权重微调</b>（改完立即重算，不必回采集端重新生成画像）：'
    + Object.keys(P.weights).filter(function(k){
        // 数据不可用的维度（当前是成长性）不参与微调：调它只会让分数虚降。
        return !(D.weights_disabled&&D.weights_disabled[k]);
      }).map(function(k){
        return '<span style="display:inline-block;margin:0 10px 0 0">'
          +e(DIM_LABEL[k]||k)+' <b>'+P.weights[k]+'</b> '
          +'<button type="button" class="btn btn-g" data-wk="'+k+'" data-wd="-5">−5</button> '
          +'<button type="button" class="btn btn-g" data-wk="'+k+'" data-wd="5">+5</button></span>';
      }).join('')
    + ' <button type="button" class="btn btn-g" data-wreset="1">恢复画像权重</button>'
    + (D.weights_disabled&&Object.keys(D.weights_disabled).length
        ? '<div class="note" style="font-size:12px;margin:6px 0 0">'
          + Object.keys(D.weights_disabled).map(function(k){
              return '<b>'+e(DIM_LABEL[k]||k)+'</b>：'+e(D.weights_disabled[k]);}).join('<br>')
          + '</div>' : '')
    + '</div>'
    +'<div class="btns" style="margin:0 0 12px">'
    + [['all','全部'],['gap','有信息缺口'],['infer','只看推断待核实']]
        .map(function(x){return '<button type="button" class="btn '+(filter===x[0]?'btn-p':'btn-g')
          +'" data-filter="'+x[0]+'">'+x[1]+'</button>';}).join('')
    + '<button type="button" class="btn btn-g" data-export="1">导出当前队列 JSON</button>'
    + '</div>';

  /* v11：列表页默认只给「按排名 / 按展位排行」两个显示选项。
     原有统计说明、权重微调、筛选、导出一条不删，收进折叠区；
     点企业卡片进另一个页面看完整报告。 */
  let html='';
  if(DETAIL_NAME){
    const t=rows.findIndex(function(r){return r.name===DETAIL_NAME;});
    if(t<0){
      /* 榜单外：给简版档案（档案 + 岗位 + 补充线索），而不是一句「没找到企业」。
         这些公司确实不在当前画像的匹配结果里，但档案与线索照样该看得到。 */
      const off=offBoardCard(DETAIL_NAME);
      html= off
        ? ('<div class="btns" style="margin:0 0 10px">'
            + '<a class="btn btn-p" href="'+e(location.pathname)+'?report=1">← 返回完整排行列表（共 '
            + rows.length+' 家）</a></div>'
            + '<div class="note" style="font-size:12.5px;margin:0 0 12px;background:#fff7e6;'
            + 'border:1px solid #ffe0a3;border-radius:8px;padding:9px 12px;line-height:1.7">'
            + '⚠ <b>'+e(DETAIL_NAME)+'</b> 不在你当前方向的匹配榜单里（共 '+rows.length
            + ' 家已排）。这里展示的是它的<b>企业档案、岗位清单与补充线索</b>，不带匹配分与排名。</div>'
            + off)
        : ('<div class="note">没找到企业：'+e(DETAIL_NAME)
            +'。<a href="'+e(location.pathname)+'?report=1">返回排行列表</a></div>');
    }else{
      const cur=rows[t], prevT=rows[t-1], nextT=rows[t+1];
      /* 单家企业完整报告钻取页：只保留返回与上一家/下一家导航。
         原先常显一段黄底「排名没少」自证说明——那是给评审解释界面行为的，
         对学生是噪声（返回按钮就在正上方），2026-12-06 移除。 */
      html='<div class="btns" style="margin:0 0 10px">'
        + '<a class="btn btn-p" href="'+e(location.pathname)+'?report=1">← 返回完整排行列表（共 '
        + rows.length+' 家）</a></div>'
        + '<div class="btns" style="margin:0 0 12px">'
        + (prevT?'<a class="btn btn-g" href="'+e(location.pathname)
          + '?detail='+encodeURIComponent(prevT.name)+'">← 上一家（第 '+prevT.rank+' 位）</a> ':'')
        + (nextT?'<a class="btn btn-g" href="'+e(location.pathname)
          + '?detail='+encodeURIComponent(nextT.name)+'">下一家（第 '+nextT.rank+' 位）→</a>':'')
        + '</div>'
        + '<div class="note" style="font-size:12px;margin:0 0 12px"><b>完整报告 · '
        + e(cur.name)+'</b>　展位 '+e(cur.booth||'—')
        + ' · 推荐序第 '+cur.rank+' 位 / 共 '+rows.length
        + ' 位 · 排序分 '+cur.score+'　'+live+'</div>'
        + rowHTML(cur, t, P)
        + '<details style="margin:12px 0"><summary style="cursor:pointer;font-size:12px">'
        + '本页完整信息（统计 / 权重微调 / 筛选 / 导出 / 现场进度）</summary>'
        + _infoHtml + '</details>';
    }
  }else{
    /* 2026-12-06：顶部信息条只留学生决策要用的「共几家 / 命中几家 / 我的意向岗位」。
       岗位总数、撤出数、工程时间戳属于采集端/评审视角，挪到「更多设置」折叠区，
       常显一行不再挤成两行。 */
    html='<div class="note" style="font-size:12px;line-height:1.75;margin:0 0 10px"><b style="white-space:nowrap">共 '
      + D.stats.companies+' 家</b>　'+live
      + ' · 明确命中 '+_hitN+' / 推断 '+_infN
      + ' · 意向岗位 '+e((P.intended_jobs||[]).join('、')||'—')+'</div>'
      + hardFilterNote(_customNow)
      + '<div class="btns" style="margin:0 0 12px">'
      + '<button type="button" class="btn '+(sortMode==='queue'?'btn-p':'btn-g')
        +'" data-sort="queue">按分数排序</button>'
      + '<button type="button" class="btn '+(sortMode==='booth'?'btn-p':'btn-g')
        +'" data-sort="booth">按展位排行</button>'
      + '<button type="button" class="btn '+(sortMode==='hit'?'btn-p':'btn-g')
        +'" data-sort="hit">明确命中优先</button>'
      + '</div>'
      + '<details style="margin:0 0 12px"><summary style="cursor:pointer;font-size:12px">'
      + '更多设置 / 完整信息（统计 · 权重微调 · 筛选 · 导出 · 现场进度）</summary>'
      // 演示/验收常要换一套画像看效果，入口放这里：学生正常浏览不会碰到。
      + '<div style="font-size:12px;margin:8px 0 10px">换个身份看效果：'
      + '<a href="/test_users.html" target="_blank">测试数据（3 套随机画像）</a>'
      + ' · <a href="/tests.html" target="_blank">测试记录</a></div>'
      + _infoHtml + '</details>';
  }
  // v12 测试数据库：把本次填写与排序结果存一条记录，供现场实验分析。
  // 只在自己跑实验时用，学生正常浏览不会误触（按钮在折叠区里，且要填标签才保存）。
  html+=testSaveBox(rows);
  let idx=0;
  // 排名模式不再按「命中/推断/不对口」分组渲染——那会把全局分数顺序打乱，
  // 出现第 4 名分数低于第 5 名的情况。现在只有一条连续的榜单，名次即分数序；
  // 岗位状态仍逐条显示在卡片上（展示，不影响名次）。
  /* 业务判定为「与你的方向无关」（biz_fit.fit='no'）的企业：不进排行，
     收到列表底部一个折叠组里。数据、展位号、导逛路线一律不动 ——
     0 岗 ≠ 不招，这里只是「这次别把排队时间花在那里」。
     换画像后 payload 的判定不再对应当前意向（state_recalc），就不折叠。 */
  const _noRows = rows.filter(function(r){
    return r.biz_fit && r.biz_fit.fit==='no' && !r.state_recalc;
  });
  const _mainRows = _noRows.length
    ? rows.filter(function(r){ return _noRows.indexOf(r)<0; })
    : rows;
  const groups = sortMode==='booth'
    ? [['t1','按会场序列号（展位号）顺序 · 走一遍不折返 · 评分照常显示', _mainRows]]
    : [['t1','按排序分从高到低 · 可信度与岗位状态仅作提示，不影响名次', _mainRows]];
  if(!DETAIL_NAME){
    groups.forEach(function(g){
      const rs=g[2];
      if(!rs.length) return;
      html+='<div class="tier '+g[0]+'"><div class="tier-h">'+g[1]+' <em>'+rs.length+' 家</em></div>';
      rs.forEach(function(r){ html+=rowBrief(r,idx++,P); });
      html+='</div>';
    });
    /* 复检判「方向不交叉」（no）的企业：**不在榜上**，只在这里留档。
       2026-11-18 用户明确：「复检判 no 的应该 pass，不是放后」。所以这里不再
       渲染成卡片、不给名次不给分，只列名字 + 理由，点开可核对。
       后端 match_rows 已把它们从 rows 里撤走（进 payload.biz_fit_no）；这段
       同时兜住换画像 / 预览路径里本地判出 no 的行。 */
    const _noList=(D.biz_fit_no&&D.biz_fit_no.items)||[];
    const _noSeen={};
    const _archive=[];
    _noList.forEach(function(it){
      if(!it||!it.name||_noSeen[it.name]) return;
      _noSeen[it.name]=1;
      _archive.push({name:it.name, why:it.why||'主营复核判方向不交叉'});
    });
    _noRows.forEach(function(r){
      if(_noSeen[r.name]) return;
      _noSeen[r.name]=1;
      _archive.push({name:r.name, why:(r.biz_fit&&r.biz_fit.basis)
        ? ('主营复核判方向不交叉：'+r.biz_fit.basis) : '主营复核判方向不交叉'});
    });
    if(_archive.length){
      html+='<details class="tier" style="margin:14px 0 0">'
        + '<summary class="tier-h" style="cursor:pointer">'
        + '已撤出榜单 · 不在榜上 <em>'+_archive.length+' 家</em>'
        + '<span style="font-weight:400;font-size:12px;color:#8a94a6;margin-left:8px">'
        + '公告里没有对口岗 / 主营复核判方向不交叉 / 主营不是这一行——一律撤出榜单，'
        + '不给名次、不占排队时间；展位号与岗位数据都还在，导逛路线不变</span></summary>'
        + '<div style="padding:8px 0 0;font-size:12.5px;line-height:1.9">';
      _archive.forEach(function(it){
        html+='<div style="color:#5c6675">· <b>'+e(it.name)+'</b> — '+e(short(it.why,120))+'</div>';
      });
      html+='</div></details>';
    }
    /* 榜单末尾：结束使用按钮（一键存测试记录） */
    html+=endSessionBar();
  }
  currentRows=rows;
  /* 重绘前记住用户手动展开的折叠项；重绘后原位恢复。
     默认折叠项不受影响（没被点过就不在快照里）。 */
  var _foldState=captureFolds(box);
  suppress=true;
  box.innerHTML=html;
  restoreFolds(box,_foldState);
  /* 2026-12-06：完整报告页的折叠区一律默认折叠。
     原来详情页强制 d.open=true 把「补充信息」「细节与出处」全展开，
     学生一进来先看到判定日志和出处，不是要读的东西。要看自己点开。 */
  bindTestSave(box);
  bindEndSession(box);
  /* 数据版本轮询：重建 payload 后，开着的报告页 15 秒内感知并自动刷新。
     只在独立报告视图（?report=1 / ?detail=）才自动 reload ——
     采集对话页里报告是内嵌挂载的，自动 reload 会把学生填到一半的对话清零
     （2026-11-15 修复：采集页只提示，不刷新）。 */
  (function(){
    if(window.__verPoll) return; window.__verPoll=1;
    /* REPORT_VIEW：独立报告页（?report=1 / ?detail=）+ 匹配端独立页
       （build 注入 window.__FORCE_REPORT=1，URL 没有参数但整页就是报告）。
       匹配端过去被当成「对话内嵌」只弹 8 秒横幅不刷新，用户看到的数据
       时间戳一直是旧版（2026-11-19 用户踩坑）。 */
    const REPORT_VIEW = (DETAIL_NAME
      || new URLSearchParams(location.search).get('report')==='1'
      || window.__FORCE_REPORT===1);
    setInterval(function(){
      if(document.hidden) return;
      fetch(SEM_BASE+'/api/fair/version').then(function(r){return r.json();}).then(function(v){
        if(v&&v.generated_at&&D.generated_at&&v.generated_at!==D.generated_at
           &&!window.__verWarn){
          window.__verWarn=1;
          const b=document.createElement('div');
          b.style.cssText='position:fixed;top:0;left:0;right:0;z-index:9999;'
            +'background:#fff7e6;border-bottom:1px solid #ffe0a3;padding:10px 14px;'
            +'font-size:13px;color:#b7791f';
          if(REPORT_VIEW){
            /* 2026-11-29：这里原来是 location.reload()，是个刷新死循环的隐患——
               页面是静态文件、内嵌的 payload 永远是构建那一版，reload 后 generated_at
               照样对不上，于是「3 秒后刷新」-> 又对不上 -> 再刷新，用户看到的就是
               「匹配端老是不断刷新」。改成直接拉 API 重渲染（不 reload）：
               refreshFromServer 会同步 D.generated_at，条件自然收敛。 */
            b.textContent='⚠ 数据已更新（'+fmtGen(v.generated_at)+'），正在载入新版结果……';
            document.body.appendChild(b);
            setTimeout(function(){
              b.remove(); window.__verWarn=0;
              if(window.__triRefresh) window.__triRefresh(); else location.reload();
            },1200);
          }else{
            /* 采集对话页：不能自动 reload（会把学生填到一半的对话清零），
               给一个手动「立即载入」按钮，横幅不再 8 秒自动消失。 */
            b.appendChild(document.createTextNode('ℹ 匹配端数据已更新（'+fmtGen(v.generated_at)+'）；本次不影响当前对话。'));
            const rb=document.createElement('button');
            rb.type='button';
            rb.textContent='立即载入新版（刷新页面）';
            rb.style.cssText='margin-left:10px;padding:2px 10px;border:1px solid #b7791f;'
              +'border-radius:4px;background:#fff;color:#b7791f;cursor:pointer;font-size:12px';
            rb.onclick=function(){ location.reload(); };
            b.appendChild(rb);
            document.body.appendChild(b);
          }
        }
      }).catch(function(){});
    },15000);
  })();
  setTimeout(function(){suppress=false;},60);
  box.querySelectorAll('[data-wk]').forEach(function(b){
    b.onclick=function(){
      if(!wOverride) wOverride=Object.assign({},P.weights);
      const k=b.dataset.wk, d=+b.dataset.wd;
      wOverride[k]=Math.max(0,(Number(wOverride[k])||0)+d);
      const sum=Object.keys(wOverride).reduce(function(n,x){return n+wOverride[x];},0)||1;
      Object.keys(wOverride).forEach(function(x){ wOverride[x]=+(wOverride[x]/sum*100).toFixed(1); });
      render();
    };
  });
  box.querySelectorAll('[data-wreset]').forEach(function(b){
    b.onclick=function(){ wOverride=null; render(); };
  });
  box.querySelectorAll('[data-filter]').forEach(function(b){
    b.onclick=function(){ filter=b.dataset.filter; render(); };
  });
  box.querySelectorAll('[data-sort]').forEach(function(b){
    b.onclick=function(){ sortMode=b.dataset.sort||'queue'; render(); };
  });
  box.querySelectorAll('[data-detail]').forEach(function(b){
    b.onclick=function(){
      window.open(location.pathname+'?detail='+encodeURIComponent(b.dataset.detail),'_blank');
    };
  });
  box.querySelectorAll('[data-fb]').forEach(function(b){
    b.onclick=function(){ saveFeedback(b.dataset.name, b.dataset.fb); };
  });
  box.querySelectorAll('[data-export]').forEach(function(b){
    b.onclick=function(){
      const out={generated_at:new Date().toISOString(), fair_id:P.fair_id,
                 weights:P.weights, sort_mode:sortMode,
                 rows:currentRows.map(function(r){
                   return {rank:r.rank,name:r.name,booth:r.booth,state:r.state,
                           provenance:r.provenance||null,score:r.score,effective_weight:r.effective_weight,
                           matched_jobs:r.matched_jobs,questions:r.questions,
                           feedback:feedback[r.name]||null};
                 })};
      try{
        const blob=new Blob([JSON.stringify(out,null,1)],{type:'application/json'});
        const a=document.createElement('a');
        a.href=URL.createObjectURL(blob); a.download='双选会现场队列.json'; a.click();
      }catch(err){ console.log('导出数据（当前环境不支持下载）',out); }
    };
  });
  box.querySelectorAll('[data-next]').forEach(function(b){
    b.onclick=function(){
      const t=rows.findIndex(function(r){return r.name===b.dataset.next;});
      const el=document.getElementById('tri-'+t);
      if(el){ el.scrollIntoView({behavior:'smooth',block:'start'}); el.style.outline='2px solid #2563eb'; }
      const cur=b.closest('.row'); if(cur) cur.style.opacity='.45';
      visitedSet[b.dataset.name||'']=1;
      visited++; remainMin=Math.max(0,remainMin-1); render();
    };
  });
  box.querySelectorAll('[data-done]').forEach(function(b){
    b.onclick=function(){
      const cur=b.closest('.row'); if(cur) cur.style.opacity='.45';
      visitedSet[b.dataset.name||'']=1;
      visited++; remainMin=Math.max(0,remainMin-8); render();
    };
  });
  injected=true;
}

function schedule(){ if(suppress) return; clearTimeout(timer); timer=setTimeout(render,700); }

/* #mres 出现后接管内容；同时持续监听采集端画像变化 */
let wait;
wait=setInterval(function(){
  const box=document.getElementById('mres');
  if(!box) return;
  clearInterval(wait);
  new MutationObserver(schedule).observe(box,{childList:true,subtree:true});
  setTimeout(function(){ if(!injected && !box.innerHTML.trim()) render(); },2500);
  refreshFromServer();          // v6：服务模式下先取库里最新画像重建过的报告
  loadFeedback();               // v7：取回现场核实结果（读本地缓存）
  bindFieldUI();                // 2026-12-04：关注项切换 + 现场薪酬表单（全局委托）
  loadPublishedSalary();        // 已审核的现场薪酬；变了才重绘
  setInterval(loadPublishedSalary, 60000);
  lastSig=JSON.stringify(getProfile());
  setInterval(function(){
    if(suppress) return;              /* 正在重绘时别插队，否则会和 render 互相触发 */
    const sig=JSON.stringify(getProfile());
    if(sig!==lastSig){ lastSig=sig; render(); }
  },1200);
},200);
})();
