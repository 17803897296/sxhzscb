(function(){
const D = __TRI_DATA__;
/* 采集端 fair.js 要按当前场次读报告页写入的关注项；D 原本只在本 IIFE 内，
   暴露同一引用，active_fair_id 后续刷新时两侧同步可见。 */
try { window.D = D; } catch (e) {}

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
let sortMode=(new URLSearchParams(location.search).get('sort')==='booth')?'booth':'hit'; // 推荐顺序(默认) / 按展位
/* 用户级「已去 / 已投递」标记：跨场记住，只在列表展示层按需去掉，不参与打分。 */
let hideMarks={applied:false, visited:false};
let userMarks={}, marksLoaded=false, marksLogin=false, marksSaving={}, marksPromise=null;
const MARKS_LS_KEY='fair_user_marks_v1', HIDE_MARKS_KEY='fair_hide_marks_v1';
try{
  const _hm=JSON.parse(localStorage.getItem(HIDE_MARKS_KEY)||'[]');
  if(Array.isArray(_hm)) _hm.forEach(function(k){
    if(k==='applied'||k==='visited') hideMarks[k]=true;
  });
}catch(err){}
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
/* 2026-12-12：线上沙箱的鉴权 cookie（__wb_rsc）是**会话级**的——杀掉 app 就丢。
   而 portal 里 iframe 加载的是 /fair.html（不带 sharecode），页面内所有
   fetch('/api/fair/*') 也不带；cookie 一没就 403，整页白屏，连提示都出不来。
   这里把 sharecode 从 URL 继承下来，自动补到同源 /api/* 请求与站内链接上，
   鉴权不再依赖 cookie（重开 app 也能进）。只做参数补全，不改任何业务逻辑。 */
(function(){
  var _sc='';
  try{ _sc=new URLSearchParams(location.search).get('sharecode')||''; }catch(err){}
  if(!_sc) return;
  window.__SC=_sc;
  var _f=window.fetch;
  if(_f){
    window.fetch=function(u,o){
      try{
        var s=(typeof u==='string')?u:(u&&u.url)||'';
        /* 同源相对路径全都补：静态资源 /js/* 同样要求 sharecode
           （实测不带参访问 /js/match.js 是 403），不只是 /api/* */
        var rel=(s.charAt(0)==='/' && s.charAt(1)!=='/');
        if(rel && s.indexOf('sharecode=')<0){
          var nu=s+(s.indexOf('?')>=0?'&':'?')+'sharecode='+encodeURIComponent(_sc);
          u=(typeof u==='string')?nu:new Request(nu,u);
        }
      }catch(err){}
      return _f.call(window,u,o);
    };
  }
  /* 站内链接（「← 四端工作台」等）同样补参：cookie 丢了点一下就是 403 */
  document.addEventListener('click',function(e){
    try{
      var t=e.target;
      var a=(t&&t.closest)?t.closest('a[href]'):null;
      if(!a) return;
      var h=a.getAttribute('href')||'';
      if(h.charAt(0)==='/' && h.indexOf('sharecode=')<0){
        a.setAttribute('href',h+(h.indexOf('?')>=0?'&':'?')+'sharecode='+encodeURIComponent(_sc));
      }
    }catch(err){}
  },true);
})();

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
  var _eid=(typeof fairEventId==='function')?fairEventId():'';
  var _url='/api/fair/payload'+(_eid?'?event_id='+encodeURIComponent(_eid):'');
  var tries=0;
  function go(){
    fetch(_url).then(function(r){return r.json();}).then(function(p){
      if(p && p.profile_missing){
        /* 切到场次但没填过这份画像：给明确入口，不显示上一场的榜单。 */
        COMPUTE_STATE='profile-missing'; lastSig=''; render(); return;
      }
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
      if(COMPUTE_STATE==='profile-missing') COMPUTE_STATE='idle';
      /* 必须同步 generated_at：否则 15 秒版本轮询会永远认为「数据已更新」，
         每轮都提示一次（甚至反复刷新），用户在匹配端看到的就是「一直刷」。 */
      if(p && p.generated_at) D.generated_at=p.generated_at;
      /* 名单/场次元信息先同步：空榜时也要靠它们区分「名单没发布」和「真没匹配」。 */
      if(p && p.roster) D.roster=p.roster;
      if(p && p.active_fair_id) D.active_fair_id=p.active_fair_id;
      if(p && p.stats) D.stats=p.stats;
      if(!p){ COMPUTE_STATE='failed'; render(); return; }
      if(!p.rows || !p.rows.length){
        /* 三种空态分开说：名单未发布 / 名单已发布但没有匹配 / 请求失败。 */
        COMPUTE_STATE=(p.roster && p.roster.pending) ? 'roster-pending' : 'no-match';
        render(); return;
      }
      if(COMPUTE_STATE==='roster-pending'||COMPUTE_STATE==='no-match') COMPUTE_STATE='idle';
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
  /* 换画像请求的指纹：意向/专业/家乡/权重任一变了都要重算；
     场次也进指纹，否则切场次会复用上一场的预览缓存。 */
  return [(typeof fairEventId==='function'?fairEventId():''),
          P.major||'', (P.intended_jobs||[]).join('|'), P.home_city||'', P.region||'',
          Object.keys(P.weights||{}).map(function(k){return k+'='+P.weights[k];}).sort().join(','),
          JSON.stringify(P.city_rank||{}), JSON.stringify(P.company_type_rank||{}),
          JSON.stringify(P.industry_rank||{})].join('~');
}
function previewFromServer(P){
  const sig=_psig(P);
  const _eid=(typeof fairEventId==='function')?fairEventId():'';
  const doc={fair_id:_eid||P.fair_id||'',
             identity:{major:P.major||''},
             answers:{intended_jobs:P.intended_jobs||[], tri_weights:P.weights||{},
                      city_rank:P.city_rank||{}, company_type_rank:P.company_type_rank||{},
                      industry_rank:P.industry_rank||{}, region:P.region||''},
             fair:{home_city:P.home_city||''}};
  /* tried 记「这个画像已经问过服务端」。/api/fair/preview 只返回能对上意向的
     那部分企业（实测 9–13 家 / 榜 40 行），没返回的行在渲染时必然被标
     preview_pending；若触发条件只看 pending，就会拿同一画像无限重发，
     每次都是 24.8s 的同步重算，表现为 app 一直「换画像预览」（2026-12-12）。 */
  PREVIEW={sig:sig, byName:{}, inflight:true, tried:sig};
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
      /* tried 必须带回去：预览只覆盖部分企业，没覆盖的行会一直标 pending；
         丢了 tried，下一轮 render 的守卫（tried!==sig）恒成立，就会重新发起
         预览 → PREVIEW 被重置成空 → 遮罩判断看到 byName 空又把排行遮住，
         表现为「判定完了排行永远不出来、一直转预览」（2026-12-12 用户实测）。 */
      PREVIEW={sig:sig, byName:byName, inflight:false, tried:sig};
      window.__previewState='done rows='+(j.rows||[]).length;   /* 诊断探针 */
      semNote('换画像预览完成：已按服务端重算结果展示（生效画像未变）。');
      lastSig=''; render();
    })
    .catch(function(err){
      /* 失败同样要带 tried：否则失败一次就无限自动重发，失败遮罩永远刷不掉 */
      PREVIEW={sig:sig, byName:{}, inflight:false, tried:sig};
      window.__previewState='failed: '+(err&&err.message||err);   /* 诊断探针 */
      semNote('换画像预览失败（'+(err&&err.message||err)+'）：仍显示生效画像的结果。'
              +'薄页面打分走服务端，需要 fair_server 在线。');
    });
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

/* 场次选择器只在报告/匹配视图出现：采集对话中途切场会丢进度。
   未登录或只有一个场次时不渲染。 */
function isReportView(){
  return !!(DETAIL_NAME || window.__FORCE_REPORT===1
    || new URLSearchParams(location.search).get('report')==='1');
}
function eventPickerHtml(){
  const evs=window.__fairEvents||[];
  if(evs.length<2) return '';
  const cur=(typeof fairEventId==='function')?fairEventId():'';
  const head='<option value=""'+(cur?'':' selected')+'>默认场次</option>';
  const opts=evs.map(function(ev){
    const id=String(ev.event_id||'');
    const label=[ev.held_on,ev.name].filter(Boolean).join(' · ')||id;
    return '<option value="'+e(id)+'"'+(id===cur?' selected':'')+'>'+e(label)+'</option>';
  }).join('');
  return '<div class="btns" style="margin:0 0 12px;align-items:center;gap:8px">'
    +'<span style="font-size:12px;color:#8a94a6">场次</span>'
    +'<select id="event-pick" aria-label="选择双选会场次" '
    +'style="height:34px;border:1px solid #dfe3ea;border-radius:8px;padding:0 8px;'
    +'font-size:13px;background:#fff;color:#16181d;max-width:100%">'
    +head+opts+'</select></div>';
}
function bindEventPick(box){
  const sel=box.querySelector('#event-pick');
  if(!sel||sel.__bound) return;
  sel.__bound=1;
  sel.onchange=function(){
    const v=sel.value;
    try{ if(v) localStorage.setItem('fair_event_id',v);
         else localStorage.removeItem('fair_event_id'); }catch(err){}
    const q=new URLSearchParams(location.search);
    if(v) q.set('event_id',v); else q.delete('event_id');
    location.search=q.toString();
  };
}
function loadEvents(){
  if(!/^https?:$/.test(location.protocol)||!isReportView()) return;
  fetch('/api/auth/me',{cache:'no-store'}).then(function(r){
    if(!r.ok) throw new Error('HTTP '+r.status);
    return r.json();
  }).then(function(j){
    if(j&&j.ok&&Array.isArray(j.events)&&j.events.length){
      window.__fairEvents=j.events;
      window.__fairMyProfiles=j.profiles||[];
      render();
    }
  }).catch(function(){ /* 未登录 / 断网：不显示场次选择器 */ });
}

/* ---------- 用户级「已去 / 已投递」标记 ----------
   登录用户存服务端（跨设备、跨场次）；未登录退回本机 localStorage。
   标记只影响列表过滤与按钮状态，绝不进入 calcOne / recompute 打分。 */
function markLabel(mark){ return mark==='visited'?'已去':'已投递'; }
function markOn(name, mark){ return !!(userMarks[name]&&userMarks[name][mark]); }
function _localMarks(){
  try{
    const o=JSON.parse(localStorage.getItem(MARKS_LS_KEY)||'{}');
    return (o&&typeof o==='object'&&!Array.isArray(o))?o:{};
  }catch(err){ return {}; }
}
function _writeLocalMarks(all){
  try{ localStorage.setItem(MARKS_LS_KEY, JSON.stringify(all||{})); }catch(err){}
}
function _marksFromItems(items){
  const out={};
  (items||[]).forEach(function(it){
    const c=String((it&&it.company)||'').trim(), k=String((it&&it.mark)||'').trim();
    if(!c||(k!=='visited'&&k!=='applied')) return;
    (out[c]=out[c]||{})[k]={event_id:it.event_id||'', updated_at:it.updated_at||''};
  });
  return out;
}
function _setMarkState(name, mark, on, info){
  if(on){
    (userMarks[name]=userMarks[name]||{})[mark]=info||{event_id:'',updated_at:''};
  }else if(userMarks[name]){
    delete userMarks[name][mark];
    if(!Object.keys(userMarks[name]).length) delete userMarks[name];
  }
}
function saveHideMarks(){
  try{
    const a=[];
    if(hideMarks.applied) a.push('applied');
    if(hideMarks.visited) a.push('visited');
    localStorage.setItem(HIDE_MARKS_KEY, JSON.stringify(a));
  }catch(err){}
}
function loadMarks(){
  if(!/^https?:$/.test(location.protocol||'')){
    marksLogin=false; userMarks=_localMarks(); marksLoaded=true;
    return Promise.resolve();
  }
  if(marksPromise) return marksPromise;
  marksPromise=fetch('/api/fair/marks',{cache:'no-store'})
    .then(function(r){ return r.json(); })
    .then(function(j){
      if(!j||!j.ok) throw new Error('marks failed');
      marksLogin=!!j.login;
      userMarks=marksLogin?_marksFromItems(j.items):_localMarks();
      marksLoaded=true; marksPromise=null;
      if(injected) render();
    })
    .catch(function(){
      marksLogin=false; userMarks=_localMarks();
      marksLoaded=true; marksPromise=null;
      if(injected) render();
    });
  return marksPromise;
}
function markBtnHtml(name, mark){
  const on=markOn(name,mark), key=name+'|'+mark, label=markLabel(mark);
  return '<button type="button" class="mkbtn'+(on?' on':'')+'" data-mark="'+mark+'"'
    + ' data-company="'+e(name)+'" aria-pressed="'+(on?'true':'false')+'"'
    + (marksSaving[key]?' disabled':'')
    + ' title="'+(on?('取消「'+label+'」标记'):('标记为「'+label+'」，下一场可按需去掉'))+'">'
    + (on?'✓ ':'')+label+'</button>';
}
function hideMarkBtnHtml(mark){
  const on=!!hideMarks[mark], label=markLabel(mark);
  const text=mark==='applied'?'把已投递去掉':'把已去去掉';
  return '<button type="button" class="btn '+(on?'btn-p':'btn-g')+'" data-hide-mark="'+mark+'"'
    + ' aria-pressed="'+(on?'true':'false')+'"'
    + ' title="'+(on?'取消后恢复显示':('勾选后，排行表不显示你标记为「'+label+'」的企业'))+'">'
    + (on?'✓ ':'')+text+'</button>';
}
function toggleMark(company, mark){
  company=String(company||'').trim();
  if(!company||(mark!=='visited'&&mark!=='applied')) return;
  if(!marksLoaded){ loadMarks().then(function(){ toggleMark(company,mark); }); return; }
  const key=company+'|'+mark;
  if(marksSaving[key]) return;
  const cur=markOn(company,mark), next=!cur;
  const prev=cur?(userMarks[company]&&userMarks[company][mark]):null;
  const eid=(typeof fairEventId==='function'?fairEventId():'')
    || D.active_fair_id || (D.profile&&D.profile.fair_id) || '';
  if(marksLogin){
    _setMarkState(company,mark,next,{event_id:eid,updated_at:''});
    marksSaving[key]=1;
    if(injected) render();
    fetch('/api/fair/marks',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({company:company,mark:mark,on:next,event_id:eid})})
      .then(function(r){ return r.json().then(function(j){ return {ok:r.ok,j:j}; }); })
      .then(function(o){
        delete marksSaving[key];
        if(!o.ok||!o.j||!o.j.ok){
          _setMarkState(company,mark,cur,prev);
          siteMsg((o.j&&o.j.error)||'标记保存失败，请重试。');
        }else if(o.j.item){
          _setMarkState(company,mark,true,{event_id:o.j.item.event_id||'',
                                            updated_at:o.j.item.updated_at||''});
        }
        if(injected) render();
      })
      .catch(function(){
        delete marksSaving[key];
        _setMarkState(company,mark,cur,prev);
        siteMsg('网络不通，标记没有保存。');
        if(injected) render();
      });
    return;
  }
  const all=_localMarks();
  all[company]=all[company]||{};
  if(next) all[company][mark]={event_id:eid,updated_at:new Date().toISOString()};
  else{
    delete all[company][mark];
    if(!Object.keys(all[company]).length) delete all[company];
  }
  _writeLocalMarks(all);
  userMarks=all;
  if(injected) render();
}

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

/* 好评强调块（2026-12-11 用户口径）：51 家点评里 45 家综合评分 ≥4.0，
   好评是事实、可以肯定地说；负面转问句，不在这里定性。
   正面部分取结论句里第一个「；但 / ；少数 / ；不过」之前的片段，
   没有转折时退回括号标签里带「好评」的维度名。 */
function goodHTML(r){
  const cs=(r&&r.clues)||[];
  const v=cs.filter(function(c){return c&&c.field==='员工口碑好评差评';})[0];
  const s=cs.filter(function(c){return c&&c.field==='职Q综合评分';})[0];
  if(!v && !s) return '';
  let good='', score='';
  if(v){
    const txt=String(v.value||'');
    /* 结论句里的好评可能在转折前（「氛围好…；但…」），也可能在转折后
       （「加班重…；少数岗位环境好…」），不能固定取前半。按分句挑含正向词的。 */
    const lead=txt.split(/（[^）]*）/)[0];
    const POS=/好|佳|齐全|完善|准时|融洽|轻松|友好|年轻|规范|稳定|锻炼|成长|福利|补贴|包吃|包住|双休|调休|弹性|晋升机会|前景|平台大|待遇高|高于同行|中上|及时|透明|干净|凝聚力/;
    const NEG=/差|低|少|重|难|混乱|裙带|拖欠|压抑|无薪|无补偿|扣款|歧视|拉帮结派|排挤|偏远|流动|内耗|拖|强制|冷|灌水/;
    const parts=lead.split(/[；;]/).map(function(x){return x.trim();}).filter(Boolean);
    const goodParts=[];
    parts.forEach(function(p){
      /* 一个分句里可能好坏各半（「氛围活跃，人际关系好，制度不规范」），
         按顿号/逗号再切，逐词判定，只留正向短语。 */
      const words=p.split(/[、，,]/).map(function(x){return x.trim();}).filter(Boolean);
      words.forEach(function(w){
        /* 「少数岗位环境好」这类：数量词不是负面，剥掉再判；
           「福利少」「氛围差」这类才是真负面，保留剔除。 */
        const body=w.replace(/[。．.]$/,'').replace(/^(少数岗位|部分岗位|部分分院|个别|有些)/,'');
        if(POS.test(body)&&!NEG.test(body)&&goodParts.indexOf(body)<0) goodParts.push(body);
      });
    });
    good=goodParts.slice(0,8).join('、');
    if(!good){
      const tags=(txt.match(/（([^）]*)）/)||[])[1]||'';
      good=tags.split(' · ').filter(function(t){return /好评/.test(t);})
             .map(function(t){return t.replace(/好评/,'');}).join('、');
    }
  }
  if(s){
    const m=String(s.value||'').match(/([\d.]+)\/5[（(](\d+)\s*条点评/);
    if(m) score='职Q '+m[1]+'/5 · '+m[2]+' 条点评';
  }
  if(!good && !score) return '';
  const url=(v&&v.url)||(s&&s.url)||'';
  return '<div class="goodbox">'
    + (score?'<div class="gb-h">'+e(score)+'</div>':'')
    + (good?'<div class="gb-s">好评主要集中在：'+e(short(good,88))+'</div>':'')
    + (url?'<a class="gb-a" href="'+e(url)+'" target="_blank" rel="noopener">点评原文 ↗</a>':'')
    + '</div>';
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
  // 薪资是学生第一个找的东西：单独放大、加深。福利行删掉——它在「网上信息」里本来就有，
  // 首屏重复一遍只是把薪资挤小（2026-12-11 用户口径）。
  rows.push({label: '本岗薪资', text: salary.text, state: salary.state,
             tone: salary.tone, sub: salary.job && salary.state === '招聘来源' ? ('· ' + salary.job) : '',
             big: true});

  const grow = _clue(r, ['培养与晋升']);
  rows.push({label: '培养', text: grow ? short(grow.value, 58) : '没查到培养与晋升通道',
             state: grow ? '原文' : '待现场确认', tone: grow ? 'ok' : 'ask'});

  // 作息常显：双休/加班是学生第二关心的事。原来读「口碑·工作强度」的词频行
  // （"员工评价中提及次数：加班73/偶休12"），学生看不出好坏——改成读首屏那条
  // 好评差评结论里的「加班X评」，没有结论就留白让人现场问（2026-12-11 用户口径）。
  const _vrow=(r.clues||[]).filter(function(c){return c&&c.field==='员工口碑好评差评';})[0];
  const _intensity=_vrow ? (String(_vrow.value).match(/加班(好评|差评|中评)/)||[])[1] : null;
  rows.push({label: '作息',
             text: '加班与休息怎么安排',
             state: '现场问',
             tone: 'ask'});

  const rowHTMLs = rows.map(function(x){
    return '<div class="core-row' + (x.big ? ' money' : '') + '"><b>' + e(x.label) + '</b>'
      + '<span>' + e(x.text)
      + (x.sub ? ' <em>' + e(x.sub) + '</em>' : '') + '</span>'
      + '<i class="' + (x.tone || '') + '">' + e(x.state) + '</i></div>';
  }).join('');

  /* 口碑提问已并入 rowHTML 的「现场问这几句」（2026-12-11 用户口径），
     两处问句合并、按主题去重、不再在首屏重复一块。 */
  const recs = (publishedSalary[r.name] || []);
  const clueTotal = (r.clues || []).length;
  return goodHTML(r)
   + '<div class="core">'
   + '<div class="core-h"><b>这家给什么</b><span class="focus-chips">' + chips + '</span>'
   +   '<button type="button" class="fbtn" data-fb-open="' + e(r.name) + '">记录现场</button>'
   +   '<button type="button" class="fbtn" data-site-open="' + e(r.name) + '">拍照记录</button></div>'
   + rowHTMLs
   + (recs.length ? '<div class="focus-recs"><div class="focus-sub">已审核的现场薪酬 · '
       + recs.length + ' 条</div>' + recs.map(function(x){
         return '<div class="frec"><b>' + e(fbAmount(x)) + '</b><span>' + e(fbScope(x)) + '</span>'
           + '<i>' + e(x.event_date) + ' · 展位口述 · 学生转述</i></div>';
       }).join('') + '</div>' : '')
   + salaryFormHTML(r)
   + '<form class="fform" data-site-form hidden data-company="' + e(r.name) + '">'
   +   '<div class="frow"><label>现场原文<input name="raw_text" maxlength="200" '
   +     'placeholder="如：薪资 9000–11000、双休"></label>'
   +     '<label>照片<input name="photo" type="file" accept="image/*" capture="environment"></label></div>'
   +   '<div class="frow fsub"><button type="submit">保存</button>'
   +     '<button type="button" data-site-close>取消</button></div>'
   + '</form>'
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

function siteMsg(form,txt){
  /* 提示必须挂在 #mres 之外：写 #mres 会触发重绘观察器，提示一出现就被整块重建抹掉。 */
  let el=document.getElementById('site-toast');
  if(!el){
    el=document.createElement('div');
    el.id='site-toast';
    el.style.cssText='position:fixed;left:50%;bottom:28px;transform:translateX(-50%);'
      +'background:#111827;color:#fff;padding:8px 14px;border-radius:8px;'
      +'font-size:13px;z-index:9999;opacity:0;transition:opacity .2s;pointer-events:none';
    document.body.appendChild(el);
  }
  el.textContent=txt||'';
  if(!txt) return;
  el.style.opacity='1';
  clearTimeout(el._t);
  el._t=setTimeout(function(){ el.style.opacity='0'; },2200);
}

function siteSubmit(form){
  const fd=new FormData(form);
  const photo=fd.get('photo');
  const txt=String(fd.get('raw_text')||'').trim();
  if((!photo||!photo.size)&&!txt){
    siteMsg(form,'请拍一张照片或写一句原文。'); return;
  }
  fd.append('company',form.getAttribute('data-company')||'');
  fd.append('event_id',(typeof fairEventId==='function'?fairEventId():'')||'');
  const btn=form.querySelector('button[type=submit]');
  if(btn) btn.disabled=true;
  siteMsg(form,'保存中…');
  fetch('/api/fair/site-record',{method:'POST',body:fd})
   .then(function(res){ return res.json().then(function(j){ return {ok:res.ok,j:j}; }); })
   .then(function(r){
     if(btn) btn.disabled=false;
     if(!r.ok||!r.j||!r.j.ok){ siteMsg(form,(r.j&&r.j.error)||'保存失败，请重试。'); return; }
     form.reset(); form.hidden=true;
     siteMsg(form,'已记录，赛后审核。');
   })
   .catch(function(){ if(btn) btn.disabled=false; siteMsg(form,'网络不通，未保存。'); });
}

function bindFieldUI(){
  if(window.__fieldUI) return;
  window.__fieldUI=1;
  document.addEventListener('click',function(ev){
    const el=ev.target&&ev.target.closest?ev.target.closest('[data-focus-toggle],[data-fb-open],[data-fb-close],[data-site-open],[data-site-close]'):null;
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
      return;
    }
    if(el.hasAttribute('data-site-open')){
      const sec=el.closest('.core');
      const form=sec&&sec.querySelector('[data-site-form]');
      if(form){ form.hidden=!form.hidden; if(!form.hidden) form.scrollIntoView({block:'nearest'}); }
      return;
    }
    if(el.hasAttribute('data-site-close')){
      const form=el.closest('[data-site-form]');
      if(form) form.hidden=true;
    }
  });
  document.addEventListener('submit',function(ev){
    const t=ev.target&&ev.target.closest?ev.target:null;
    if(!t) return;
    const sf=t.closest('[data-site-form]');
    if(sf){ ev.preventDefault(); siteSubmit(sf); return; }
    const form=t.closest('[data-fb-form]');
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
/* 四档对口带（2026-12-12 用户定）：完全对口 0 / 有限对口 1 / 推断命中 2 / 其余 3。
   用户原话：「推断命中也是命中」——12-10 那条「未命中不占榜」指的是真未命中，
   推断有对的岗照样占名次，只是排在所有有限对口之后。
   **必须与后端 fair_bridge.fit_band() 逐条同规则**，否则页面重排后名次会对不上。 */
function fitBand(r){
  const st=String(r.state||'');
  const code=String((r.biz_recheck||{}).code||'');
  const inf=(r.infer_matches_backend||[]).length>0;
  if(st==='hit'){
    if(code==='code_edge'||(r.biz_recheck&&r.biz_recheck.weak)) return 1;
    return 0;
  }
  if(inf) return 2;
  return 3;
}
function fitBadgeHTML(r){
  const band=fitBand(r);
  const label=['明确对口','有限对口','推断命中','待核实'][band];
  return '<span class="rank-fit rank-fit-'+band+'">'+label+'</span>';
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
    return x;
  });
  rows.sort(function(a,b){
    // 名次规则（2026-11-18 改）：先看「对口有多少实据」，层内才比分数。
    // 旧口径「名次只由排序分决定」（2026-11-13）会让没有对口岗位的推断企业
    // 凭 85.2 分排到有实岗的企业前面——材料专业那家半导体公司就是这么来的。
    // 排序分只衡量城市/性质/行业地位，本来就不含岗位匹配度，不能跨层压人。
    // 与后端 fair_bridge.assemble() 的排序键逐条同规则。
    const fn=function(x){return x.fit==='no'&&x.biz_fit&&x.biz_fit.via==='llm'
        &&x.state==='inferred'&&!x.state_recalc?1:0;};
    const afn=fn(a), bfn=fn(b);
    const ao=onlyAsk(a)?1:0, bo=onlyAsk(b)?1:0;
    const at=fitTier(a), bt=fitTier(b);
    const ab=fitBand(a), bb=fitBand(b);
    /* 细分产业带（2026-11-18）：行业枚举里「医药」只有一格，但生物对的是生物药、
       化学对的是原料药与制剂。同层内先把同一条产业带聚在一起，再比分数。
       不分带的专业全是 0，等于规则不变。与后端 fair_bridge.sector_rank 同规则。 */
    const as=(a.sector&&a.sector.rank!=null)?a.sector.rank:0;
    const bs=(b.sector&&b.sector.rank!=null)?b.sector.rank:0;
    const ah=a.state==='hit'?0:1, bh=b.state==='hit'?0:1;
    return (afn-bfn) || (ab-bb) || (at-bt) || (ao-bo) || (as-bs) || (b.score-a.score) || (ah-bh)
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
    if(r.fit==='no'&&r.biz_fit&&r.biz_fit.via==='llm'&&r.state==='inferred'&&!r.state_recalc)
      r.rank_reason+='；主营方向与你的意向不交叉，已顺延到队尾';
    if(onlyAsk(r)) r.rank_reason+='；仅「管培生/储备干部」大类岗待问方向，已后置';
    /* 细分产业带：同一条带上先排，理由要能念出来（「这家是化学药，隔一层」），
       否则学生看不出为什么同分的两家一前一后。与后端 assemble 同口径。 */
    if(r.sector&&r.sector.band&&r.sector.rank!=null)
      r.rank_reason+='；细分 '+(r.sector.why||r.sector.band);
  });
  /* 薄变体：有行等待换画像预览，且这个画像还没问过 → 触发一次。
     三种情况要发：① PREVIEW 为 null（新开页面第一次换画像——上午的守卫
     把 null 也拦了，预览永远没人发，遮罩干转，2026-12-12 用户实测）；
     ② 上一次预览是别的画像（tried!==sig）；③ 没在算（inflight 才拦）。
     tried 由 previewFromServer 的成功/失败分支带回，失败不再自动重发，
     遮罩上有「重新算一次」按钮。preview 只覆盖部分企业，pending 行恒存在，
     所以绝不能只看 pending 来判断要不要发。 */
  if(P && (!PREVIEW
           || (!PREVIEW.inflight && PREVIEW.tried!==_psig(P)))
     && rows.some(function(r){return r.preview_pending;})) previewFromServer(P);
  return rows;
}

/* ---------- 报告内容（复用原 CSS 类） ---------- */
/* 2026-11-29：trustBadge（高/中/低三档）已删。
   理由：三档既不影响排名，又与岗位来源权威度无关（校招公告能是 medium、
   websearch 能是 high），low 的串用判定多由系统自补推断岗通用名撞车造成。
   改为「现场要确认的」区块里按类型（缺口/推断/核实/追问/大类）显著标出，
   具体 note 仍留在事实校验块，用户自己判断。 */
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
  /* 同一字段同一取值只留一条（2026-12-11）：平台多岗位抓回来的薪资常常一模一样，
     原来会连排三行「分析研究员 | 6000-9000元」，看着像重复 bug。 */
  const _seen={};
  const all=((r&&r.clues)||[]).filter(function(c){
    if(!(c && c.field && c.value && String(c.value).trim())) return false;
    // 福利标签（13薪/995/带教…）与薪资行、培养行重复，用户口径是「完整报告不放福利」，
    // 一并挡在渲染层（2026-12-11）。
    if(/^福利标签/.test(String(c.field))) return false;
    // 口碑词频行（"工资53/加班85"）看不出好坏，已被首屏的「员工怎么说」取代；
    // 新结论行也在首屏显示，这里挡掉避免重复。后端两条都留着（用户口径：后端该有还是要有）。
    if(/^口碑·/.test(String(c.field)) || c.field==='员工口碑好评差评') return false;
    const k=String(c.field)+'|'+String(c.value).replace(/\s+/g,'').slice(0,80);
    if(_seen[k]) return false;
    _seen[k]=1;
    return true;
  });
  if(!all.length) return '';
  const line=function(c){
    /* 薪资类且来源是平台在招岗：明说口径，不让社招行情冒充校招薪资 */
    const plat=/薪|薪酬|收入|定薪/.test(String(c.field||''))
      && (/智联|前程|猎聘|BOSS|boss|58同城/.test(String(c.field||'')) || _isPlatUrl(c.url));
    return '<div class="job-req" style="margin:3px 0">· <b>'+e(c.field)+'</b>：'
      +e(short(String(c.value).replace(/（非好评\/差评判断）/g,''),110))
      +(c.url?'　<a href="'+e(c.url)+'" target="_blank" rel="noopener">出处 ↗</a>'
            :'　<span style="color:#98a2b3;font-size:11.5px">无出处</span>')
      +(plat?'　<span style="color:#8b6d1f;font-size:11.5px">平台价</span>':'')+'</div>';
  };
  const _isTop=function(c){return _CLUE_TOP.indexOf(c.field)>=0;};
  const _isKey=function(c){return _CLUE_KEY.indexOf(c.field)>=0 || _isRiskField(c.field);};
  const top=all.filter(_isTop);
  const key=all.filter(function(c){return _isKey(c)&&!_isTop(c);});
  const rest=all.filter(function(c){
    return !_isTop(c) && !_isKey(c) && _CLUE_SKIP.indexOf(c.field)<0;
  });
  if(!top.length && !key.length && !rest.length) return '';
  /* 原来还有一层「其它线索（其余福利/背景/薪资口径）」折叠，学生根本不会点，
     点开又是一片杂项。这里只留逐岗薪资——那是「9000 哪来的」的答案；
     其余杂项（福利标签、企业背景、口径说明）不再进完整报告（2026-12-11 用户口径）。
     名称也从「补充信息」改成「网上信息」：这是我们网上查的，HR 不懂这个说法。 */
  /* 逐岗薪资只留「我们自己命中的岗」（2026-12-11 用户口径）：池子里那些
     机修工、行政专员、中控操作员的工资跟我们推的岗无关，摆在页面上只会误导。
     纯前端过滤——payload 一条不动，后端该有什么还有什么。
     多岗挤在一行的（"设备工程师7万/年；分析研究员6万/年"）按分号拆开逐段判。 */
  const _hitNames=(r.hits||[]).map(function(h){return String(h).trim();}).filter(Boolean);
  const _isOurJob=function(txt){
    var t=String(txt||'');
    return _hitNames.some(function(h){ return t.indexOf(h)>=0; });
  };
  const _salOnly=rest.filter(function(c){ return /薪|工资/.test(String(c.field)); })
    .map(function(c){
      if(!_hitNames.length) return null;
      var parts=String(c.value).split(/[；;]/).filter(function(x){ return x.trim(); });
      var keep=parts.filter(_isOurJob);
      if(!keep.length) return null;
      return {field:c.field, value:keep.join('；'), url:c.url};
    })
    .filter(Boolean).slice(0,6);
  return '<div class="job-req" style="font-weight:700;margin-top:8px">网上信息'
    +'<span style="font-weight:400;color:#7b8492;font-size:11.5px">'
    +'（网上查到的原文，每条可点出处核对）</span></div>'
    +(top.length?top.map(line).join('')
      :'<div class="job-req" style="color:#98a2b3">这家暂时没有查到分类信息</div>')
    +key.map(line).join('')
    +_salOnly.map(line).join('');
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
   q:'这个岗的薪资是税前还是税后？含不含绩效和年终？'},
  {re:/工作强度|加班|双休作息/,rank:2,topic:'作息与加班',
   q:'这个岗实际是双休还是大小周？加班有没有加班费？'},
  {re:/培养与晋升|带教培训|晋升调薪/,rank:3,topic:'培养与晋升',
   q:'应届生是一对一导师带吗？多久调薪一次？'},
  {re:/落户与补贴|餐补房补交通|宿舍班车|五险一金|节日福利|体检/,rank:4,topic:'福利与补贴',
   q:'应届生具体能享受哪些补贴福利？申请条件是什么？'},
  {re:/招聘流程线索|面试体验/,rank:5,topic:'招聘流程',
   q:'今年这个岗几轮面试？大概多久出结果？'},
  {re:/经营效益|增长|经营健康度\(风险提示/,rank:6,topic:'经营与 HC',
   q:'这个岗今年招多少人？团队是在扩还是在缩？'},
  {re:/稳定与试用/,rank:7,topic:'稳定与试用',
   q:'试用期多久？转正标准是什么？'},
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
/* 上一场已审核的「工作地」→ 这次的具体问句。历史只作展示证据，不进打分；
   带来源日期，且不经过缺口覆盖（_gapCovered）逻辑，避免被当成“已知”而删掉。 */
function historyQuestion(r,P){
  const hv=(r&&Array.isArray(r.history)?r.history:[]).filter(function(h){
    return h && h.field==='工作地' && String(h.value||'').trim();
  });
  if(!hv.length) return null;
  const h=hv[0];
  const cities=String(h.value).split(/[、,，\/;；\s]+/).filter(Boolean).slice(0,3);
  if(!cities.length) return null;
  const when=h.event_date||'上一场';
  const home=(P&&P.home_city)||'';
  const q=(home && cities.indexOf(home)>=0)
    ? ('上次（'+when+'）记录的工作地是 '+cities.join('、')+'，这次能直接定 '+home+' 吗？')
    : ('上次（'+when+'）记录的工作地是 '+cities.join('、')+'，这次还一样吗？');
  return {q:q, src:'来源：'+when+(h.event_name?(' '+h.event_name):'')};
}
/* 负面 → 现场问句（2026-12-11 用户口径，按「掩耳盗铃」四条门槛写）：
   只问事实、有明确维度（班制/差别/年限/次数/比例）、HR 无法用「看情况」打发、
   不引用第三方、不预设结论。问句前不加任何来源前缀。
   带 topic，方便和 followUps 按主题去重，避免同一件事问两遍。 */
const _ZQ_Q=[
  {topic:'加班',re:/倒班|加班差评|加班中评|无加班费|加班无薪|无补偿|几乎无休|加班多/,
   q:'生产岗现在是几班几倒？倒班周期多久轮一次？'},
  {topic:'薪资',re:/同工不同酬|薪资差评|薪资偏低|工资偏低|拖欠|薪资中下|薪资低/,
   q:'同岗位正式员工和劳务派遣，在薪资、社保、晋升上有什么区别？'},
  {topic:'晋升',re:/晋升难|靠关系|裙带|排挤|发展差评|涨薪少|薪资停滞|晋升空间/,
   q:'应届生从入职到独立带项目通常几年？晋升评审一年几次？'},
  {topic:'作息',re:/氛围差评|氛围压抑|管理混乱|管理僵化|军事化|歧视|拉帮结派/,
   q:'这个岗的直属上级带几个人？新人入职有没有固定带教人、带多久？'}
];
function zqQuestions(r){
  const v=((r&&r.clues)||[]).filter(function(c){return c&&c.field==='员工口碑好评差评';})[0];
  if(!v) return [];
  const txt=String(v.value||'');
  const out=_ZQ_Q.filter(function(x){return x.re.test(txt);})
    .map(function(x){return {topic:x.topic,q:x.q,url:v.url||''};});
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
        ?'<div class="job-req" style="color:#98a2b3">这家公司另有 '+_salClues(co)+' 条薪资参考（见下方「网上信息」）</div>':'')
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

/* ---------- 算分依据的可视化（2026-12-11）----------
   七行数字学生扫不动，也没必要扫。雷达图把「你给的权重」和「这家给的档位」
   放在同一组轴上：你重视的那几项，这家给到几档，一眼看得出来。
   数值一律取服务端 parts（value 0–1 → 0–100），前端不做任何加减，
   图只负责表达，不参与排序。 */
function _pct(p){ return Math.max(0, Math.min(100, Math.round(Number(p.value || 0) * 100))); }
function _dimName(s){ return String(s || '').replace(/（.*?）/g, ''); }
/* 服务端的结论句里偶尔套着两层括号（「对口（明确命中（有真实 JD））」），
   念出来别扭。只做显示层的括号降级：内层改成 · 连接，语义不动。 */
function _flatParen(s){
  return String(s || '').replace(/（([^（）]*?)（([^（）]*?)）([^（）]*?)）/g, '（$1·$2$3）');
}
function _topDims(parts, k){
  return (parts || []).filter(function(p){ return p && p.name; })
    .slice().sort(function(a, b){ return Number(b.weight || 0) - Number(a.weight || 0); })
    .slice(0, k || 3)
    .map(function(p){ return { name: _dimName(p.name), w: Number(p.weight || 0), v: _pct(p) }; });
}
function radarSVG(parts){
  var items = (parts || []).filter(function(p){ return p && p.name; });
  if (items.length < 3) return '';
  var W = 360, H = 252, cx = 180, cy = 124, R = 84, n = items.length;
  var pt = function(i, r){
    var a = -Math.PI / 2 + i * 2 * Math.PI / n;
    return [cx + Math.cos(a) * r, cy + Math.sin(a) * r];
  };
  var poly = function(vals){
    return vals.map(function(v, i){
      var q = pt(i, R * Math.max(0, Math.min(100, v)) / 100);
      return q[0].toFixed(1) + ',' + q[1].toFixed(1);
    }).join(' ');
  };
  var rings = [25, 50, 75, 100].map(function(r){
    return '<polygon points="' + poly(items.map(function(){ return r; }))
      + '" fill="none" stroke="#e9ecf1" stroke-width="1"/>';
  }).join('');
  var spokes = items.map(function(p, i){
    var q = pt(i, R);
    return '<line x1="' + cx + '" y1="' + cy + '" x2="' + q[0].toFixed(1)
      + '" y2="' + q[1].toFixed(1) + '" stroke="#f1f3f7" stroke-width="1"/>';
  }).join('');
  var vals = items.map(_pct);
  var wts = items.map(function(p){ return Number(p.weight || 0); });
  var dots = items.map(function(p, i){
    var q = pt(i, R * vals[i] / 100);
    return '<circle cx="' + q[0].toFixed(1) + '" cy="' + q[1].toFixed(1) + '" r="2.3" fill="#1f7a4d"/>';
  }).join('');
  var labels = items.map(function(p, i){
    var q = pt(i, R + 15);
    var anchor = q[0] > cx + 6 ? 'start' : (q[0] < cx - 6 ? 'end' : 'middle');
    return '<text x="' + q[0].toFixed(1) + '" y="' + (q[1] + 3).toFixed(1) + '" text-anchor="'
      + anchor + '" font-size="10.5" fill="#6b7280">' + e(_dimName(p.name)) + '</text>';
  }).join('');
  return '<svg width="' + W + '" height="' + H + '" viewBox="0 0 ' + W + ' ' + H
    + '" role="img" aria-label="七维档位雷达图">'
    + rings + spokes
    + '<polygon points="' + poly(wts) + '" fill="none" stroke="#9aa1ad" stroke-width="1.2" stroke-dasharray="4 3"/>'
    + '<polygon points="' + poly(vals) + '" fill="rgba(31,122,77,.14)" stroke="#1f7a4d" stroke-width="1.6"/>'
    + dots + labels + '</svg>';
}

/* 头部评分维度强调（2026-12-11 用户口径）：不另起黄色偏好框，直接在公司名下方的信息行里分两级。
   参与打分的维度（行业/城市/企业性质/规模）一律加重；学生勾选过的维度再标红放大。
   取当前画像 P + 当前权重 W0，换学生跟着变，不用 payload 快照。 */
function scoreDimHTML(r,P){
  const pf=(P&&P.profile)||{}, v=(P&&P.values)||{}, hf=(D.hard_filter&&D.hard_filter.parsed)||{}, w=W0||{};
  const picked={
    industry: ((w.industry||0)>0)||((w.industry_status||0)>0)||((v.industry_status||0)>0)||((hf.industries||[]).length>0),
    city:     ((w.city||0)>0)||!!(pf.region||P.region||pf.home_city||P.home_city),
    nature:   (w.company_type||0)>0,
    scale:    (w.scale||0)>0
  };
  const dim=function(label,val,on){
    return val?('<span class="dim'+(on?' on':'')+'">'+label+' <b>'+e(val)+'</b></span>'):'';
  };
  return '<b class="booth">展位 '+e(r.booth||'—')+'</b>'
    + dim('行业',r.industry,picked.industry)
    + dim('城市',short(r.city,12),picked.city)
    + dim('性质',r.nature,picked.nature)
    + dim('规模',r.scale_tier,picked.scale)
    + '<span>'+r.job_count+' 岗</span>';
}
function rowHTML(r,idx,P){
  const ev=r.evidence, parts=r.parts||[];
  /* 减法（2026-11-28）：线索层已给出答案的维度，不再列入现场提问。
     coveredGaps 收集被覆盖的缺口，下面单独留痕，避免"凭空少了一条"的错觉。 */
  const coveredGaps=(r.gaps||[]).filter(function(g){ return _gapCovered(r,g.kind); });
  const _coveredWhy=coveredGaps.map(function(g){ return g.why; });
  const partRows=parts.map(function(p){
    // 档位值原来是 0.7 这种小数，表格里读不出量级；统一成 0–100 与雷达图同刻度。
    return '<tr><td>'+e(_dimName(p.name))+'</td><td>'+p.weight+'</td><td>'+_pct(p)+'</td>'
      +'<td>+'+f1(p.contribution)+'</td><td>'+e(short(p.basis,34))+'</td></tr>';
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
  /* ④ 现场问句合并（2026-12-11 用户口径）：职Q口碑问句 + 线索追问，
     按主题去重——同一件事（薪资/加班/晋升/氛围）只问一遍。负面转成的
     事实型问句排在前面，不带来源前缀，学生照着问就行。 */
  const _zq=zqQuestions(r);
  const _usedTopic={};
  _zq.forEach(function(z){
    /* 不加来源前缀（2026-12-11 用户口径）：问句就是问句，不引用第三方、不替差评背书。 */
    _push('可问','现场可问','#0F6E56',z.q,'',z.url||'');
    _usedTopic[z.topic]=1;
  });
  followUps(r).forEach(function(f){
    if(/薪资/.test(f.topic)&&_usedTopic['薪资']) return;
    if(/作息|加班/.test(f.topic)&&(_usedTopic['加班']||_usedTopic['作息'])) return;
    if(/培养|晋升/.test(f.topic)&&_usedTopic['晋升']) return;
    _push('追问','追问·'+f.topic,'#0F6E56',f.q,'已查到线索',f.field);
  });
  /* 跨场历史：上一场审核过的字段 → 这次带着日期问一遍，不参与缺口覆盖过滤。 */
  const _hq=historyQuestion(r,P);
  if(_hq) _push('历史','上场面谈','#0F6E56',_hq.q,_hq.src,'');
  /* ⑤ 大类岗位名：名字不带方向，不能当对口证据 */
  (r.ask_jobs||[]).forEach(function(a){
    _push('大类','大类岗','#6b5b95','问一句：「'+a.job+'」是这个方向吗',
          '名字不带方向',a.why||'');
  });
  /* 2026-12-11：sub（非招聘公告/证据不足/模型给出/名字不带方向）是系统自证，
     学生看的是问句本身，标签与出处一并下沉，不在问句行里摆。 */
  const confirmRows=confirm.slice(3).map(function(x,i){
    return '<div class="job"><div class="job-h"><b>'
      +'<span style="color:'+x.color+'">['+e(x.label)+']</span> '
      +(x.sub&&/^根据职Q口碑/.test(x.sub)?'<em class="ask-src">'+e(x.sub)+'</em>':'')
      +e(x.text)+'</b></div></div>';
  }).join('');
  /* 缺口覆盖说明整句去掉（2026-12-11）：那是替系统解释「为什么少了一条」，
     学生看不到缺口清单，也就不需要这层交代。 */
  const coveredNote='';
  /* 事实校验说明（check_notes）不是"要问的话"，是决策依据，原样留在事实校验块 */
  const notes=(r.check_notes||[]).map(function(n){return '<div class="job-req">· '+e(n)+'</div>';}).join('');
  const notice=r.infer_notice
    ? '<div style="margin:8px 0;padding:8px 10px;background:#fdecea;border-left:3px solid #c0392b;'
      +'color:#c0392b;font-size:13px;font-weight:650;border-radius:0 5px 5px 0">⚠ '
      +e(r.infer_notice)+'</div>' : '';
  /* 语义命中的判定理由原来是整句塞进括号（「（大模型判定：后端语义对齐：与「X」同类
     （真实岗位名证据））」），一对就占两行。现在只留一个短标签，完整理由进 title，
     鼠标停上去能看全，扫的时候不挡路（2026-12-11）。 */
  const _tagOf=function(m){
    if(m.via==='literal') return '字面近似';
    if(m.via==='llm-verify') return '同类可投';
    if(m.via==='rule') return '规则';
    return '同类';
  };
  const intentLine=(r.intent_matches&&r.intent_matches.length)
    ? '<span class="hits">岗位语义命中 '+r.intent_matches.length+' 对：'
      + r.intent_matches.slice(0,3).map(function(m){
          return '<span title="'+e(m.reason||'')+'">'+e(m.job+' ↔ 你选的「'+m.intent+'」')
            +'</span><i style="font-style:normal;color:#8b94a3">（'+_tagOf(m)+'）</i>';
        }).join('；')
      + (r.intent_matches.length>3?' 等 '+r.intent_matches.length+' 对':'')+'</span>'
    : ((r.intent_hit&&r.intent_hit.length)
        ? '<span class="hits">你勾选的岗位命中：'+e(r.intent_hit.join('、'))+'</span>' : '');
  /* 推断命中：与真实命中同一箭头格式，但显式标「推断」、用橙色调区分——
     这些岗位名来自大模型按主营业务的推断（业务链 / 画像补全），不是招聘
     公告原文。学生拿着这对去现场核实；本场核实结果不改排名。 */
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
      +'<span class="hits" style="color:#c0392b">'+e(title)+(cnt||'')+'</span></summary>'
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
    return '<div class="line" style="color:#7b8492;font-size:12.5px">撤下原因：'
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
      +' · 企业照常留榜，可现场问是否按应届招</span>'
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
  /* 企业画像改成两列键值网格（2026-12-11）：原来是六行「标签：值」，
     占地方且每行都要从头读到尾；网格让四类事实一眼扫完，榜单条目照旧列在下。 */
  const v42Block=Object.keys(v).length
    ? '<div class="job-req"><b>企业画像</b>'
      +'<span style="color:#8a6d3b">行业地位、成长性参与打分；其余只作参考</span></div>'
      +'<div class="d-kv">'
      +  '<div><b>行业地位</b><span>'+e(v.industry_rank_label||'未查')
           +(v.rank_tier?' / '+e(v.rank_tier)+'（'
             +((RULES.industry_status_tiers||{})[v.rank_tier]!=null
               ? '本项得 '+RULES.industry_status_tiers[v.rank_tier] : '—')+'）':'')
           +(v.industry_rank_label==='不适用（非企业主体）'?' · 不参与打分':'')+'</span></div>'
      +  '<div><b>成长性</b><span>'+e(v.growth_tier||'—')
           +(v.growth_tier==='unknown'?'（未查到，记 0）':'')+'</span></div>'
      +  '<div><b>细分领域</b><span>'+e(short(v.segment||'—',38))
           +(v.segment_leader?' · 领先'+((v.segment_leader==='self_claim')?'（自述）':''):'')+'</span></div>'
      +  (srcLine.indexOf('并集 0')>=0?'':'<div><b>岗位来源</b><span>'+e(srcLine)+'</span></div>')
      +'</div>'
      +((v.growth_note||r.growth_flag)
        ? '<div class="job-req">'+e(short(v.growth_note||'',70))
          +(r.growth_flag?'<span style="color:#b3261e"> ⚠ '+e(r.growth_flag)+'</span>':'')+'</div>' : '')
      + (vhits||'<div class="job-req">· 无榜单条目</div>')
    : '';

  /* 补充信息 · 原文与出处：公共函数 cluesHTML() 见 rowHTML 上方，
     完整报告与「榜外企业档案页」共用同一套渲染。 */
  const clueBlock=cluesHTML(r);

  /* 2026-12-04：来源、推断说明、岗位情况、学历概览、大模型判断依据统一收进折叠区。
     卡片第一屏只留「这家给什么」和「为什么排在这」，这些是核对用的，不是决策用的。 */
  /* 2026-12-05：判定过程（语义命中、行业码复核、对口理由、未对口示例）原文收进折叠。
     卡片顶部只留一句人话结论——学生要的是「这家对不对口、为什么」，不是判定日志。 */
  const judgeLines=
      '<span class="line">'+e(_flatParen(r.rank_reason))+'</span>'
   +  (r.hits.length?'<span class="hits">命中岗位：'+e(r.hits.join('、'))
        +((r.hit_total||r.hits.length)>r.hits.length?' 等 '+r.hit_total+' 个（仅列前 '+r.hits.length+' 个）':'')
        +'</span>':'')
   +  intentLine
   +  inferLine
   +  _rotLine
   +  _rk
   +  (r.misses.length?'<span class="misses">未对口'
        +((r.miss_total||r.misses.length)>r.misses.length?'（示例 '+r.misses.length+'/'+r.miss_total+' 个）':'')
        +'：'+e(short(r.misses.join('、'),70))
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

  /* ---------- 完整报告（2026-12-11 用户定稿口径）----------
     学生站在这家展位前只想解决三件事：这家对不对口、现场问什么、差在哪一项。
     「为什么这个岗对上那个岗」「行业码复核」「证据溯源」这类判定过程是系统常识，
     学生不需要看——后端照算、照写 payload，前端不再展示（不矛盾，是分工）。
     依据层只保留学生真会追问的一种：薪资/福利这些数字从哪来（每条带出处链接）。 */
  const _td=_topDims(parts,3);
  const _radar=(parts.length>=3)
    ? '<div class="d-sec"><div class="d-sec-h">差在哪一项 <em>你的权重 vs 这家给的档位</em></div>'
      + '<div class="rd">'+radarSVG(parts)
      +   '<div class="lg">'
      +     '<div><i style="background:#1f7a4d"></i>实线 档位 0–100　'
      +       '<i style="background:#9aa1ad;margin-left:8px"></i>虚线 你的权重（合计 100）</div>'
      +     (_td.length?'<div style="color:#1f2a3d">你最看重 '+_td.map(function(x){return x.name+' '+x.w;}).join(' / ')
             +'，这家给到 '+_td.map(function(x){return x.v;}).join(' / ')+'</div>':'')
      +   '</div></div></div>'
    : '';
  const _askTop=confirm.slice(0,3).map(function(x){
    return '<div class="ask"><span class="tag" style="color:'+x.color+'">['+e(x.label)+']</span>'
      +'<span>'+(x.sub&&/^根据职Q口碑/.test(x.sub)?'<em class="ask-src">'+e(x.sub)+'</em>':'')+e(x.text)+'</span></div>';
  }).join('')||'<div class="ask-empty">没有要提前准备的问句，见面报专业就行。</div>';
  const _nearby=(r.nearby&&r.nearby.length)
    ? '<div class="job-req"><b>顺路</b>：展位相邻 '+e(r.nearby.join('、'))+'，路过可一起问</div>' : '';
  /* 企业底子：只留学生认得的三个事实（规模 / 细分 / 榜单名次），
     不再写「档位值」「行业地位 niche」这类内部枚举。 */
  const _sizeOf=function(){
    const p=(parts||[]).filter(function(x){return x.id==='scale';})[0];
    return p?String(p.basis||'').replace(/^规模档\s*/,'').split('（')[0]:'';
  };
  const _rankOf=function(){
    const h=(((r.v42||{}).rank_hits)||[])[0];
    if(!h) return '';
    return (h.list||'')+(h.year?' '+h.year:'')+(h.rank!=null?' 第 '+h.rank+' 名':'');
  };
  const _segOf=short(((r.v42||{}).segment)||'',30);
  const _kv=[[_sizeOf()?'规模':'' ,_sizeOf()],
             [_segOf?'细分':'', _segOf],
             [_rankOf()?'榜单':'', _rankOf()]]
            .filter(function(x){return x[0];});
  const _moreFold='<details class="d-fold"><summary>企业底子与网上信息<em>规模 · 榜单 · 薪资福利原文</em></summary>'
    + (_kv.length?'<div class="d-kv">'+_kv.map(function(x){
        return '<div><b>'+x[0]+'</b><span>'+e(x[1])+'</span></div>';
      }).join('')+'</div>':'')
    + (clueBlock||'<div class="job-req">这家没有可引用的原文线索</div>')
    + _nearby
    + '</details>';
  /* 分数怎么来的：只给四列（维度/权重/档位/贡献），依据列删掉——
     「城市 上海 命中一线」对当事人是废话，真正会问的只有「为什么某项是 0」。 */
  const _zeroDims=(parts||[]).filter(function(p){return !Number(p.value||0);})
    .map(function(p){return _dimName(p.name);});
  const _calcFold='<details class="d-fold"><summary>分数怎么来的<em>权重 × 档位 = 贡献</em></summary>'
    + '<table style="width:100%;border-collapse:collapse;font-size:11.5px;margin-top:2px">'
    + '<tr style="color:#7b8492"><td>维度</td><td>权重</td><td>档位</td><td>贡献</td></tr>'
    + parts.map(function(p){
        return '<tr><td>'+e(_dimName(p.name))+'</td><td>'+p.weight+'</td><td>'+_pct(p)+'</td>'
          +'<td>+'+f1(p.contribution)+'</td></tr>';
      }).join('')
    + '</table>'
    + (_zeroDims.length
        ? '<div class="job-req">'+e(_zeroDims.join('、'))+' 这 ' + _zeroDims.length
          + ' 项没有可用数据，按 0 计。</div>'
        : '')
    + '<div class="job-req" style="color:#9aa1ad;font-size:11px">权重合计 100。</div>'
    + '</details>';

  /* 上一场现场记录：只展示赛后审核过的字段，不参与本次打分与排名。
     本场记录不算「上一场」——匿名演示 payload 是全局面板，这里按当前场次再挡一次。 */
  const _curFair=(typeof fairEventId==='function'?fairEventId():'')||'';
  const _hv=(Array.isArray(r.history)?r.history:[]).filter(function(h){
    return !_curFair||!h.event_id||h.event_id!==_curFair;
  });
  const _hist=_hv.length
    ? '<div class="d-sec"><div class="d-sec-h">上一场现场记录 <em>'
      +e(_hv[0].event_date||'')+'</em></div>'
      + _hv.slice(0,4).map(function(h){
          return '<div class="job-req">· <b>'+e(h.field)+'</b>：'+e(h.value)
            +' <span style="color:#8b94a3">'+e(h.event_name||h.event_id||'')+'</span></div>';
        }).join('')
      + '</div>'
    : '';

  return '<div class="row" id="tri-'+idx+'"'+(visitedSet[r.name]?' style="opacity:.45"':'')+'>'
   + '<div class="rowhead"><div class="nm"><b>'+e(r.name)+'</b> '
   +   '<span class="meta">'+scoreDimHTML(r,P)+'</span>'
   +   '<span class="hits">'+e(_verdictLine(r))+'</span>'
   + '</div><div class="sc">'+r.score+'<em>排序分</em></div></div>'
   + notice
   + coreBlockHTML(r,P)
   + _radar
   + '<div class="d-sec"><div class="d-sec-h">现场问这几句 <em>共 '+confirm.length+' 项</em></div>'
   +   _askTop
   +   (confirm.length>3
        ? '<details class="d-more"><summary>另外 '+(confirm.length-3)+' 项</summary>'+confirmRows+'</details>'
        : '')
   +   coveredNote
   + '</div>'
   + '<div class="btns" style="margin-top:10px">'
   +   markBtnHtml(r.name,'visited')
   +   markBtnHtml(r.name,'applied')
   +   (r.next?'<button type="button" class="btn btn-g" data-name="'+e(r.name)+'" data-next="'+e(r.next)+'">下一家：'+e(short(r.next,14))+'</button>':'')
   +   '<button type="button" class="btn btn-p" data-name="'+e(r.name)+'" data-done="'+idx+'">聊完了</button>'
   + '</div>'
   + _hist
   + _moreFold
   + _calcFold
   + '</div>';
}

/* 榜单行卡：名次 + 企业名 + 对口标签（服务端口径）+ 展位/一个岗位 + 标记按钮 + 分数。
   完整细节仍走详情页，不在这里堆解释。 */
function reportHref(detail){
  const q=new URLSearchParams(location.search);
  if(detail){
    q.set('detail',detail);
  }else{
    q.delete('detail'); q.delete('name'); q.delete('from');
  }
  q.delete('report');
  if(sortMode!=='hit') q.set('sort',sortMode); else q.delete('sort');
  return location.pathname+(q.toString()?'?'+q.toString():'')+location.hash;
}
function rowBrief(r, idx, byBooth){
  const rank=idx+1;
  const rankClass=rank<=3?' rank-top rank-'+rank:' rank-standard';
  const _jobs=[];
  ((r.hits&&r.hits.length)?r.hits:(r.intent_matches||[]).map(function(m){return m.job;}))
    .forEach(function(j){ if(j&&_jobs.indexOf(j)<0) _jobs.push(j); });
  const jobLine=_jobs.length?(_jobs[0]+(_jobs.length>1?' 等 '+_jobs.length+' 个岗位':'')):'';
  const meta=[r.booth?'展位 '+r.booth:'展位待定',jobLine].filter(Boolean).join(' · ');
  return '<a class="row'+rankClass+'" id="tri-'+idx+'" data-detail="'+e(r.name)+'"'
    + ' href="'+e(reportHref(r.name))+'">'
    + '<div class="rowhead">'
    + '<span class="rank-label" aria-label="序号 '+rank+'">'+rank+'</span>'
    + '<div class="nm">'
    + '<b>'+e(r.name)+'</b>'
    + '<span class="rank-meta">'+fitBadgeHTML(r)+'<span class="rank-meta-text">'+e(meta)+'</span></span>'
    + '<div class="mkbtns">'+markBtnHtml(r.name,'visited')+markBtnHtml(r.name,'applied')+'</div>'
    + '</div>'
    + '<div class="sc">'+r.score+'</div>'
    + '<span class="rank-chevron" aria-hidden="true"></span>'
    + '</div></a>';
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
    ? '<br><b>已排除 '+em.count+' 家岗位不对口的企业</b>'
    : '';
  var campusLine=ec.count
    ? '<br><b>已排除 '+ec.count+' 家校招公告里没有对口岗位的企业</b>'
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
  if(kind==='profile-missing'){
    const eid=(typeof fairEventId==='function')?fairEventId():'';
    const href='/fair.html'+(eid?'?event_id='+encodeURIComponent(eid):'');
    return '<div style="max-width:560px;margin:56px auto;padding:30px 26px;border:1px solid #cfe3ff;'
      +'border-radius:14px;background:#f5f9ff;text-align:center;font-size:14px;color:#33404f;line-height:1.8">'
      +'<div style="font-size:17px;font-weight:700;margin-bottom:10px;color:#1f6feb">这个场次还没有你的画像</div>'
      +'<div>先花一分钟填一份，回来就能看到这场的企业排行；上一场的画像不会拿来冒充这一场。</div>'
      +'<a href="'+e(href)+'" style="display:inline-block;margin-top:16px;padding:8px 20px;border-radius:8px;'
      +'background:#1f6feb;color:#fff;font-size:14px;text-decoration:none">去采集端填这份画像 →</a></div>';
  }
  if(kind==='roster-pending'){
    return '<div style="max-width:560px;margin:56px auto;padding:30px 26px;border:1px solid #e3e8ef;'
      +'border-radius:14px;background:#fafbfc;text-align:center;font-size:14px;color:#33404f;line-height:1.8">'
      +'<div style="font-size:17px;font-weight:700;margin-bottom:10px;color:#5c6675">这场名单还没发布</div>'
      +'<div>参会企业和展位信息还没导入，所以现在不排榜。名单发布后刷新本页即可看到排行；'
      +'这不是你的画像有问题。</div>'
      +'<button type="button" id="block-retry" style="margin-top:16px;padding:8px 20px;border:1px solid #cfd6e0;'
      +'border-radius:8px;background:#fff;color:#33404f;font-size:14px;cursor:pointer">刷新看看</button></div>';
  }
  if(kind==='no-match'){
    return '<div style="max-width:560px;margin:56px auto;padding:30px 26px;border:1px solid #e3e8ef;'
      +'border-radius:14px;background:#fafbfc;text-align:center;font-size:14px;color:#33404f;line-height:1.8">'
      +'<div style="font-size:17px;font-weight:700;margin-bottom:10px;color:#5c6675">这场没有匹配到合适的企业</div>'
      +'<div>名单已经发布，但按你现在的意向岗位，本轮没有被判为对口的企业。'
      +'可以回采集端调整意向后再来，或直接去现场和企业聊。</div></div>';
  }
  var busy=(kind==='busy'||kind==='preview-busy');
  var accent=busy?'#1f6feb':'#c0392b';
  var border=busy?'#cfe3ff':'#ffd7d7';
  var bg=busy?'#f5f9ff':'#fff8f8';
  var title=busy?'正在按你的画像重算':'这次没算出来';
  var desc=busy
    ? '这轮要重新判定命中 / 排除、复核岗位对口度，通常 1–3 分钟，算完会自动显示排行。'
    : '重算失败、超时或连不上服务，所以这里不显示排行。';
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
    if(COMPUTE_STATE==='profile-missing') _block='profile-missing';
    else if(COMPUTE_STATE==='busy') _block='busy';
    else if(COMPUTE_STATE==='failed') _block='failed';
    else if(COMPUTE_STATE==='roster-pending') _block='roster-pending';
    else if(COMPUTE_STATE==='no-match') _block='no-match';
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
    /* 用户主动勾选「把已投递 / 已去去掉」才过滤；只影响列表展示，不改分数与名次。 */
    if(!DETAIL_NAME){
      if(hideMarks.applied && markOn(r.name,'applied')) return false;
      if(hideMarks.visited && markOn(r.name,'visited')) return false;
    }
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
    // 层内同分用 展位号→名称 定确定性次序。
    rows.sort(function(a,b){
      const ao=onlyAsk(a)?1:0, bo=onlyAsk(b)?1:0;
      const at=fitTier(a), bt=fitTier(b);
      const ab=fitBand(a), bb=fitBand(b);
      const ah=a.state==='hit'?0:1, bh=b.state==='hit'?0:1;
      const as=(a.sector&&a.sector.rank!=null)?a.sector.rank:0;
      const bs=(b.sector&&b.sector.rank!=null)?b.sector.rank:0;
      return (ab-bb) || (at-bt) || (ah-bh) || (ao-bo) || (as-bs) || (b.score-a.score)
        || String(a.booth||'999').localeCompare(String(b.booth||'999'))
        || a.name.localeCompare(b.name);
    });
    rows.forEach(function(r,i){ r.hit_pos=i+1; });
  }
  const live=P.is_session?'<span style="color:#0f9960">● 本次画像 '+e(P.fair_id)+'</span>'
                      :(P.is_server?'<span style="color:#0f9960">● 画像 '+e(P.fair_id)+'</span>'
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
  const _infoHtml='<div class="note" style="display:block;overflow-x:auto;background:#eff4ff;border:1px solid #d6e4ff;border-radius:8px;'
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
  _mainRows.forEach(function(r,i){ r.rank=i+1; });
  if(DETAIL_NAME){
    const t=rows.findIndex(function(r){return r.name===DETAIL_NAME;});
    const position=_mainRows.findIndex(function(r){return r.name===DETAIL_NAME;});
    const prevT=position>0?_mainRows[position-1]:null;
    const nextT=position>=0?_mainRows[position+1]:null;
    const nav='<nav class="company-report-nav" aria-label="企业详情导航">'
      + '<a class="report-back" href="'+e(reportHref())+'"><span class="chevron-left" aria-hidden="true"></span>返回榜单</a>'
      + (position>=0?'<div class="report-neighbors"><span class="report-position">第 <strong>'+(position+1)+'</strong> / '+_mainRows.length+' 家</span>'
        + (prevT?'<a rel="prev" href="'+e(reportHref(prevT.name))+'" aria-label="上一家：'+e(prevT.name)+'"><span class="chevron-left" aria-hidden="true"></span><span class="neighbor-label">上一家</span></a>':'')
        + (nextT?'<a rel="next" href="'+e(reportHref(nextT.name))+'" aria-label="下一家：'+e(nextT.name)+'"><span class="neighbor-label">下一家</span><span class="rank-chevron" aria-hidden="true"></span></a>':'')
        + '</div>':'')
      + '</nav>';
    if(t<0){
      /* 榜单外：给简版档案（档案 + 岗位 + 补充线索），而不是一句「没找到企业」。
         这些公司确实不在当前画像的匹配结果里，但档案与线索照样该看得到。 */
      const off=offBoardCard(DETAIL_NAME);
      html=nav+(off
        ? ('<div class="note" style="font-size:12.5px;margin:0 0 12px;background:#fff7e6;'
            + 'border:1px solid #ffe0a3;border-radius:8px;padding:9px 12px;line-height:1.7">'
            + '⚠ <b>'+e(DETAIL_NAME)+'</b> 不在你当前方向的匹配榜单里（共 '+_mainRows.length
            + ' 家已排）。这里展示的是它的<b>企业档案、岗位清单与补充线索</b>，不带匹配分与排名。</div>'
            + off)
        : ('<div class="note">没找到企业：'+e(DETAIL_NAME)+'。</div>'));
    }else{
      html=nav
        + rowHTML(rows[t], position>=0?position:t, P)
        + '<details style="margin:12px 0"><summary style="cursor:pointer;font-size:12px">'
        + '本页完整信息（统计 / 权重微调 / 筛选 / 导出 / 现场进度）</summary>'
        + _infoHtml + '</details>';
    }
  }else{
    /* 2026-12-06：顶部信息条只留学生决策要用的「共几家 / 命中几家 / 我的意向岗位」。
       岗位总数、撤出数、工程时间戳属于采集端/评审视角，挪到「更多设置」折叠区，
       常显一行不再挤成两行。 */
    /* 2026-12-11 用户口径：排行榜顶部只留学生真会用的——共几家 + 两个排序。
       画像 ID / 命中统计 / 意向串 / 筛选说明 / 更多设置 / 实验记录 / 分组标题
       全部收进一个默认折叠（演示、验收、调试时才展开）。 */
    const _rosterPending = !!(D.roster && D.roster.pending && !rows.length);
    html='<header class="rank-heading">'
      + '<div>'
      + '<div class="rank-title">'+(_rosterPending?'名单还没发布':'推荐 '+_mainRows.length+' 家')+'</div>'
      + (_rosterPending?'':('<div class="rank-sorts" role="group" aria-label="榜单排序">'
        + '<button type="button" data-sort="hit" aria-pressed="'+(sortMode==='hit')+'">推荐顺序</button>'
        + '<button type="button" data-sort="booth" aria-pressed="'+(sortMode==='booth')+'">按展位</button>'
        + '</div>'))
      + '</div>'
      + (_rosterPending?'':('<div class="rank-actions">'
        + hideMarkBtnHtml('applied')
        + hideMarkBtnHtml('visited')
        + '</div>'))
      + '</header>'
      + eventPickerHtml();
    /* 演示 / 验收入口：默认彻底不出现在学生页面，只有 URL 带 ?demo=1 才显示。 */
    if(/[?&]demo=1/.test(location.search||'')){
      html+='<details style="margin:0 0 12px"><summary style="cursor:pointer;font-size:11.5px;color:#8b94a3">'
      + '演示设置（画像 · 筛选 · 统计 · 权重 · 导出 · 现场进度）</summary>'
      + '<div style="font-size:12px;margin:8px 0 10px">'+live
        + ' · 明确命中 '+_hitN+' / 推断 '+_infN
        + ' · 意向岗位 '+e((P.intended_jobs||[]).join('、')||'—')+'</div>'
      + hardFilterNote(_customNow)
      + '<div style="font-size:12px;margin:8px 0 10px">换个身份看效果：'
      + '<a href="/test_users.html" target="_blank">测试数据（3 套随机画像）</a>'
      + ' · <a href="/tests.html" target="_blank">测试记录</a></div>'
      + _infoHtml
      + testSaveBox(rows) + '</details>';
    }
  }
  // 实验记录已收进「更多设置」折叠，不再常显在榜单上方。
  let idx=0;
  // 排名模式不再按「命中/推断/不对口」分组渲染——那会把全局分数顺序打乱，
  // 出现第 4 名分数低于第 5 名的情况。现在只有一条连续的榜单，名次即分数序；
  // 岗位状态仍逐条显示在卡片上（展示，不影响名次）。
  const _rosterPendingList = !!(D.roster && D.roster.pending && !rows.length);
  if(!DETAIL_NAME){
    if(_mainRows.length){
      html+='<div class="rank-list">';
      _mainRows.forEach(function(r){ html+=rowBrief(r,idx++,sortMode==='booth'); });
      html+='</div>';
    }else if(!_rosterPendingList){
      html+='<p class="note rank-empty">当前条件下还没有上榜企业。可以调整求职偏好，或补充参会企业名单。</p>';
    }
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
        + '没有对口岗位，不给名次；展位与岗位数据照旧</span></summary>'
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
  bindEventPick(box);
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
    b.onclick=function(){
      const next=b.dataset.sort==='booth'?'booth':'hit';
      if(sortMode===next) return;
      sortMode=next;
      try{
        const q=new URLSearchParams(location.search);
        if(sortMode==='booth') q.set('sort','booth'); else q.delete('sort');
        const qs=q.toString();
        history.replaceState(null,'',location.pathname+(qs?'?'+qs:'')+location.hash);
      }catch(err){}
      render();
    };
  });
  box.querySelectorAll('[data-hide-mark]').forEach(function(b){
    b.onclick=function(){
      const k=b.dataset.hideMark;
      if(k!=='applied'&&k!=='visited') return;
      hideMarks[k]=!hideMarks[k];
      saveHideMarks();
      render();
    };
  });
  box.querySelectorAll('[data-mark]').forEach(function(b){
    b.onclick=function(ev){
      if(ev&&ev.preventDefault) ev.preventDefault();
      if(ev&&ev.stopPropagation) ev.stopPropagation();
      toggleMark(b.dataset.company||'', b.dataset.mark||'');
    };
  });
  box.querySelectorAll('[data-export]').forEach(function(b){
    b.onclick=function(){
      const out={generated_at:new Date().toISOString(), fair_id:P.fair_id,
                 weights:P.weights, sort_mode:sortMode,
                 rows:currentRows.map(function(r){
                   return {rank:r.rank,name:r.name,booth:r.booth,state:r.state,
                           provenance:r.provenance||null,score:r.score,effective_weight:r.effective_weight,
                           matched_jobs:r.matched_jobs,questions:r.questions};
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
  loadEvents();                 // 场次切换：登录后有多场才显示选择器
  loadMarks();                  // 用户级「已去 / 已投递」：跨场读取，未登录回退本机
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
