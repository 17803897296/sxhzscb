(function(){
const D = __TRI_DATA__;
/* 采集端 fair.js 要按当前场次读报告页写入的关注项；D 原本只在本 IIFE 内，
   暴露同一引用，active_fair_id 后续刷新时两侧同步可见。 */
try { window.D = D; } catch (e) {}
/* 测试记录查看/删除接口只给维护者；报告页据此隐藏对应入口，学生只保留保存。 */
window.__fairMaint = false;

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
function parseSortMode(v){ return v==='booth'?'booth':(v==='score'?'score':'hit'); }
let sortMode=parseSortMode(new URLSearchParams(location.search).get('sort')); // 推荐顺序(默认) / 按展位 / 按分数
let searchQuery=String(new URLSearchParams(location.search).get('q')||'').trim();
/* 榜单分页：每页 10 家，避免长表一拉到底；页码存在 URL 里，进出详情页保持原页。 */
const PAGE_SIZE=10;
let listPage=Math.max(1,parseInt(new URLSearchParams(location.search).get('page')||'1',10)||1);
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
let DETAIL_NAME = new URLSearchParams(location.search).get('detail') || '';
const COMPANY_TABS=[['jobs','岗位信息和提问'],['score','匹配分析'],['profile','企业画像']];
let companyTab='jobs';
const companyScrollState={};
function _detailCompanyKey(row){
  if(!row||!row.closest) return '';
  const co=row.closest('.company-detail-row');
  return (co&&co.getAttribute('data-company-id'))||window.__detailKey||DETAIL_NAME||'';
}
function setCompanyTab(row,key,focus){
  if(!row||!COMPANY_TABS.some(function(t){return t[0]===key;})) return;
  const coKey=_detailCompanyKey(row);
  if(key!==companyTab && coKey){
    companyScrollState[coKey+'|'+companyTab]=window.scrollY||window.pageYOffset||0;
  }
  companyTab=key;
  row.querySelectorAll('[data-company-tab]').forEach(function(b){
    const on=b.getAttribute('data-company-tab')===key;
    b.setAttribute('aria-selected',String(on));
    b.tabIndex=on?0:-1;
    if(on&&focus) b.focus();
  });
  row.querySelectorAll('[data-company-panel]').forEach(function(p){
    p.hidden=p.getAttribute('data-company-panel')!==key;
  });
  if(coKey){
    const y=companyScrollState[coKey+'|'+key];
    requestAnimationFrame(function(){ window.scrollTo(0,(typeof y==='number'&&y>0)?y:0); });
  }
}
function bindCompanyTabs(){
  if(window.__companyTabUI) return;
  window.__companyTabUI=1;
  document.addEventListener('click',function(ev){
    const t=ev.target;
    if(!t||!t.closest) return;
    const jump=t.closest('[data-company-tab-jump]');
    if(jump){
      const row=jump.closest('.company-detail-row');
      if(row) setCompanyTab(row,jump.getAttribute('data-company-tab-jump'),false);
      return;
    }
    const b=t.closest('[data-company-tab]');
    if(b){
      const row=b.closest('.company-detail-row');
      if(row) setCompanyTab(row,b.getAttribute('data-company-tab'),false);
    }
  });
  document.addEventListener('keydown',function(ev){
    const t=ev.target;
    const b=t&&t.closest&&t.closest('[data-company-tab]');
    if(!b||['ArrowLeft','ArrowRight','Home','End'].indexOf(ev.key)<0) return;
    const row=b.closest('.company-detail-row');
    if(!row) return;
    ev.preventDefault();
    const i=COMPANY_TABS.findIndex(function(x){return x[0]===b.getAttribute('data-company-tab');});
    const n=ev.key==='Home'?0:ev.key==='End'?2:(i+(ev.key==='ArrowRight'?1:2))%3;
    setCompanyTab(row,COMPANY_TABS[n][0],true);
  });
}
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
  var el=document.getElementById('recompute-note'); if(el) el.remove();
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
  semNote('正在更新匹配结果…');
  function once(isRetry){
    fetch(SEM_BASE+'/api/fair/semantics',
          {method:'POST',headers:{'Content-Type':'application/json'},
           body:JSON.stringify({intents:miss})})
      .then(function(r){ if(!r.ok) throw new Error('HTTP '+r.status); return r.json(); })
      .then(function(j){
        const got=(j&&j.map)||{}; let n=0;
        Object.keys(got).forEach(function(k){
          if(got[k]&&(got[k].titles||[]).length){
            D.intent_semantics=D.intent_semantics||{};
            D.intent_semantics[k]=got[k]; semStore(k,got[k]); n++;
          }
        });
        if(n){ semNote('匹配结果已更新'); lastSig=''; render(); }
        else semNote('');
      })
      .catch(function(){
        if(!isRetry){ setTimeout(function(){ once(true); },900); return; }
        semNote('');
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

function _rosterHasNoPositions(r){
  if(!r || !r.count || r.pending) return false;
  const miss=r.missing||[];
  if(miss.length<r.count || !miss.length) return false;
  return miss.every(function(m){
    if(!m) return false;
    const cat=String(m.category||'');
    if(cat!=='no_roster_jobs' && cat!=='no_direction_match') return false;
    const jobs=Array.isArray(m.jobs)?m.jobs:[];
    const ph=Array.isArray(m.placeholders)?m.placeholders:[];
    const raw=String(m.raw||((m.raw_lines||[]).join(''))||'').trim();
    return !jobs.length && !ph.length && !raw && !m.has_positions_record;
  });
}
// 获取响应头和读取正文共用同一个超时。网络中断时必须让等待页有出口。
async function matchJson(url, options, ms){
  const controller=typeof AbortController==='function'?new AbortController():null;
  const opts=Object.assign({cache:'no-store'}, options);
  if(controller) opts.signal=controller.signal;
  let timer;
  try{
    const timeout=new Promise(function(_,reject){
      timer=setTimeout(function(){
        reject(new Error('匹配请求超时'));
        if(controller) controller.abort();
      }, ms);
    });
    const request=fetch(url,opts).then(async function(r){
      if(!r.ok){
        let detail='';
        try{ const j=await r.json(); detail=(j&&(j.error||j.note||j.message))||''; }catch(_e){}
        throw Object.assign(new Error('HTTP '+r.status+(detail?'：'+detail:'')),
          {status:r.status,serverError:detail});
      }
      return r.json();
    });
    return await Promise.race([request,timeout]);
  }finally{ clearTimeout(timer); }
}
let payloadRun=null;
var MATCH_LAST_ERROR='';
function cancelMatchRequests(){
  if(payloadRun) clearTimeout(payloadRun.timer);
  payloadRun=null;
  window.__payloadReq=(window.__payloadReq||0)+1;
  window.__previewReq=(window.__previewReq||0)+1;
  PREVIEW=null;
}
function refreshFromServer(){
  if(!/^https?:$/.test(location.protocol)) return;
  if(isMatchStart()) return;
  var _eid=(typeof fairEventId==='function')?fairEventId():'';
  var _retryFlag=window.__payloadRetry===true;
  window.__payloadRetry=false;
  var _url='/api/fair/payload'+( _eid?'?event_id='+encodeURIComponent(_eid):'');
  var _retryNext=_retryFlag;
  // 挂载、初始化和登录信息返回都可能请求同一场次，合并进行中的读取与轮询。
  if(payloadRun && payloadRun.eid===_eid && isReportView()) return;
  if(payloadRun) clearTimeout(payloadRun.timer);
  const run=payloadRun={eid:_eid,timer:null,deadline:Date.now()+180000};
  var _seq=(window.__payloadReq=(window.__payloadReq||0)+1);
  var _liveEid=function(){return (typeof fairEventId==='function')?fairEventId():'';};
  function stale(){
    if(_seq!==window.__payloadReq) return true;
    if(_liveEid()===_eid) return false;
    payloadRun=null;
    refreshFromServer();
    return true;
  }
  let polls=0, failures=0;
  function fail(state){
    payloadRun=null;
    matchPreparing=false; payloadReady=true;
    COMPUTE_STATE=state; render();
  }
  function later(delay){
    run.timer=setTimeout(go,Math.min(delay,Math.max(0,run.deadline-Date.now())));
  }
  async function go(){
    if(stale()) return;
    const left=run.deadline-Date.now();
    if(left<=0){ fail(polls?'still-computing':'failed'); return; }
    let p;
    try{
      var _reqUrl=_url+(_retryNext?(_eid?'&':'?')+'retry=1':'');
      _retryNext=false;
      p=await matchJson(_reqUrl,{},Math.min(left,12000));
    }catch(err){
      if(stale()) return;
      const status=err.status||0;
      const permanent=status>=400 && status<500 && status!==408 && status!==429;
      if(!permanent && failures++<1){ later(800); return; }
      MATCH_LAST_ERROR=(err&&(err.serverError||err.message))||String(err);
      console.error('匹配请求失败',err);
      fail('failed'); return;
    }
    if(stale()) return;
    try{
      if(p && p.profile_missing){
        /* 切到场次但没填过这份画像：给明确入口，不显示上一场的榜单。 */
        lastSig=''; fail('profile-missing'); return;
      }
      /* 提交画像后服务端正在按新画像重算命中/排除，前端轮询直到算完，
         期间绝不把上一个学生的意向岗位结论当成当前结果展示。 */
      if(p && p.computing){
        matchPreparing=false;
        showComputing(p);
        if(!polls) render();
        failures=0;
        later([900,1800,3000][polls++]||4000);
        return;
      }
      if(!p || p.ok===false || !Array.isArray(p.rows)){
        MATCH_LAST_ERROR=(p&&(p.error||p.note))||'服务端未返回匹配结果';
        console.warn('匹配接口返回失败',p);
        fail('failed'); return;
      }
      MATCH_LAST_ERROR='';
      payloadRun=null;
      hideComputing();
      matchPreparing=false;
      if(COMPUTE_STATE==='profile-missing') COMPUTE_STATE='idle';
      /* 必须同步 generated_at：否则 15 秒版本轮询会永远认为「数据已更新」，
         每轮都提示一次（甚至反复刷新），用户在匹配端看到的就是「一直刷」。 */
      if(p.generated_at) D.generated_at=p.generated_at;
      /* 名单/场次元信息先同步：空榜时也要靠它们区分「名单没发布」和「真没匹配」。 */
      if(p.roster) D.roster=p.roster;
      if(p.active_fair_id) D.active_fair_id=p.active_fair_id;
      if(p.stats) D.stats=p.stats;
      D.biz_fit_no=p.biz_fit_no||{count:0,items:[]};
      D.campus_no_fit=p.campus_no_fit||{count:0,items:[]};
      if(!p.rows || !p.rows.length){
        /* 空态分开说：名单未发布 / 名单有但没岗位资料 / 名单已发布但没有匹配。 */
        payloadReady=true;
        const _roster=p.roster||{};
        let _emptyState=_roster.pending?'roster-pending':'no-match';
        if(_emptyState==='no-match' && _rosterHasNoPositions(_roster)) _emptyState='roster-no-jobs';
        COMPUTE_STATE=_emptyState;
        render(); return;
      }
      if(COMPUTE_STATE==='roster-pending'||COMPUTE_STATE==='roster-no-jobs'
         ||COMPUTE_STATE==='no-match') COMPUTE_STATE='idle';
      payloadReady=true;
      D.rows=hydrateDecision(p.rows); D.weights=p.weights||D.weights; D.profile=p.profile||D.profile;
      D.profile_inherited=!!p.profile_inherited;
      D.profile_from_event=p.profile_from_event||'';
      D.profile_from_event_name=p.profile_from_event_name||'';
      D.stats=p.stats||D.stats; D.sources=p.sources||D.sources;
      /* 提交新画像后服务端会按新的 intended_jobs 重算语义映射；
         这里必须同步刷新，否则学生刚勾的岗位查不到映射、静默退化成字面匹配。 */
      if(p.intent_semantics) D.intent_semantics=p.intent_semantics;
      if(p.biz_fit_no) D.biz_fit_no=p.biz_fit_no;
      if(p.campus_no_fit) D.campus_no_fit=p.campus_no_fit;
      if(p.hard_filter) D.hard_filter=p.hard_filter;
      if(p.roster) D.roster=p.roster;
      if(p.active_fair_id) D.active_fair_id=p.active_fair_id;
      if(p.province_map) D.province_map=p.province_map;   /* 旧 PM 变量已死，只透传 */
      BASE=D.rows; W0=D.weights;
      lastSig=''; render();
    }catch(err){
      MATCH_LAST_ERROR='页面显示异常：'+((err&&err.message)||String(err));
      console.error('匹配结果显示失败',err);
      if(!stale()) fail('failed');
    }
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
          /* 合并后的问句由展示层统一排序、去重、最多直显 3 条，这里不再提前截断 */
          questions:(r.questions||[]).slice(),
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
  var _pseq=(window.__previewReq=(window.__previewReq||0)+1);
  var _liveEid=function(){return (typeof fairEventId==='function')?fairEventId():'';};
  var _pstale=function(){ return _pseq!==window.__previewReq || _liveEid()!==_eid; };
  matchJson(SEM_BASE+'/api/fair/preview',{method:'POST',
        headers:{'Content-Type':'application/json'},
        body:JSON.stringify({document:doc, event_id:_eid})},45000)
    .then(function(j){
      if(_pstale()) return;    /* 切场后迟到响应丢弃，不覆盖新场次的预览 */
      if(!j||!j.ok||!Array.isArray(j.rows)) throw new Error(j&&j.error||'preview failed');
      const byName={};
      (j.rows||[]).forEach(function(rw){ byName[rw.name]=rw; });
      /* 新画像的语义映射并进 D，报告里「语义命中」的口径跟着换画像走 */
      if(j.intent_semantics&&Object.keys(j.intent_semantics).length){
        D.intent_semantics=D.intent_semantics||{};
        Object.keys(j.intent_semantics).forEach(function(k){ D.intent_semantics[k]=j.intent_semantics[k]; });
      }
      if(j.biz_fit_no) D.biz_fit_no=j.biz_fit_no;
      if(j.campus_no_fit) D.campus_no_fit=j.campus_no_fit;
      /* tried 必须带回去：预览只覆盖部分企业，没覆盖的行会一直标 pending；
         丢了 tried，下一轮 render 的守卫（tried!==sig）恒成立，就会重新发起
         预览 → PREVIEW 被重置成空 → 遮罩判断看到 byName 空又把排行遮住，
         表现为「判定完了排行永远不出来、一直转预览」（2026-12-12 用户实测）。 */
      PREVIEW={sig:sig, byName:byName, inflight:false, tried:sig, empty:j.rows.length===0};
      window.__previewState='done rows='+(j.rows||[]).length;   /* 诊断探针 */
      semNote('匹配结果已更新');
      lastSig=''; render();
    })
    .catch(function(err){
      if(_pstale()) return;
      /* 失败同样要带 tried：否则失败一次就无限自动重发，失败遮罩永远刷不掉 */
      PREVIEW={sig:sig, byName:{}, inflight:false, tried:sig};
      window.__previewState='failed: '+(err&&err.message||err);   /* 诊断探针 */
      lastSig=''; render();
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
  const sw=box.querySelector('#match-switch');
  if(sw&&!sw.__bound){ sw.__bound=1; sw.onclick=exitMatchRanking; }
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
let matchEntered = window.__FORCE_REPORT===1
  && new URLSearchParams(location.search).get('enter')==='1';
let matchPreparing=matchEntered;
let payloadReady=false;
let matchingStartedAt=0, matchingTimer=null, matchingUnload=null;
const MATCHING_TIP_DEFAULT='匹配结果生成后将自动展示，请稍候…';
const MATCHING_TIP_LATE='还在等待结果，完成后将自动展示。';
const MATCHING_LATE_MS=30000;
function stopMatchingWait(){
  matchingStartedAt=0;
  if(matchingTimer){ clearTimeout(matchingTimer); matchingTimer=null; }
  if(matchingUnload){ window.removeEventListener('pagehide',matchingUnload); matchingUnload=null; }
}
function startMatchingWait(){
  if(!matchingStartedAt) matchingStartedAt=Date.now();
  if(!matchingUnload){
    matchingUnload=function(){ stopMatchingWait(); };
    window.addEventListener('pagehide',matchingUnload);
  }
  if(matchingTimer){ clearTimeout(matchingTimer); matchingTimer=null; }
  const setTip=function(){
    const tip=document.getElementById('matching-tip');
    const late=Date.now()-matchingStartedAt>=MATCHING_LATE_MS;
    if(tip) tip.textContent=late?MATCHING_TIP_LATE:MATCHING_TIP_DEFAULT;
    const back=document.getElementById('matching-back');
    if(back){
      back.hidden=!(late && isMatchView());
      back.onclick=exitMatchRanking;
    }
  };
  setTip();
  const schedule=function(){
    const left=MATCHING_LATE_MS-(Date.now()-matchingStartedAt);
    if(left<=0) return;
    matchingTimer=setTimeout(function(){
      matchingTimer=null;
      if(!matchingStartedAt) return;
      setTip();
      if(Date.now()-matchingStartedAt<MATCHING_LATE_MS) schedule();
    },left+20);
  };
  schedule();
}
function showMatchingCard(box){
  if(!box) return;
  if(box.querySelector('#matching-placeholder')){
    currentRows=[];
    if(!matchingStartedAt) startMatchingWait();
    return;
  }
  suppress=true;
  semNote('');
  var rn=document.getElementById('recompute-note'); if(rn) rn.remove();
  box.innerHTML=matchPreparingHtml();
  currentRows=[];
  startMatchingWait();
  setTimeout(function(){ suppress=false; },60);
}
let eventsLoaded=false, eventsError='';
let matchReserve={event_id:'',loaded:false,busy:false,subscribed:false,count:0,error:''};
let matchNotify={loaded:false,busy:false,enabled:false,error:''};
let matchReuse={event_id:'',loaded:false,busy:false,profiles:[],error:''};

function isMatchView(){
  return window.__FORCE_REPORT===1 && !DETAIL_NAME;
}
function isMatchStart(){
  return isMatchView() && !matchEntered;
}
function _fmtHeldDay(s){
  const m=/^(\d{4})-(\d{1,2})-(\d{1,2})/.exec(String(s||'').trim());
  if(!m) return String(s||'').trim();
  return parseInt(m[2],10)+'月'+parseInt(m[3],10)+'日';
}
function _eventTitle(ev){
  if(!ev) return '';
  const day=_fmtHeldDay(ev.held_on);
  const name=String(ev.name||'').trim();
  const school=String(ev.school||'').trim();
  const label=name
    ? ((school && name.indexOf(school)<0) ? school+' '+name : name)
    : (school||String(ev.event_id||''));
  return [day,label].filter(Boolean).join(' ');
}
function _eventStatusLabel(ev){
  if(!ev) return '';
  if(ev.state_label) return String(ev.state_label);
  return (ev.action==='match'||ev.has_roster)?'有名单':'名单更新中';
}
function currentMatchEvent(){
  const evs=window.__fairEvents||[];
  if(!evs.length) return null;
  const cur=(typeof fairEventId==='function')?fairEventId():'';
  for(let i=0;i<evs.length;i++){
    if(String(evs[i].event_id||'')===cur) return evs[i];
  }
  return evs[0];
}
function _pickDefaultEvent(evs){
  const d=new Date();
  const today=d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')
    +'-'+String(d.getDate()).padStart(2,'0');
  const upcoming=evs.filter(function(e){ return String(e.held_on||'')>=today; })
    .sort(function(a,b){ return String(a.held_on||'').localeCompare(String(b.held_on||'')); });
  if(upcoming.length) return upcoming[0];
  const past=evs.slice().sort(function(a,b){
    return String(b.held_on||'').localeCompare(String(a.held_on||''));
  });
  return past[0]||evs[0];
}
function _syncMatchEventChoice(cur){
  const q=new URLSearchParams(location.search);
  if(cur) q.set('event_id',cur); else q.delete('event_id');
  q.delete('detail'); q.delete('name'); q.delete('from'); q.delete('report');
  const qs=q.toString();
  try{ history.replaceState(null,'',location.pathname+(qs?'?'+qs:'')+location.hash); }catch(err){}
}
function _matchStatusText(ev){
  if(!ev) return '';
  const id=String(ev.event_id||'');
  let line=_eventStatusLabel(ev);
  if(ev.action==='match'){
    const n=Number(ev.roster_count)||0;
    if(n>0) line+=' · 本场共 '+n+' 家参会企业';
  }else if(matchReserve.event_id===id&&matchReserve.subscribed){
    line+=' · 已登记';
  }else if(matchReserve.event_id===id&&matchReserve.error){
    line+=' · '+matchReserve.error;
  }
  return line;
}
function _matchHintText(ev){
  if(!ev) return '';
  const id=String(ev.event_id||'');
  if(ev.action==='match') return '';
  if(matchReserve.event_id===id&&matchReserve.subscribed)
    return '名单公布后通知你。';
  if(matchReserve.event_id===id&&matchReserve.error)
    return '预约状态读取失败，请重试。';
  return '';
}
function loadReserveState(eid, force){
  if(!eid) return;
  if(!force && matchReserve.event_id===eid && matchReserve.loaded) return;
  matchReserve={event_id:eid,loaded:false,busy:false,subscribed:false,count:0,error:''};
  fetch('/api/fair/event-subscriptions?event_id='+encodeURIComponent(eid),
        {cache:'no-store'})
    .then(function(r){ if(!r.ok) throw new Error('HTTP '+r.status); return r.json(); })
    .then(function(j){
      if(!j||!j.ok) throw new Error((j&&j.error)||'加载预约状态失败');
      if(((typeof fairEventId==='function')?fairEventId():'')!==eid) return;
      matchReserve={event_id:eid,loaded:true,busy:false,subscribed:!!j.subscribed,
        count:Number(j.count)||0,error:''};
      updateMatchStartState();
    }).catch(function(){
      if(matchReserve.event_id!==eid) return;
      matchReserve.loaded=true; matchReserve.error='预约状态加载失败';
      updateMatchStartState();
    });
}
function loadNotifyPref(force){
  if(!isMatchView()) return;
  if(!force && (matchNotify.loaded||matchNotify.busy)) return;
  fetch('/api/fair/notification-prefs',{cache:'no-store'})
    .then(function(r){ if(!r.ok) throw new Error('HTTP '+r.status); return r.json(); })
    .then(function(j){
      if(!j||!j.ok) throw new Error((j&&j.error)||'加载通知设置失败');
      matchNotify={loaded:true,busy:false,enabled:!!j.new_event,error:''};
      updateMatchStartState();
    }).catch(function(){
      matchNotify={loaded:true,busy:false,enabled:false,
        error:'通知设置加载失败，请点击重试'};
      updateMatchStartState();
    });
}
function toggleNotifyPref(){
  if(matchNotify.busy) return;
  if(!matchNotify.loaded){ loadNotifyPref(true); return; }
  const next=!matchNotify.enabled;
  matchNotify.busy=true; matchNotify.error='';
  updateMatchStartState();
  fetch('/api/fair/notification-prefs',{
    method:'POST',headers:{'Content-Type':'application/json'},
    credentials:'same-origin',body:JSON.stringify({new_event:next})
  }).then(function(r){
    return r.json().catch(function(){return {};}).then(function(j){
      return {ok:r.ok,j:j||{}};
    });
  }).then(function(pair){
    if(!pair.ok||!pair.j.ok) throw new Error(pair.j.error||'保存失败');
    matchNotify={loaded:true,busy:false,enabled:!!pair.j.new_event,error:''};
    updateMatchStartState();
  }).catch(function(err){
    matchNotify.busy=false;
    matchNotify.error=(err&&err.message)||'保存失败，请稍后重试';
    updateMatchStartState();
  });
}
function toggleReserve(ev){
  if(!ev||ev.action==='match') return;
  const eid=String(ev.event_id||'');
  if(!eid||matchReserve.busy) return;
  const next=!(matchReserve.event_id===eid&&matchReserve.subscribed);
  matchReserve={event_id:eid,loaded:true,busy:true,
    subscribed:matchReserve.event_id===eid?!!matchReserve.subscribed:false,
    count:matchReserve.event_id===eid?(Number(matchReserve.count)||0):0,error:''};
  updateMatchStartState();
  fetch('/api/fair/event-subscriptions',{
    method:'POST',headers:{'Content-Type':'application/json'},
    credentials:'same-origin',
    body:JSON.stringify({event_id:eid,action:next?'subscribe':'unsubscribe'})
  }).then(function(r){
    return r.json().catch(function(){return {};}).then(function(j){
      return {ok:r.ok,j:j||{}};
    });
  }).then(function(pair){
    if(!pair.ok||!pair.j.ok) throw new Error(pair.j.error||'操作失败');
    if(((typeof fairEventId==='function')?fairEventId():'')!==eid) return;
    matchReserve={event_id:eid,loaded:true,busy:false,
      subscribed:!!pair.j.subscribed,count:Number(pair.j.count)||0,error:''};
    updateMatchStartState();
  }).catch(function(err){
    if(matchReserve.event_id!==eid) return;
    matchReserve.busy=false;
    matchReserve.error=(err&&err.message)||'操作失败，请稍后重试';
    updateMatchStartState();
  });
}
function updateMatchStartState(){
  const box=document.getElementById('mres');
  if(!box) return;
  const ev=currentMatchEvent();
  const primary=box.querySelector('#match-primary');
  const status=box.querySelector('#match-event-status');
  const hint=box.querySelector('#match-event-hint');
  const notifyBtn=box.querySelector('#new-event-notify');
  const notifyState=box.querySelector('#new-event-notify-state');
  const notifyErr=box.querySelector('#new-event-notify-err');
  if(primary&&ev){
    const ready=ev.action==='match';
    if(ready){
      primary.disabled=false; primary.textContent='匹配';
      primary.className='ms-primary'; primary.setAttribute('data-action','match');
    }else{
      const sub=matchReserve.event_id===String(ev.event_id||'')&&matchReserve.subscribed;
      primary.disabled=!!matchReserve.busy;
      primary.textContent=matchReserve.busy?'处理中…':(sub?'已登记 · 取消预约':'预约');
      primary.className='ms-primary ms-reserve'+(sub?' is-on':'');
      primary.setAttribute('data-action','reserve');
    }
  }
  if(status&&ev){
    const ready=ev.action==='match';
    status.className='ms-status'+(ready?' is-ready':
      ((ev.state==='upcoming'||ev.state==='rolling')?' is-updating':' is-waiting'));
    const txt=status.querySelector('.ms-status-text');
    if(txt) txt.textContent=_matchStatusText(ev);
  }
  if(hint) hint.textContent=_matchHintText(ev);
  if(notifyBtn){
    notifyBtn.disabled=!!matchNotify.busy;
    notifyBtn.setAttribute('aria-pressed',matchNotify.enabled?'true':'false');
    notifyBtn.className='ms-notify-toggle'+(matchNotify.enabled?' is-on':'');
  }
  if(notifyState){
    notifyState.textContent=matchNotify.busy?'保存中…':(matchNotify.enabled?'已开启':'未开启');
  }
  if(notifyErr){
    notifyErr.textContent=matchNotify.error||'';
    notifyErr.hidden=!matchNotify.error;
  }
}
function matchStartHtml(){
  if(eventsError==='login'){
    const next=location.pathname+location.search;
    return '<div class="match-start"><div class="match-start-card">'
      +'<div class="ms-eyebrow">双选会匹配</div>'
      +'<h1 class="ms-title">先登录，再选场次</h1>'
      +'<a class="ms-primary" href="/login.html?next='+e(encodeURIComponent(next))+'">去登录 / 注册</a>'
      +'</div></div>';
  }
  if(eventsError==='net'&&!eventsLoaded){
    return '<div class="match-start"><div class="match-start-card">'
      +'<div class="ms-eyebrow">双选会匹配</div><h1 class="ms-title">场次没加载出来</h1>'
      +'<p class="ms-sub">连不上服务，请稍后重试。</p>'
      +'<button type="button" id="match-reload" class="ms-primary">重新加载</button>'
      +'</div></div>';
  }
  if(!eventsLoaded){
    return '<div class="match-start"><div class="match-start-card">'
      +'<div class="ms-loading">正在加载场次…</div></div></div>';
  }
  if(eventsError==='net'){
    return '<div class="match-start"><div class="match-start-card">'
      +'<div class="ms-eyebrow">双选会匹配</div><h1 class="ms-title">场次没加载出来</h1>'
      +'<p class="ms-sub">连不上服务，请稍后重试。</p>'
      +'<button type="button" id="match-reload" class="ms-primary">重新加载</button>'
      +'</div></div>';
  }
  const evs=window.__fairEvents||[];
  const notifyStateTxt=matchNotify.busy?'保存中…':(matchNotify.enabled?'已开启':'未开启');
  const notifyBtnHtml='<button type="button" id="new-event-notify" class="ms-notify-toggle'
    +(matchNotify.enabled?' is-on':'')+'" aria-pressed="'+(matchNotify.enabled?'true':'false')+'"'
    +(matchNotify.busy?' disabled':'')+'>'
    +'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9"/><path d="M10 21h4"/></svg>'
    +'<span class="ms-notify-label">新增双选会信息通知我</span>'
    +'<span class="ms-notify-state" id="new-event-notify-state">'+e(notifyStateTxt)+'</span></button>'
    +'<div class="ms-notify-err" id="new-event-notify-err"'+(matchNotify.error?'':' hidden')+'>'
    +e(matchNotify.error||'')+'</div>';
  if(!evs.length){
    return '<div class="match-start"><div class="match-start-card">'
      +'<div class="ms-eyebrow">双选会匹配</div><h1 class="ms-title">暂无可选场次</h1>'
      +notifyBtnHtml
      +'</div></div>';
  }
  const ev=currentMatchEvent();
  const cur=ev?String(ev.event_id||''):'';
  const opts=evs.map(function(it){
    const id=String(it.event_id||'');
    const label=_eventTitle(it)+' · '+_eventStatusLabel(it);
    return '<option value="'+e(id)+'"'+(id===cur?' selected':'')+'>'+e(label)+'</option>';
  }).join('');
  const ready=!!(ev&&ev.action==='match');
  const sub=!!(ev&&matchReserve.event_id===cur&&matchReserve.subscribed);
  const statusCls=ready?' is-ready':
    ((ev&&(ev.state==='upcoming'||ev.state==='rolling'))?' is-updating':' is-waiting');
  const primaryTxt=ready?'匹配':(matchReserve.busy?'处理中…':(sub?'已登记 · 取消预约':'预约'));
  const primaryCls='ms-primary'+(ready?'':' ms-reserve'+(sub?' is-on':''));
  return '<div class="match-start"><div class="match-start-card">'
    +'<div class="ms-eyebrow">双选会匹配</div>'
    +'<h1 class="ms-title">选择场次，开始匹配</h1>'
    +'<label class="ms-field-label" for="event-pick">双选会场次</label>'
    +'<div class="ms-select-wrap"><select id="event-pick" class="ms-select" aria-label="选择双选会场次">'
    +opts+'</select></div>'
    +'<div class="ms-status'+statusCls+'" id="match-event-status" role="status">'
    +'<span class="ms-dot" aria-hidden="true"></span>'
    +'<span class="ms-status-text">'+e(_matchStatusText(ev))+'</span></div>'
    +'<button type="button" id="match-primary" class="'+primaryCls+'" data-action="'
    +(ready?'match':'reserve')+'"'+((!ready&&matchReserve.busy)?' disabled':'')+'>'
    +e(primaryTxt)+'</button>'
    +'<div class="ms-hint" id="match-event-hint">'+e(_matchHintText(ev))+'</div>'
    +'<div class="ms-divider" aria-hidden="true"></div>'
    +notifyBtnHtml
    +'</div></div>';
}
function bindMatchStart(box){
  const sel=box.querySelector('#event-pick');
  if(sel&&!sel.__bound){
    sel.__bound=1;
    sel.onchange=function(){
      const v=sel.value||'';
      try{ if(v) localStorage.setItem('fair_event_id',v); }catch(err){}
      _syncMatchEventChoice(v);
      matchReserve={event_id:v,loaded:false,busy:false,subscribed:false,count:0,error:''};
      updateMatchStartState();
      loadReserveState(v,true);
    };
  }
  const primary=box.querySelector('#match-primary');
  if(primary&&!primary.__bound){
    primary.__bound=1;
    primary.onclick=function(){
      const ev=currentMatchEvent();
      if(!ev) return;
      if(ev.action==='match'){ enterMatchRanking(); return; }
      toggleReserve(ev);
    };
  }
  const notifyBtn=box.querySelector('#new-event-notify');
  if(notifyBtn&&!notifyBtn.__bound){
    notifyBtn.__bound=1; notifyBtn.onclick=toggleNotifyPref;
  }
  const reload=box.querySelector('#match-reload');
  if(reload&&!reload.__bound){
    reload.__bound=1;
    reload.onclick=function(){ eventsLoaded=false; eventsError=''; render(); loadEvents(); };
  }
}
function matchPreparingHtml(){
  return '<div class="match-start"><div id="matching-placeholder" class="matching-loading" role="status" aria-live="polite" aria-label="正在准备你的匹配结果">'
    +'<div class="matching-head">'
    +'<div class="matching-spinner" aria-hidden="true"></div>'
    +'<div><h3>正在为你匹配合适的岗位</h3>'
    +'<p>正在结合你的个人画像、求职偏好与企业信息进行分析。</p></div>'
    +'</div>'
    +'<div class="matching-track" aria-hidden="true"><div class="matching-bar"></div></div>'
    +'<p class="matching-tip" id="matching-tip">匹配结果生成后将自动展示，请稍候…</p>'
    +'<button hidden type="button" id="matching-back" style="margin-top:12px;padding:8px 14px;color:#08765d;background:white;border:1px solid #cfded8;border-radius:10px">返回选场次</button>'
    +'</div></div>';
}
function _reuseSourceLabel(eid){
  const evs=window.__fairEvents||[];
  for(let i=0;i<evs.length;i++){
    if(String(evs[i].event_id||'')===String(eid)) return _eventTitle(evs[i]);
  }
  return String(eid);
}
function loadReuseProfiles(eid,force){
  eid=String(eid||'');
  if(!eid) return;
  if(matchReuse.event_id!==eid) matchReuse={event_id:eid,loaded:false,busy:false,profiles:[],error:''};
  if(force){ matchReuse.loaded=false; matchReuse.error=''; }
  if(matchReuse.busy||matchReuse.loaded) return;
  matchReuse.busy=true; matchReuse.error='';
  fetch('/api/auth/profiles',{cache:'no-store'}).then(function(r){
    if(!r.ok) throw new Error('HTTP '+r.status);
    return r.json();
  }).then(function(j){
    if(matchReuse.event_id!==eid) return;
    const list=(j&&Array.isArray(j.profiles))?j.profiles
      :(Array.isArray(window.__fairMyProfiles)?window.__fairMyProfiles:[]);
    matchReuse.profiles=list.filter(function(p){
      return p&&p.event_id&&String(p.event_id)!==eid;
    }).sort(function(a,b){
      return String(b.updated_at||'').localeCompare(String(a.updated_at||''));
    });
    matchReuse.loaded=true; matchReuse.busy=false; matchReuse.error='';
    if(COMPUTE_STATE==='profile-missing') render();
  }).catch(function(err){
    if(matchReuse.event_id!==eid) return;
    matchReuse.loaded=true; matchReuse.busy=false;
    matchReuse.error='读取其他场次画像失败：'+((err&&err.message)||'网络异常');
    if(COMPUTE_STATE==='profile-missing') render();
  });
}
function applyReuseProfile(sourceEid){
  const targetEid=(typeof fairEventId==='function')?fairEventId():'';
  sourceEid=String(sourceEid||'');
  if(!targetEid||!sourceEid||matchReuse.busy) return;
  matchReuse.busy=true; matchReuse.error=''; render();
  fetch('/api/fair/active-profile?event_id='+encodeURIComponent(sourceEid),{cache:'no-store'})
    .then(function(r){
      return r.json().catch(function(){ return {}; }).then(function(d){
        if(!r.ok) throw new Error((d&&(d.error||d.reason))||('HTTP '+r.status));
        return d;
      });
    })
    .then(function(info){
      if(!info||!info.ok||!info.document) throw new Error((info&&(info.error||info.reason))||'来源场次没有可沿用的画像');
      const copy=JSON.parse(JSON.stringify(info.document));
      copy.fair_id=targetEid;
      return postProfileDocument({document:copy,event_id:targetEid});
    }).then(function(){
      matchReuse={event_id:targetEid,loaded:true,busy:false,profiles:[],error:''};
      COMPUTE_STATE='idle'; hideComputing(); lastSig=''; PREVIEW=null; stopMatchingWait();
      if(isMatchView()){ matchPreparing=true; payloadReady=false; }
      render();
      refreshFromServer();
    }).catch(function(err){
      matchReuse.busy=false;
      matchReuse.error=(err&&err.message)||'沿用失败，请重试';
      if(COMPUTE_STATE==='profile-missing') render();
    });
}
/* 采集页 shim 会改写 window.fetch 的 /api/fair/profile（把 body 当成 answers 重建文档），
   这里传的是已完整画像文档，用 XHR 直达保存接口，避免被重建为空画像。 */
function postProfileDocument(payload){
  return new Promise(function(resolve,reject){
    try{
      const xhr=new XMLHttpRequest();
      xhr.open('POST','/api/fair/profile',true);
      xhr.setRequestHeader('Content-Type','application/json');
      xhr.onreadystatechange=function(){
        if(xhr.readyState!==4) return;
        let d=null;
        try{ d=JSON.parse(xhr.responseText||'{}'); }catch(err){}
        if(xhr.status<200||xhr.status>=300||!d||!d.ok){
          reject(new Error((d&&(d.error||d.detail))||('保存失败（HTTP '+xhr.status+'）')));
        }else{
          resolve(d);
        }
      };
      xhr.onerror=function(){ reject(new Error('连不上服务，沿用失败，请重试')); };
      xhr.send(JSON.stringify(payload));
    }catch(err){ reject(err); }
  });
}
function enterMatchRanking(){
  const ev=currentMatchEvent();
  if(!ev||ev.action!=='match') return;
  const eid=String(ev.event_id||'');
  matchEntered=true; matchPreparing=true; payloadReady=false; listPage=1; stopMatchingWait();
  const q=new URLSearchParams(location.search);
  if(eid) q.set('event_id',eid); else q.delete('event_id');
  q.set('enter','1');
  q.delete('detail'); q.delete('name'); q.delete('from'); q.delete('report'); q.delete('page');
  const qs=q.toString();
  try{ history.replaceState(null,'',location.pathname+(qs?'?'+qs:'')+location.hash); }catch(err){}
  render();
  refreshFromServer();
}
function exitMatchRanking(){
  cancelMatchRequests();
  matchEntered=false; matchPreparing=false; payloadReady=false;
  COMPUTE_STATE='idle'; hideComputing(); stopMatchingWait();
  listPage=1;
  const q=new URLSearchParams(location.search);
  q.delete('enter'); q.delete('detail'); q.delete('name'); q.delete('from'); q.delete('page'); q.delete('q');
  const qs=q.toString();
  try{ history.replaceState(null,'',location.pathname+(qs?'?'+qs:'')+location.hash); }catch(err){}
  render();
  const ev=currentMatchEvent();
  if(ev) loadReserveState(String(ev.event_id||''),true);
  loadNotifyPref();
}
function matchHeaderEventHtml(){
  if(!isMatchView()) return eventPickerHtml();
  const ev=currentMatchEvent();
  if(!ev) return '';
  const ready=ev.action==='match';
  return '<div class="match-event-bar">'
    +'<div class="match-event-where">'
    +'<span class="match-event-name" title="'+e(_eventTitle(ev))+'">'+e(_eventTitle(ev))+'</span>'
    +'<span class="match-event-pill'+(ready?' is-ready':'')+'">'+e(_eventStatusLabel(ev))+'</span>'
    +'</div>'
    +'<button type="button" class="match-switch" id="match-switch">切换场次</button></div>';
}
function loadEvents(){
  if(!/^https?:$/.test(location.protocol)||!isReportView()) return;
  fetch('/api/auth/me',{cache:'no-store'}).then(function(r){
    if(r.status===401){ const er=new Error('login'); er.code='login'; throw er; }
    if(!r.ok) throw new Error('HTTP '+r.status);
    return r.json();
  }).then(function(j){
    if(!(j&&j.ok)){ const er=new Error('login'); er.code='login'; throw er; }
    window.__fairMaint=!!j.maintainer;
    const evs=Array.isArray(j.events)?j.events:[];
    window.__fairEvents=evs;
    window.__fairMyProfiles=j.profiles||[];
    eventsLoaded=true; eventsError='';
    if(isMatchView()){
      let cur=(typeof fairEventId==='function')?fairEventId():'';
      const has=evs.some(function(it){ return String(it.event_id||'')===cur; });
      if(!has&&evs.length){
        cur=String(_pickDefaultEvent(evs).event_id||'');
        try{ if(cur) localStorage.setItem('fair_event_id',cur); }catch(err){}
        _syncMatchEventChoice(cur);
      }
      if(isMatchStart()&&cur) loadReserveState(cur,true);
      if(isMatchStart()) loadNotifyPref();
    }
    render();
    if(isMatchView() && matchEntered && (!payloadReady || COMPUTE_STATE==='busy')) refreshFromServer();
  }).catch(function(err){
    eventsLoaded=true; window.__fairEvents=[];
    eventsError=(err&&err.code==='login')?'login':'net';
    render();
  });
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
  }catch(err){ console.warn('榜单筛选偏好未保存',err.name); }
}
function offRank(r){
  return r.biz_fit && r.biz_fit.fit==='no' && !r.state_recalc;
}
function filterReportRows(allRows, filter, hideMarks, detail){
  // 先限定筛选范围，再应用个人标记。只统计本来能上榜的企业。
  const hidden=new Set();
  const rows=allRows.filter(function(r){
    if(filter==='gap' && !(r.gaps||[]).length) return false;
    if(filter==='infer' && r.state!=='inferred') return false;
    if(!detail && ((hideMarks.applied && markOn(r.name,'applied')) ||
                   (hideMarks.visited && markOn(r.name,'visited')))){
      if(!offRank(r)) hidden.add(r.name);
      return false;
    }
    return true;
  });
  return {rows:rows, hiddenCount:hidden.size};
}
function boothLabel(value){
  const booth=String(value||'').trim();
  return !booth || /^[-–—]+$/.test(booth) ? '展位未提供' : '展位 '+booth;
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
  const text=mark==='applied'?'排除已投递':'排除已去';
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

/* 岗位/城市/薪资/来源口径的统一读取：页面只读现有 payload 与 COMPANIES，
   不写死任何示例企业、岗位、价格或日期。 */
function _f1(n){ return Number(n||0).toFixed(1); }
function _urlIsHttp(s){ return /^https?:\/\//i.test(String(s||'').trim()); }
function _hostOf(u){ try{ return new URL(String(u)).hostname.replace(/^www\./,''); }catch(err){ return ''; } }
function _platformOfUrl(u){
  const h=_hostOf(u);
  if(!h) return '';
  if(/zhaopin/.test(h)) return '智联招聘';
  if(/zhipin/.test(h)) return 'BOSS直聘';
  if(/51job/.test(h)) return '前程无忧';
  if(/liepin/.test(h)) return '猎聘';
  if(/58\.com/.test(h)) return '58同城';
  if(/kanzhun/.test(h)) return '看准网';
  return h;
}
function _zqPlatform(u){
  const h=_hostOf(u);
  if(/zhaopin/.test(h)) return '职Q';
  return _platformOfUrl(u)||'点评平台';
}
function _isPlatformUrl(u){
  const h=_hostOf(u);
  return /zhaopin|zhipin|51job|liepin|58\.com|kanzhun/.test(h);
}
function _companyOf(r){
  try{
    if(typeof COMPANIES!=='undefined' && COMPANIES && r && r.name){
      return COMPANIES.filter(function(x){return x.name===r.name;})[0]||null;
    }
  }catch(err){}
  return null;
}
function _cluesMatching(r, re){
  return ((r&&r.clues)||[]).filter(function(c){
    return c && re.test(String(c.field||'')) && String(c.value||'').trim();
  });
}
function _srcText(ev){
  const s=String((ev&&ev.source)||'').trim();
  if(!s) return '';
  if(_urlIsHttp(s)) return _hostOf(s);
  return s;
}
function _srcLink(url, label){
  if(!url) return '';
  return '<a class="src-link" href="'+e(url)+'" target="_blank" rel="noopener">'+e(label||'查看来源')+' ↗</a>';
}
function _clueLink(c){
  if(!c||!c.url) return '';
  return _srcLink(c.url,'出处');
}
function _hasClearUnit(txt){
  const s=String(txt||'');
  return /\d/.test(s) && /(元|万|[Kk]|[Ww]|薪|年|月)/.test(s);
}
function _jobCitiesFromReq(req){
  const s=String(req||'');
  let m=/(?:工作地点|工作地址|上班地点|工作城市)\s*[:：]?\s*([^；;|\n]+)/.exec(s);
  if(!m) return [];
  const seg=m[1].split(/(?:学历要求|专业要求|岗位职责|任职要求|薪资待遇|招聘人数|要求)/)[0];
  return seg.split(/[、,，\/]/).map(function(x){
    return String(x).replace(/[（(].*$/,'').replace(/^[\s：:]+|[\s。.]+$/g,'').trim();
  }).filter(function(x){
    return x && x.length<=12 && !/未知|若干|多地|见简章|面议|待定|全国|不限|等/.test(x);
  }).filter(function(x,i,a){return a.indexOf(x)===i;});
}
function _companyCities(r, co){
  let arr=[];
  const v=(r&&r.v42)||{};
  if(Array.isArray(v.work_cities) && v.work_cities.length) arr=v.work_cities.slice();
  if(!arr.length && co){
    if(Array.isArray(co.work_cities) && co.work_cities.length) arr=co.work_cities.slice();
    if(!arr.length){
      const c=((co.clues||[]).filter(function(x){return x&&x.field==='work_cities'&&String(x.value||'').trim();})[0]);
      if(c) arr=String(c.value).split(/[、,，\/]/);
    }
  }
  if(!arr.length){
    const c=_clue(r,['work_cities']);
    if(c) arr=String(c.value).split(/[、,，\/]/);
  }
  return arr.map(function(x){return String(x||'').trim();}).filter(Boolean)
    .filter(function(x,i,a){return a.indexOf(x)===i;});
}
function _jobCities(j, co, r){
  let arr=[];
  if(j){
    ['work_cities','cities'].forEach(function(k){
      if(!arr.length && Array.isArray(j[k])) arr=j[k].slice();
    });
    if(!arr.length) arr=_jobCitiesFromReq(j.requirements);
  }
  arr=arr.map(function(x){return String(x||'').trim();}).filter(Boolean);
  if(arr.length) return {cities:arr, level:'job'};
  const cc=_companyCities(r,co);
  return {cities:cc, level:cc.length?'company':'none'};
}
function _titleMatch(a,b){
  a=String(a||'').trim(); b=String(b||'').trim();
  if(!a||!b) return false;
  if(a===b) return true;
  return a.indexOf(b)>=0 || b.indexOf(a)>=0;
}
function _primaryJob(r, co){
  const cands=[];
  const add=function(t){ t=String(t||'').trim(); if(t&&cands.indexOf(t)<0) cands.push(t); };
  (r.hits||[]).forEach(add);
  (r.matched_jobs||[]).forEach(function(x){ add(typeof x==='string'?x:((x&&x.title)||'')); });
  (r.intent_matches||[]).forEach(function(m){ if(m&&m.job) add(m.job); });
  (r.job_titles||[]).forEach(function(t){ if(cands.length<6) add(t); });
  const jobs=(co&&co.jobs)||[];
  const baseOf=function(t){
    const m=String(t||'').trim().match(/^([^（(]+)/);
    return m?m[1].trim():String(t||'').trim();
  };
  const jobScore=function(j,t){
    const title=String(j.title||'').trim();
    let score=0;
    if(title===t) score+=2;
    if(/[（(]/.test(title)) score+=1;
    if(_degTokens(j.salary).length) score+=2;
    if(/\d/.test(String(j.salary||''))) score+=1;
    if(String(j.requirements||'').length>20) score+=1;
    return score;
  };
  for(let i=0;i<cands.length;i++){
    const t=cands[i], base=baseOf(t);
    let pool=jobs.filter(function(j){
      const title=String(j.title||'').trim();
      if(!title) return false;
      if(title===t) return true;
      if(base && title.indexOf(base+'（')===0) return true;
      return false;
    });
    if(!pool.length){
      pool=jobs.filter(function(x){ return _titleMatch(x.title,t); });
    }
    if(!pool.length) continue;
    let best=-1, picked=pool[0];
    pool.forEach(function(j){
      const sc=jobScore(j,t);
      if(sc>best){ best=sc; picked=j; }
    });
    return {title:String(picked.title||t).trim(), rec:picked};
  }
  return {title:cands[0]||'', rec:null};
}
function _normDeg(s){
  s=String(s||'');
  if(/博士/.test(s)) return '博士';
  if(/硕士|研究生/.test(s)) return '硕士';
  if(/本科/.test(s)) return '本科';
  if(/大专|专科/.test(s)) return '大专';
  return '';
}
function _degLevel(d){ return ({'博士':4,'硕士':3,'本科':2,'大专':1})[d]||0; }
function _degTokens(txt){
  const s=String(txt||''), out=[];
  const re=/博士|硕士|研究生|本科|大专|专科/g; let m;
  while((m=re.exec(s))){
    const d=_normDeg(m[0]);
    if(d && out.indexOf(d)<0) out.push(d);
  }
  return out;
}
function _studentDeg(P){
  return _normDeg((P&&(P.degree||(P.profile&&P.profile.degree)))||'');
}
function _applicableSegment(seg, studentDeg){
  const tokens=_degTokens(seg);
  if(!tokens.length) return {ok:true, text:seg, note:''};
  if(!studentDeg) return {ok:false, text:seg, note:'公告按学历分档；你的学历未填写，先不按某一档显示'};
  if(tokens.indexOf(studentDeg)>=0) return {ok:true, text:seg, note:'按你的学历 '+studentDeg+' 档'};
  if(/及以上|以上/.test(seg)){
    let min=99; tokens.forEach(function(d){ min=Math.min(min,_degLevel(d)); });
    if(min<99 && _degLevel(studentDeg)>=min) return {ok:true, text:seg, note:'按你的学历 '+studentDeg+' 适用'};
  }
  return {ok:false, text:seg, note:'公告列的是 '+tokens.join('/')+' 档，你填的是 '+studentDeg};
}
function _salaryDegree(entryText, studentDeg){
  let segs=String(entryText||'').split(/[；;\n]+/).map(function(x){return x.trim();}).filter(Boolean);
  if(segs.length===1 && _degTokens(segs[0]).length>1){
    const alt=segs[0].split(/[、,，]+/).map(function(x){return x.trim();}).filter(Boolean);
    if(alt.length>1 && alt.every(function(x){ return _degTokens(x).length>0; })) segs=alt;
  }
  if(!segs.length) return {ok:false, text:'', note:'未写薪资'};
  const results=segs.map(function(seg){ return _applicableSegment(seg, studentDeg); });
  const hit=results.filter(function(x){return x.ok;})[0];
  if(hit) return hit;
  const needs=results.filter(function(x){return /学历未填写/.test(x.note);})[0];
  return needs||results[0];
}
function _salaryEntries(r, co, P){
  const deg=_studentDeg(P);
  const pj=_primaryJob(r,co);
  const targetTitles=[];
  const addT=function(t){ t=String(t||'').trim(); if(t&&targetTitles.indexOf(t)<0) targetTitles.push(t); };
  addT(pj.title);
  (r.hits||[]).forEach(addT);
  (r.matched_jobs||[]).forEach(function(x){ addT(typeof x==='string'?x:((x&&x.title)||'')); });
  if(!targetTitles.length) (r.job_titles||[]).slice(0,3).forEach(addT);
  const isTarget=function(t){
    if(!targetTitles.length) return true;
    t=String(t||'').trim();
    if(!t) return false;
    return targetTitles.some(function(x){ return _titleMatch(t,x); });
  };
  const entries=[], seen={};
  const push=function(ent){
    if(!ent || !String(ent.raw||'').trim()) return;
    const key=String(ent.raw).replace(/\s+/g,'').slice(0,80)+'|'+String(ent.url||'')+'|'+String(ent.source||'');
    if(seen[key]) return; seen[key]=1;
    const app=ent.degreeFree ? {ok:true,text:ent.raw,note:''} : _salaryDegree(ent.raw, deg);
    ent.ok=app.ok; ent.applyText=app.text||ent.raw; ent.note=app.note||'';
    ent.clearUnit=_hasClearUnit(ent.applyText||ent.raw);
    entries.push(ent);
  };
  (publishedSalary[r.name]||[]).forEach(function(x){
    if(!isTarget(x.job||'')) return;
    const txt=fbAmount(x);
    push({kind:'published', raw:txt, job:String(x.job||''),
          source:'现场已核实 · '+(x.event_date||'')+' · 展位口述 · 学生转述',
          level:'现场已核实', url:'', priority:1, degreeFree:true});
  });
  const jobs=(co&&co.jobs)||[];
  let officialJobs=jobs.filter(function(j){
    return pj.title && String(j.title||'').trim()===pj.title;
  });
  if(!officialJobs.length && pj.rec) officialJobs=[pj.rec];
  if(!officialJobs.length){
    officialJobs=jobs.filter(function(j){
      return String(j.title||'').trim() && isTarget(j.title);
    });
  }
  officialJobs.forEach(function(j){
    const sal=String(j.salary||'').trim();
    if(!sal || !/\d/.test(sal)) return;
    const url=j.salary_source_url||j.source_url||'';
    const plat=_isPlatformUrl(url);
    push({kind:'job', raw:sal, job:String(j.title||''),
          source:(j.salary_source||(plat?'招聘平台在招岗（平台参考价）':'校招公告原文'))+(j.title?' · '+j.title:''),
          level:plat?'平台参考价':'招聘来源', url:url, priority:plat?4:2, isPlatform:plat});
  });
  (r.salary_jobs||[]).forEach(function(j){
    if(!j) return;
    const t=String(j.title||j.job||'').trim();
    const sal=String(j.salary||'').trim();
    if(!sal || !/\d/.test(sal)) return;
    if(pj.title && t && !_titleMatch(t,pj.title)) return;
    if(!pj.title && t && targetTitles.length && !isTarget(t)) return;
    const url=j.salary_source_url||j.url||j.source_url||'';
    push({kind:'online', raw:sal, job:t,
          source:(_platformOfUrl(url)||j.platform||j.source||'招聘平台')+'在招薪资（平台参考价，非校招官方口径）',
          level:'平台参考价', url:url, priority:4, isPlatform:true});
  });
  const clueFields=/学历定薪|逐岗薪资|岗位薪资|校招薪资|薪酬概况|^薪酬$|^薪资$|^工资$/;
  (r.clues||[]).forEach(function(c){
    if(!c || !clueFields.test(String(c.field||''))) return;
    const txt=String(c.value||'').trim();
    if(!txt || !/\d/.test(txt)) return;
    const field=String(c.field||'');
    if(/学历定薪/.test(field)){
      push({kind:'degree', raw:txt, job:'', source:'校招公告 · 学历定薪', level:'招聘来源', url:c.url||'', priority:3});
      return;
    }
    let segs=txt.split(/[；;\n]+/).map(function(x){return x.trim();}).filter(Boolean);
    if(pj.title){
      const pbase=String(pj.title).replace(/[（(].*$/, '').trim();
      const esc=function(x){ return String(x).replace(/[.*+?^${}()|[\]\\]/g,'\\$&'); };
      const segRe=pbase?new RegExp('(^|[；;、，,\\s|])'+esc(pbase)+'(?=[：:\\s|\\d])'):null;
      segs=segs.filter(function(seg){
        return seg.indexOf(pj.title)>=0 || (segRe && segRe.test(seg));
      });
    }
    if(!segs.length) return;
    segs.forEach(function(seg){
      push({kind:'clue', raw:seg, job:'', source:'网上资料 · '+field, level:'招聘来源', url:c.url||'', priority:5});
    });
  });
  entries.sort(function(a,b){ return (a.priority-b.priority) || (a.ok===b.ok?0:(a.ok?-1:1)); });
  return entries;
}
function _salaryInfo(r, co, P){
  const entries=_salaryEntries(r,co,P);
  const top=entries[0]||null;
  const degreeBlocked=!!(top && !top.ok && /学历未填写|你填的是/.test(top.note||''));
  const primary=degreeBlocked?null:entries.filter(function(x){ return x.ok && x.clearUnit; })[0];
  const applicable=degreeBlocked?null:entries.filter(function(x){ return x.ok; })[0];
  let text='', note='', src='', url='', level='';
  if(primary){
    text=primary.applyText||primary.raw; src=primary.source; url=primary.url;
    level=primary.level; note=primary.note||'';
  }else if(degreeBlocked){
    text='薪资待现场确认';
    note=top.note; src=top.source; url=top.url; level=top.level;
  }else if(applicable){
    text='薪资待现场确认';
    note='查到「'+short(applicable.raw,36)+'」，但没写清单位或学历口径，现场确认';
    src=applicable.source; url=applicable.url; level=applicable.level;
  }else if(entries.length){
    text='薪资待现场确认';
    const dnote=entries.map(function(x){return x.note;}).filter(Boolean)[0]||'公告薪资口径不适用于当前学历填写';
    note=dnote; src=entries[0].source; url=entries[0].url; level=entries[0].level;
  }else{
    text='薪资待现场确认'; note='公告与网上资料里还没查到明确数字'; level='待确认';
  }
  return {text:text, note:note, source:src, url:url, level:level, entries:entries, primary:primary||null};
}
function _benefitLabelText(c){
  const f=String(c.field||'');
  const v=String(c.value||'').trim();
  if(/^福利标签/.test(f)){
    const m=f.match(/[（(]([^）)]+)[）)]/);
    return {label:(m&&m[1])||'福利', text:v};
  }
  return {label:'福利', text:v};
}
/* 点评关键词计数和整段公司简介不是「作息」「培养与晋升」「福利」事实，不能当待遇线索展示。 */
function _clueIsCountOnly(field, value){
  const f=String(field||''), s=String(value||'').trim();
  if(/^口碑/.test(f)) return true;
  if(/员工评价中提及次数|职Q[^，。；]*(?:点评|评价)[^，。；]*提及/.test(s)) return true;
  return false;
}
function _clueIsIntroExcerpt(value){ return /^(?:公司|集团)?简介原文摘录/.test(String(value||'').trim()); }
function _isJunkClue(field, value){
  return _clueIsCountOnly(field, value) || _clueIsIntroExcerpt(value);
}
function _treatmentData(r){
  const clues=(r&&r.clues)||[];
  const norm=function(s){return String(s||'').replace(/\s+/g,'').replace(/[，,、；;。]/g,'|');};
  const seen={};
  const benefits=[];
  clues.forEach(function(c){
    const f=String((c&&c.field)||''), v=String((c&&c.value)||'').trim();
    if(!v || !c.url) return;
    if(!(/^福利$|^福利待遇$|^福利标签/.test(f))) return;
    if(_isJunkClue(f, v)) return;
    const item=_benefitLabelText(c);
    const key=norm(item.text);
    if(!key || seen[key]) return;
    seen[key]=1;
    benefits.push({label:item.label, text:v, url:c.url||'', field:f});
  });
  const grow=[], settle=[], schedule=[];
  clues.forEach(function(c){
    const f=String((c&&c.field)||''), v=String((c&&c.value)||'').trim();
    if(!v || !c.url) return;
    if(_isJunkClue(f, v)) return;
    if(/培养与晋升|带教培训|晋升调薪/.test(f)){
      const key='grow|'+norm(v);
      if(seen[key]) return; seen[key]=1;
      grow.push({field:f, text:v, url:c.url});
    }
    if(/住宿与通勤|落户与补贴|餐补房补交通/.test(f)){
      const key='settle|'+norm(v);
      if(seen[key]) return; seen[key]=1;
      settle.push({field:f, text:v, url:c.url});
    }
    if(/工作强度|加班|双休作息/.test(f)
       || (/^福利$|^福利待遇$/.test(f) && /双休|不加班|大小周|八小时|965|995|倒班|轮班|加班/.test(v))){
      const key='sched|'+norm(v);
      if(seen[key]) return; seen[key]=1;
      schedule.push({field:f, text:v, url:c.url});
    }
  });
  return {benefits:benefits, grow:grow, settle:settle, schedule:schedule};
}
function _firstQuestionForTopic(r, P, topic){
  const qs=questionList(r,P);
  const hit=qs.filter(function(x){ return x.topic===topic; })[0];
  return hit?hit.text:'';
}

/* 口径：综合评分照实显示，点评总条数不是某项好评人数；好评摘要只摘录原句里
   可核实的正面片段，保留“部分/少数”等范围词，含否定、转折或含混的片段一律不收。
   没有可复算的主题统计，统一写“有员工提到”，不写“主要集中/普遍”。 */
const _GOOD_VAGUE=/^(?:[\u4e00-\u9fff]{0,6})?(?:头部|大厂|大平台|平台大|大厂平台)$/;
const _GOOD_SCOPE=/(?:部分|少数|个别|有的|一些|多数|某些|某[\u4e00-\u9fff]{1,4}|本地|海外|驻外|行业内)/;
const _GOOD_NEG=/差评|中评|较差|偏低|低下|低廉|差(?!距|旅|补|额)|晋升难|涨薪难|发展难|提升难|难晋升|困难|很难|太难|机会少|福利少|奖金少|加薪少|涨薪少|休息少|假期少|底薪低|工资低|薪资低|待遇低|薪酬低|收入低|水平低|低薪|混乱|管理乱|压抑|僵化|军事化|歧视|排挤|拉帮|裙带|靠关系|拖欠|降薪|停滞|有限|分化|两极|负面|严重|拖沓|偏远|常年在外|末尾淘汰|流动性大|加班多|加班长|加班文化|加班严重|无偿加班|无薪|无补偿|压力大|强度大|工作量大|倒班重|强制倒班|靠提成|差异|苛刻|紧张|疲惫/;
const _GOOD_POS=/好|不错|优厚|优秀|较优|较好|优|完善|齐全|融洽|友好|简单|轻松|活跃|年轻|人性化|合理|及时|准时|稳定|高于|中上|丰富|免费|包吃住|包住|双休|五险一金|公积金|补贴|加班费|调休|弹性|干净|整洁|锻炼|学东西|积累|经验|带教|导师|培训|晋升|福利|待遇|氛围|发薪|机会|空间|规范|正规|透明|足额|按时/;
function _goodSummaryFromReview(raw){
  let text=String(raw||'').trim();
  if(!text) return '';
  const tagM=text.match(/（[^（）]*）\s*$/);
  if(tagM) text=text.slice(0,tagM.index).trim();
  if(!text) return '';
  const picked=[];
  const sentences=text.split(/[；;。]+/);
  for(let si=0;si<sentences.length && picked.length<2;si++){
    const sides=sentences[si].split(/(?=但是|但|不过|然而|可是|只是|却)/);
    for(let pi=0;pi<sides.length && picked.length<2;pi++){
      const clauses=sides[pi].split(/[，,、]+/).map(function(x){return x.trim();}).filter(Boolean);
      let scope='';
      let sideHasScoped=false;
      const sideStart=picked.length;
      for(let ci=0;ci<clauses.length && picked.length<2;ci++){
        const c=clauses[ci];
        const sm=c.match(_GOOD_SCOPE);
        if(sm) scope=sm[0];
        let t=String(c).replace(/^(?:但是|但|不过|然而|可是|只是|却)\s*/,'').trim();
        if(!t || t.length>50) continue;
        if(_GOOD_VAGUE.test(t)) continue;
        if(/评价分化|两极分化|分化明显|仅供参考|因人而异/.test(t)) continue;
        const probe=t.replace(/不错/g,'良好');
        if(/[不没无未]/.test(probe) || _GOOD_NEG.test(probe)) continue;
        if(!_GOOD_POS.test(t)) continue;
        let hasScope=!!(t.match(_GOOD_SCOPE));
        if(!hasScope && scope && !sideHasScoped && picked.length===sideStart){
          t=scope+t; hasScope=true;
        }
        if(hasScope) sideHasScoped=true;
        if(picked.some(function(x){return x.text===t;})) continue;
        picked.push({text:t, scope:hasScope});
      }
    }
  }
  if(!picked.length) return '';
  return '有员工提到，'+picked.map(function(x){return x.text;}).join('，')+'。';
}

/* 口碑：保留原文限定词与分歧，不把员工体验裁成全公司好评；
   有评分就展示分母、样本量与平台，并给原文出处。 */
function _zqInfo(r){
  const cs=(r&&r.clues)||[];
  const s=cs.filter(function(c){return c&&c.field==='职Q综合评分';})[0];
  if(!s) return null;
  const val=String(s.value||'').trim(), url=String(s.url||'').trim();
  const m=val.match(/([\d.]+)\s*\/\s*5[（(]\s*(\d+)\s*条点评/);
  if(!m) return null;
  return {score:m[1], count:m[2], url:_urlIsHttp(url)?url:''};
}
function _reviewMentions(r){
  const map={};
  ((r&&r.clues)||[]).forEach(function(c){
    if(!c||!/^口碑·/.test(String(c.field||''))) return;
    const val=String(c.value||'');
    const m=val.match(/[：:]([^：:]*)$/);
    if(!m) return;
    m[1].split(/[\/、·,，]+/).forEach(function(seg){
      const mm=seg.match(/^\s*([^\d\s]+?)\s*(\d+)\s*(?:次)?\s*$/);
      if(!mm) return;
      const k=mm[1], n=Number(mm[2]);
      if(k && n>0 && (!map[k]||map[k]<n)) map[k]=n;
    });
  });
  const keys=Object.keys(map);
  if(!keys.length) return '';
  const prio=['加班','培训','晋升','调休','双休','工资','薪资','五险一金'];
  const picked=[];
  prio.forEach(function(k){ if(map[k]&&picked.length<3) picked.push(k); });
  keys.sort(function(a,b){ return map[b]-map[a]; }).forEach(function(k){
    if(picked.length<3 && picked.indexOf(k)<0) picked.push(k);
  });
  return picked.map(function(k){ return k+' '+map[k]+' 次'; }).join(' · ');
}
/* 每句只强调一到两个关键词：优先岗位名，其次场地/待遇/发展类实词。 */
const _Q_KW_RE=/(应届生|独立负责[^，。？?、]{0,4}|工艺放大|路线开发|夜班|调休|加班费|加班|双休|大小周|倒班|税前|税后|年薪|月薪|薪资|工资|晋升|调薪|培训|导师|带教|试用期|转正|五险一金|公积金|住宿|宿舍|补贴|年终奖|绩效|面试|名额|工作地[点]?|城市|地点)/g;
function _markQuestion(text, r){
  const raw=String(text||'');
  if(!raw) return '';
  const spans=[];
  const addSpan=function(st,en){
    if(en>st && !spans.some(function(x){return st<x[1]&&en>x[0];})) spans.push([st,en]);
  };
  const names=[];
  ((r&&r.hits)||[]).concat((r&&r.matched_jobs)||[]).forEach(function(h){
    const t=String(h&&h.title?h.title:h||'').replace(/[（(].*?[）)]/g,'').trim();
    if(t.length>=2 && names.indexOf(t)<0) names.push(t);
  });
  names.sort(function(a,b){ return b.length-a.length; }).forEach(function(nm){
    let from=0;
    while(spans.length<2){
      const i=raw.indexOf(nm, from);
      if(i<0) break;
      addSpan(i, i+nm.length);
      from=i+nm.length;
    }
  });
  if(spans.length<2){
    _Q_KW_RE.lastIndex=0;
    let m;
    while(spans.length<2 && (m=_Q_KW_RE.exec(raw))!==null){
      addSpan(m.index, m.index+m[0].length);
    }
  }
  if(!spans.length) return e(raw);
  spans.sort(function(a,b){ return a[0]-b[0]; });
  let out='', pos=0;
  spans.forEach(function(sp){
    out+=e(raw.slice(pos, sp[0]))+'<mark>'+e(raw.slice(sp[0], sp[1]))+'</mark>';
    pos=sp[1];
  });
  return out+e(raw.slice(pos));
}
/* 员工口碑 · 点评摘要（有来源的简短反馈；观点来源/统计说明放折叠） */
function goodHTML(r){
  const zq=_zqInfo(r);
  const cs=(r&&r.clues)||[];
  const v=cs.filter(function(c){return c&&c.field==='员工口碑好评差评';})[0];
  const summary=v?_goodSummaryFromReview(v.value):'';
  const mentions=_reviewMentions(r);
  if(!summary && !mentions && !zq) return '';
  const vUrl=v?String(v.url||'').trim():'';
  const srcUrl=_urlIsHttp(vUrl)?vUrl:(zq&&zq.url?zq.url:'');
  const foot='<details class="more review-src"><summary>职Q来源与统计说明</summary>'
    + (zq?'<div class="rv-line">职Q综合评分 <b>'+e(zq.score)+'/5</b> · '+e(zq.count)+' 条点评'
        + (zq.url?' '+_srcLink(zq.url,'职Q点评'):'')+'</div>':'')
    + (mentions?'<div class="rv-line">点评提及为员工评价中的词频，只表示提及次数，不代表好评或差评。</div>':'')
    + (srcUrl && !(zq&&zq.url)?'<div class="rv-line">'+_srcLink(srcUrl,'职Q点评')+'</div>':'')
    + '</details>';
  return '<section class="paper d-card review-card" id="sec-review">'
    + '<div class="card-head"><span class="eyebrow">员工口碑 · 点评摘要</span></div>'
    + (summary
        ? '<div class="review-sum"><p>'+e(summary)+'</p></div>'
        : '<div class="review-sum"><p class="fine">'+(zq||mentions?'暂无文字点评摘要，请看下方职Q评分与提及次数。':'暂无可核对的点评，现场可以直接问。')+'</p></div>')
    + (mentions?'<div class="review-mentions">点评提及　'+e(mentions)+'</div>':'')
    + foot
    + '</section>';
}
function coreBlockHTML(r, P){
  const pri = fieldPriorities(P);
  const chips = Object.keys(FIELD_LABEL).map(function(k){
    const on = pri.indexOf(k) >= 0;
    return '<button type="button" class="fchip' + (on ? ' on' : '') + '" data-focus-toggle="' + k
      + '" aria-pressed="' + on + '">' + FIELD_LABEL[k] + '</button>';
  }).join('');
  const co=_companyOf(r);
  const pj=_primaryJob(r,co);
  const td=_treatmentData(r);
  const qSalary=_firstQuestionForTopic(r,P,'salary');
  const qSchedule=_firstQuestionForTopic(r,P,'schedule');

  const clueRow=function(label, text, url){
    return '<div class="pay-row"><b>'+e(label)+'</b><span>'+e(short(text,110))+'</span>'
      + (url?_srcLink(url,'出处'):'')+'</div>';
  };
  const seenText={};
  const takeUniq=function(list){
    return list.filter(function(x){
      const k=String(x.text||x.value||'').replace(/\s+/g,'').slice(0,70);
      if(!k || seenText[k]) return false; seenText[k]=1; return true;
    });
  };
  const growItems=takeUniq(td.grow.concat(td.benefits.filter(function(b){
    return /带教|培训|导师|晋升|调薪/.test(b.text) && !/^带教培训$/.test(b.label);
  })).map(function(x){ return {text:x.text||x.value, url:x.url, field:x.field||'培养与晋升'}; }));
  let trainHtml='';
  if(growItems.length){
    /* 带教/培训 与 晋升/调薪 原样分开列；「暂无晋升制度」绝不改写成「晋升差」。 */
    trainHtml=growItems.map(function(x){ return clueRow(x.field, x.text, x.url); }).join('');
  }else{
    /* 没有培养/晋升原文时只在问句里出现，不硬造“暂无晋升制度”。 */
    trainHtml='';
  }
  const settleItems=takeUniq(td.settle.map(function(x){ return {text:x.text, url:x.url, field:x.field}; }));
  let settleHtml=settleItems.map(function(x){ return clueRow(x.field, x.text, x.url); }).join('');
  const schedItems=takeUniq(td.schedule.map(function(x){ return {text:x.text, url:x.url, field:x.field}; }));
  let schedHtml='';
  if(schedItems.length){
    schedHtml=schedItems.map(function(x){ return clueRow(/^福利$|^福利待遇$/.test(x.field)?'作息线索':'作息', x.text, x.url); }).join('');
  }else if(qSchedule){
    schedHtml='<div class="pay-row"><b>作息</b><span>'+e(qSchedule)+'</span><i class="pay-ask">现场问</i></div>';
  }

  /* 福利：只恢复带出处、并与其它行不重复的条目；福利标签不再整类屏蔽。 */
  const benItems=takeUniq(td.benefits.map(function(x){ return {text:x.text, url:x.url, label:x.label||'福利'}; }));
  const benHtml=benItems.length
    ? '<div class="pay-block pay-benefit"><div class="pay-label">福利与补贴</div>'
      + benItems.map(function(x){
          return '<div class="pay-row"><b>'+e(x.label||'福利')+'</b>'
            + '<span>'+e(String(x.text||''))+'</span>'+(x.url?_srcLink(x.url,'出处'):'')+'</div>';
        }).join('')
      + '</div>'
    : '';

  let payCore='<div class="core">'
    + '<div class="core-h"><b>这家给什么</b><span class="focus-chips">'+chips+'</span></div>'
    + (trainHtml?'<div class="pay-block"><div class="pay-label">带教、培养与晋升</div>'+trainHtml+'</div>':'')
    + (schedHtml?'<div class="pay-block"><div class="pay-label">作息</div>'+schedHtml+'</div>':'')
    + (settleHtml?'<div class="pay-block"><div class="pay-label">住宿、通勤与补贴</div>'+settleHtml+'</div>':'')
    + benHtml;

  const recs = (publishedSalary[r.name] || []);
  if(recs.length){
    payCore += '<div class="focus-recs"><div class="focus-sub">已审核的现场薪酬 · '+recs.length+' 条</div>'
      + recs.map(function(x){
          return '<div class="frec"><b>'+e(fbAmount(x))+'</b><span>'+e(fbScope(x))+'</span>'
            + '<i>'+e(x.event_date||'')+' · 展位口述 · 学生转述</i></div>';
        }).join('') + '</div>';
  }
  payCore += salaryFormHTML(r)
    + '<form class="fform" data-site-form hidden data-company="'+e(r.name)+'">'
    +   '<div class="frow"><label>现场原文<input name="raw_text" maxlength="200" '
    +     'placeholder="如：薪资 9000–11000、双休"></label>'
    +     '<label>照片<input name="photo" type="file" accept="image/*" capture="environment"></label></div>'
    +   '<div class="job-req" style="margin:2px 0 0">拍照前请避开人脸、电话和二维码，只记录企业公开信息。</div>'
    +   '<div class="frow fsub"><button type="submit">保存</button>'
    +     '<button type="button" data-site-close>取消</button></div>'
    + '</form>'
    + '</div>';
  return payCore;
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
    if(injected && !isMatchStart()) render();   // 数据变了才重绘；选场次页不重建下拉
    else if(injected && isMatchStart()) lastSig=JSON.stringify(getProfile());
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

const sitePhotos={};
function renderSitePhotos(key, form){
  const row=form?form.closest('.company-detail-row'):null;
  const strip=row?row.querySelector('[data-photo-strip]'):null;
  const arr=sitePhotos[key]||[];
  if(!strip) return;
  strip.hidden=!arr.length;
  strip.innerHTML=arr.map(function(p,i){
    const st=p.status==='uploading'?'上传中…':(p.status==='failed'?('未保存'+(p.error?'：'+p.error:'')):'已记录');
    return '<span class="ph-item'+(p.status==='failed'?' is-fail':'')+'"><img alt="现场记录" src="'+p.url+'"><i>'+e(st)+'</i>'
      +(p.status==='failed'?'<button type="button" data-site-retry="'+i+'">重试</button>':'')+'</span>';
  }).join('')+(arr.length?'<span class="ph-count">已拍 '+arr.length+' 张</span>':'');
}
function siteUpload(form, key, file, rec){
  rec.file=file;
  rec.status='uploading';
  renderSitePhotos(key, form);
  const fd=new FormData();
  fd.append('photo', file);
  fd.append('company', key);
  fd.append('event_id',(typeof fairEventId==='function'?fairEventId():'')||'');
  fetch('/api/fair/site-record',{method:'POST',body:fd})
   .then(function(res){
     return res.json().catch(function(){
       return {ok:false,error:'HTTP '+res.status};
     }).then(function(j){ return {ok:res.ok,j:j}; });
   })
   .then(function(r){
     if(!r.ok||!r.j||!r.j.ok){
       rec.status='failed'; rec.error=(r.j&&r.j.error)||'保存失败';
       siteMsg(form,'未保存，照片已保留，可点重试。');
     }else{
       rec.status='done'; rec.error='';
       siteMsg(form,'已记录，赛后审核。');
     }
     renderSitePhotos(key, form);
   })
   .catch(function(){
     rec.status='failed'; rec.error='网络不通';
     siteMsg(form,'网络不通，照片已保留，可点重试。');
     renderSitePhotos(key, form);
   });
}
function siteSubmit(form){
  if(form.__siteBusy) return;
  const fd=new FormData(form);
  const photo=fd.get('photo');
  const txt=String(fd.get('raw_text')||'').trim();
  if((!photo||!photo.size)&&!txt){
    siteMsg(form,'请拍一张照片或写一句原文。'); return;
  }
  fd.append('company',form.getAttribute('data-company')||'');
  fd.append('event_id',(typeof fairEventId==='function'?fairEventId():'')||'');
  const btn=form.querySelector('button[type=submit]');
  form.__siteBusy=1;
  if(btn) btn.disabled=true;
  siteMsg(form,'保存中…');
  fetch('/api/fair/site-record',{method:'POST',body:fd})
   .then(function(res){
     return res.json().catch(function(){
       return {ok:false,error:'保存失败（HTTP '+res.status+'），未保存。'};
     }).then(function(j){ return {ok:res.ok,j:j}; });
   })
   .then(function(r){
     delete form.__siteBusy;
     if(btn) btn.disabled=false;
     if(!r.ok||!r.j||!r.j.ok){ siteMsg(form,(r.j&&r.j.error)||'保存失败，未保存。'); return; }
     form.reset(); form.hidden=true;
     siteMsg(form,'已记录，赛后审核。');
   })
   .catch(function(){
     delete form.__siteBusy;
     if(btn) btn.disabled=false;
     siteMsg(form,'网络不通，未保存。');
   });
}

function bindFieldUI(){
  if(window.__fieldUI) return;
  window.__fieldUI=1;
  document.addEventListener('click',function(ev){
    const el=ev.target&&ev.target.closest?ev.target.closest('[data-focus-toggle],[data-fb-open],[data-fb-close],[data-site-open],[data-site-close],[data-site-cam],[data-site-alb],[data-site-retry]'):null;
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
    if(el.hasAttribute('data-site-cam')||el.hasAttribute('data-site-alb')){
      const row=el.closest('.company-detail-row');
      const form=row&&row.querySelector('[data-site-form]');
      if(!form) return;
      const cam=el.hasAttribute('data-site-cam');
      const inp=form.querySelector('[data-site-input="'+(cam?'cam':'alb')+'"]');
      if(inp){ inp.value=''; inp.click(); }
      return;
    }
    if(el.hasAttribute('data-site-retry')){
      const row=el.closest('.company-detail-row');
      const form=row&&row.querySelector('[data-site-form]');
      const key=form&&form.getAttribute('data-company');
      const i=Number(el.getAttribute('data-site-retry'));
      const rec=key&&(sitePhotos[key]||[])[i];
      if(form&&rec&&rec.file) siteUpload(form,key,rec.file,rec);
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
  document.addEventListener('change',function(ev){
    const inp=ev.target;
    if(!inp||!inp.getAttribute||!inp.getAttribute('data-site-input')) return;
    const form=inp.closest('[data-site-form]');
    const key=form?form.getAttribute('data-company'):'';
    const file=inp.files&&inp.files[0];
    if(!form||!key||!file) return;
    const arr=sitePhotos[key]||(sitePhotos[key]=[]);
    const rec={url:URL.createObjectURL(file), status:'uploading', error:''};
    arr.push(rec);
    inp.value='';
    siteUpload(form,key,file,rec);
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
  const _localFp=(a.field_priorities&&Array.isArray(a.field_priorities))
    ? a.field_priorities : (D.profile.field_priorities||[]);
  return {
    major:id.major||D.profile.major||'管理科学与工程',
    degree:id.degree||(p&&p.degree)||D.profile.degree||'',
    grade:id.grade||(p&&p.grade)||D.profile.grade||'',
    experiences:id.experiences||(p&&p.experiences)||D.profile.experiences||[],
    profile:D.profile||{},
    values:(a.values&&typeof a.values==='object')?a.values:(D.profile.values||{}),
    tri_weights:a.tri_weights||D.profile.tri_weights||{},
    home_selected:(a.home_selected!=null)?!!a.home_selected:!!D.profile.home_selected,
    region_explicit:p?!!String(a.region||'').trim():!!D.profile.region_explicit,
    intended_jobs:(a.intended_jobs&&a.intended_jobs.length)?a.intended_jobs:(D.profile.intended_jobs||[]),
    /* 2026-11-29：去掉 ||'南京' 兜底。后端 profile_from 已改空就是空，前端若还在这里
       补「南京」，换画像请求体（下方 fair.home_city）会把空家乡送成南京，南京企业照样
       吃 +8，等于后端白改。空家乡就记 0，展示也如实留空。 */
    home_city:f.home_city||a.home_city||D.profile.home_city||'',
    region:a.region||D.profile.region||'',
    weights:w,
    field_priorities:_localFp,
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
        x.questions=(pv.questions||[]).slice();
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
    const _rosterOnly=!!r.roster_evidence;
    const _rosterJobs=(r.matched_jobs||[]).filter(Boolean);
    const _st=(_rosterOnly&&r.state==='hit')
      ? ('本场列有'+(_rosterJobs.length?'「'+_rosterJobs.join('、')+'」岗':'岗位'))
      : ({hit:'明确命中（有真实 JD）',inferred:'推断命中，待现场核实',miss:'无对口岗位'})[r.state];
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
     两种情况要发：① PREVIEW 为 null（新开页面第一次换画像——上午的守卫
     把 null 也拦了，预览永远没人发）；② 当前场次或画像已变，旧请求的
     返回由 _pstale 丢弃。同一指纹失败或结果为空时只等用户主动重试。 */
  if(_custom && COMPUTE_STATE==='idle' && (!PREVIEW || PREVIEW.tried!==_psig(P))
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
    if(_isJunkClue(c.field, c.value)) return false;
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
  /* 企业级 work_cities 只回答「这次在哪些城市招」，不能替岗位级
     「这个岗在徐州招吗 / 会被分到哪个城市」作答；岗位级城市是否已答由后端判断。 */
  if(kind==='城市') return false;
  return false;
}

/* ---------- 问句合并/排序/去重（列表首句与详情首句共用同一入口） ----------
   后端 fair_bridge._merge_questions 已经按主题合并并保留最多 3 条；前端展示层
   再做一次同规则稳定排序与去重，避免旧 payload / 多来源问句重复。
   规则与后端一致：硬门槛、方向与卡边问题前置；学生明确关注（薪资/作息）
   其次；城市与一般问题随后；职责/人数靠后；待核实 verify 最后。
   不依赖 q 文本反查类别，只用 q.kind / q.tag / q.infer 字段。 */
const _Q_TOPIC_BY_KIND={'岗位':'direction','行业':'direction','职责':'duty',
  '薪资':'salary','作息':'schedule','城市':'city','人数':'headcount',
  '学历':'degree','专业':'major','性质':'nature','阶段':'stage','证据':'evidence'};
const _Q_TOPIC_BY_TAG={'专业卡边':'major','经历卡边':'experience','经验卡边':'experience',
  '方向选择':'direction','岗位泛化':'duty','培养路径':'path','招聘量':'headcount',
  '用工形式':'employment'};
function _qTopicOf(q){
  q=q||{};
  if(q.infer) return 'direction';
  if(q.kind==='edge') return 'edge';
  if(q.kind==='verify') return 'verify';
  if(q.kind && _Q_TOPIC_BY_KIND[q.kind]) return _Q_TOPIC_BY_KIND[q.kind];
  if(q.tag && _Q_TOPIC_BY_TAG[q.tag]) return _Q_TOPIC_BY_TAG[q.tag];
  return String(q.kind||q.tag||'other');
}
function _qTierOf(q, fps){
  const topic=_qTopicOf(q), kind=String((q&&q.kind)||''), tag=String((q&&q.tag)||'');
  if(q && q.infer) return 0;
  if(topic==='edge' || /^(专业卡边|经历卡边|经验卡边|方向选择|用工形式)$/.test(tag)
     || kind==='专业' || kind==='学历') return 0;
  if((topic==='salary' && fps.indexOf('salary')>=0)
     || (topic==='schedule' && fps.indexOf('schedule')>=0)) return 1;
  if(topic==='verify') return 9;
  if(topic==='duty' || topic==='headcount' || tag==='招聘量') return 3;
  return 2;
}
function _qLabelOf(q){
  const topic=_qTopicOf(q), kind=String((q&&q.kind)||''), tag=String((q&&q.tag)||'');
  if(q && q.infer) return '推断';
  if(topic==='edge') return '有限对口';
  if(topic==='verify') return '核实';
  if(topic==='salary') return '薪资';
  if(topic==='schedule') return '作息';
  if(topic==='city') return '工作地点';
  if(topic==='duty') return '工作内容';
  if(topic==='headcount') return '招聘名额';
  if(topic==='major'||kind==='专业') return '专业要求';
  if(topic==='degree'||kind==='学历') return '学历要求';
  if(topic==='experience') return '经历要求';
  if(topic==='direction') return '岗位方向';
  if(topic==='nature') return '企业性质';
  if(topic==='stage') return '招聘阶段';
  if(topic==='evidence') return '招聘证据';
  if(topic==='path') return '培养路径';
  if(topic==='employment') return '用工形式';
  if(topic==='advice'||tag) return '交流建议';
  return '待确认';
}
function _qNormText(q){
  const s=typeof q==='string'?q:String((q&&(q.q||q.text))||'');
  return s.replace(/[\s，。、；：！？「」『』（）()"'“”‘’]+/g,'');
}
/* 推断命中的现场问，后端会把推断理由和问句拼在一起；展示只保留问句本身。 */
function _inferAskOnly(text){
  const s=String(text||'').trim();
  const m=s.match(/(?:现场问一句|若还想确认[，,]?\s*可问|可问)[：:]\s*([\s\S]+)$/);
  if(!m) return s;
  const out=m[1].trim().replace(/[）)]\s*$/,'').trim();
  return out||s;
}
/* 自动生成的问题只做展示层顺句：去掉社招提问，改掉生硬模板句，不参与评分。 */
function _polishQuestionText(r, text){
  let t=String(text||'').trim();
  if(!t) return '';
  if(/社招/.test(t)) return '';
  if(/我是应届|走校招通道/.test(t)) return '请问这个岗位接受应届生投递吗？';
  t=t.replace(/\s+/g,' ').replace(/([\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])/g,'$1');
  if(/^问一句[：:]/.test(t)) t=t.replace(/^问一句[：:]\s*/,'请问');
  t=t.replace(/你是化学([；，])/g,'我是化学专业$1');
  if(/公告里\s*\d*\s*个岗都没写双休|都没写双休/.test(t)){
    return '公告没有写明作息安排，请问这个岗位是双休还是大小周？'
      +(/加班费/.test(t)?'加班费怎么算？':'周末需要加班吗？');
  }
  const cn=String((r&&r.name)||'').trim();
  if(cn && t.indexOf('请问')===0 && t.indexOf(cn)>=0){
    t=t.replace(cn,'').replace(/^请问\s*的?\s*/,'请问').replace(/\s+/g,' ').trim();
    if(/^请问工作地点/.test(t)) t=t.replace(/^请问/,'请问这个岗位的');
  }
  t=t.replace(/([；，。])\s*问(?![一问])/g,'$1请问');
  t=t.replace(/\s+([？?！!，。；：])/g,'$1');
  if(/吗$/.test(t)) t+='？';
  return t.trim();
}
function questionList(r,P){
  const fps=(function(){
    try{ return fieldPriorities(P||{}); }catch(err){ return []; }
  })();
  const raw=((r&&r.questions)||[]).filter(function(q){
    if(!q||typeof q!=='object'||!String(q.q||'').trim()) return false;
    if(!q.infer && q.kind!=='verify' && q.kind!=='edge' && q.kind!=='advice'){
      if(_gapCovered(r,q.kind||'')) return false;
    }
    return true;
  });
  const indexed=raw.map(function(q,i){
    return {q:q,i:i,tier:_qTierOf(q,fps),topic:_qTopicOf(q),pri:Number(q.priority)||0};
  });
  indexed.sort(function(a,b){
    return (a.tier-b.tier)||(b.pri-a.pri)||(a.i-b.i);
  });
  const seenTopic={}, seenText={}, out=[];
  indexed.forEach(function(x){
    const qt=x.q;
    const rawText=qt.infer?(_inferAskOnly(String(qt.q||'').trim())||String(qt.q||'').trim()):String(qt.q||'').trim();
    const text=_polishQuestionText(r,rawText);
    const norm=_qNormText(text);
    if(!norm) return;
    if(x.topic==='verify'){
      if(seenText[norm]) return;
    }else{
      if(seenTopic[x.topic]||seenText[norm]) return;
    }
    seenTopic[x.topic]=1; seenText[norm]=1;
    out.push({text:text,kind:String(qt.kind||''),tag:String(qt.tag||''),infer:!!qt.infer,
              topic:x.topic,tier:x.tier,priority:x.pri,why:String(qt.why||''),
              label:_qLabelOf(qt),raw:qt});
  });
  return out;
}
function _qTopicKey(t){
  const k=String(t||'').trim();
  const alias={'薪资':'salary','薪酬':'salary','薪资口径':'salary','作息':'schedule',
    '作息与加班':'schedule','加班':'schedule','培养与晋升':'path','晋升':'path',
    '福利与补贴':'benefits','招聘流程':'process','经营与 HC':'headcount',
    '稳定与试用':'probation','城市':'city','工作地点':'city','工作内容':'duty',
    '招聘名额':'headcount'};
  return alias[k]||k||'other';
}
/* 列表首问与详情首问共用这一份「现场问」清单：后端合并后的 questions 在前，
   职Q口碑转问、已查到线索的追问、上场面谈、大类岗确认依次补入，同主题/同文去重。
   只展示，不参与评分、权重、企业顺序与命中集合。 */
function questionItems(r,P){
  const out=[], seenTopic={}, seenText={};
  const push=function(it){
    const text=_polishQuestionText(r, String(it.text||''));
    const topic=_qTopicKey(it.topic);
    const norm=_qNormText(text);
    if(!norm) return;
    if(topic!=='verify' && seenTopic[topic]) return;
    if(seenText[norm]) return;
    seenTopic[topic]=1; seenText[norm]=1;
    out.push(Object.assign({}, it, {topic:topic, text:text}));
  };
  questionList(r,P).forEach(function(q){
    let kind='缺口', label='缺口·'+(q.kind||'信息'), color='#c0392b', sub='证据不足';
    if(q.infer){ kind='推断'; label='推断'; color='#b7791f'; sub='非招聘公告'; }
    else if(q.kind==='edge'){ kind='有限'; label='有限对口'; color='#B24A33'; sub='行业不同线'; }
    else if(q.kind==='advice'){ kind='建议'; label='交流建议'; color='#17293B'; sub=q.tag||'按画像'; }
    else if(q.kind==='verify'){ kind='核实'; label='核实'; color='#185FA5'; sub='待核实'; }
    else if(q.label){ label=q.label; }
    push({kind:kind, label:label, color:color, text:q.text,
          topic:q.topic, tag:q.tag, infer:q.infer, sub:sub, why:q.why||'', src:''});
  });
  zqQuestions(r).forEach(function(z){
    push({kind:'可问', label:'现场可问', color:'#0F6E56', text:z.q,
          topic:_qTopicKey(z.topic), sub:'', why:'', src:z.url||''});
  });
  followUps(r).forEach(function(f){
    push({kind:'追问', label:'追问·'+f.topic, color:'#0F6E56', text:f.q,
          topic:_qTopicKey(f.topic), sub:'已查到线索', why:f.field||'', src:''});
  });
  const _hq=historyQuestion(r,P);
  if(_hq){
    push({kind:'历史', label:'上场面谈', color:'#0F6E56', text:_hq.q,
          topic:'history', sub:_hq.src||'', why:'', src:''});
  }
  (r.ask_jobs||[]).forEach(function(a){
    push({kind:'大类', label:'大类岗', color:'#6b5b95',
          text:'问一句：「'+a.job+'」是这个方向吗', topic:'direction',
          sub:'名字不带方向', why:a.why||'', src:''});
  });
  if(out.length<3){
    (r.gaps||[]).forEach(function(g){
      if(out.length>=3 || !g || !g.question) return;
      push({kind:'缺口', label:'缺口·'+(g.kind||'信息'), color:'#c0392b', text:g.question,
            topic:_Q_TOPIC_BY_KIND[g.kind]||g.kind||'other',
            sub:'证据不足', why:g.why||'', src:''});
    });
  }
  return out;
}
function firstQuestion(r,P){
  const qs=questionItems(r,P);
  return qs.length?qs[0].text:'';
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
  const _hs=String(h.source||'').trim()
    || [h.event_date,h.event_name].filter(Boolean).join(' ');
  return {q:q, src:_hs?('来源：'+_hs):''};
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
function _partHasData(p){
  if(!p) return false;
  const txt=String(p.basis||'')+' '+String(p.name||'');
  return !/无[^，。；]*数据|无有效|无法计算|没有可用|未查到|暂无|未收录|缺[^，。；]*数据|未找到|不适用|无成长性|未填/.test(txt);
}
function _basisText(p){
  let b=String(p&&p.basis||'').trim();
  if(!b) return '';
  const map=[
    [/行业地位\s*national_leader/,'行业地位：全国级行业龙头'],
    [/行业地位\s*niche/,'行业地位：细分/区域级有榜单'],
    [/行业地位\s*china500/,'行业地位：中国500强'],
    [/行业地位\s*world500/,'行业地位：世界500强'],
    [/行业地位\s*global_leader/,'行业地位：全球级龙头'],
    [/成长性\s*rising_star/,'成长性：高速成长（有明确成长证据）'],
    [/成长性\s*note_only/,'成长性：仅有成长备注（弱证据）'],
    [/成长性\s*none/,'成长性：未查到'],
    [/\bnational_leader\b/g,'全国级行业龙头'],
    [/\bniche\b/g,'细分/区域级'],
    [/\bnote_only\b/g,'仅有成长备注（弱证据）'],
    [/\brising_star\b/g,'高速成长'],
    [/\bself_claim\b/g,'企业自述'],
    [/\bunknown\b/g,'未查到'],
    [/\bnone\b/g,'未查到']
  ];
  map.forEach(function(x){ b=b.replace(x[0],x[1]); });
  return b;
}
function _partState(p){
  const w=Number(p&&p.weight||0);
  const has=_partHasData(p);
  const basis=_basisText(p);
  if(!w) return {cls:'zero', tag:'权重 0', text:'权重 0，本次不计分', basis:basis};
  if(!has) return {cls:'miss', tag:'缺数据', text:'缺少评分数据，本次按 0 计', basis:basis};
  return {cls:'ok', tag:'计分',
          text:'权重 '+w+' × 档位 '+_pct(p)+'% = +'+_f1(p.contribution), basis:basis};
}
function _radarParts(parts){
  return (parts||[]).filter(function(p){ return p && p.name; });
}
function radarSVG(parts){
  var items=_radarParts(parts);
  if(items.length<3) return '';
  var W=360, H=266, cx=180, cy=133, R=91, n=items.length;
  var pt=function(i,r){
    var a=-Math.PI/2+i*2*Math.PI/n;
    return [cx+Math.cos(a)*r, cy+Math.sin(a)*r];
  };
  var poly=function(vals){
    return vals.map(function(v,i){
      var q=pt(i,R*Math.max(0,Math.min(100,v))/100);
      return q[0].toFixed(1)+','+q[1].toFixed(1);
    }).join(' ');
  };
  var rings=[25,50,75,100].map(function(r){
    return '<polygon points="'+poly(items.map(function(){return r;}))
      +'" fill="none" stroke="#dfe9e5" stroke-width="1"/>';
  }).join('');
  var spokes=items.map(function(p,i){
    var q=pt(i,R);
    return '<line x1="'+cx+'" y1="'+cy+'" x2="'+q[0].toFixed(1)
      +'" y2="'+q[1].toFixed(1)+'" stroke="#e7efec" stroke-width="1"/>';
  }).join('');
  var vals=items.map(_pct);
  var wts=items.map(function(p){ return Number(p.weight||0); });
  var dots=items.map(function(p,i){
    var q=pt(i,R*vals[i]/100);
    return '<circle cx="'+q[0].toFixed(1)+'" cy="'+q[1].toFixed(1)+'" r="2.3" fill="#007657"/>';
  }).join('');
  var labels=items.map(function(p,i){
    var q=pt(i,R+15);
    var anchor=q[0]>cx+6?'start':(q[0]<cx-6?'end':'middle');
    var nm=_dimName(p.name).replace(/^企业规模档$/,'企业规模');
    return '<text x="'+q[0].toFixed(1)+'" y="'+(q[1]+3).toFixed(1)+'" text-anchor="'
      +anchor+'" font-size="11.5" font-weight="500" fill="#526079">'+e(nm)+'</text>';
  }).join('');
  return '<svg width="'+W+'" height="'+H+'" viewBox="0 0 '+W+' '+H
    +'" role="img" aria-label="七维档位雷达图">'
    + rings + spokes
    + '<polygon points="'+poly(wts)+'" fill="none" stroke="#9b681f" stroke-width="1.2" stroke-dasharray="4 3"/>'
    + '<polygon points="'+poly(vals)+'" fill="rgba(0,136,95,.14)" stroke="#007657" stroke-width="1.6"/>'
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
  return '<b class="booth">'+e(boothLabel(r.booth))+'</b>'
    + dim('行业',r.industry,picked.industry)
    + dim('城市',short(r.city,12),picked.city)
    + dim('性质',r.nature,picked.nature)
    + dim('规模',r.scale_tier,picked.scale)
    + '<span>'+r.job_count+' 岗</span>';
}
function _rankTierText(t){
  const map={global_leader:'全球级龙头',world500:'世界500强',china500:'中国500强',
    province100:'省100强',national_leader:'全国级行业龙头',niche:'细分/区域级'};
  return map[String(t||'')]||'';
}
function _groupScopeText(gs){
  const s=String(gs||'');
  if(s==='group'||/集团/.test(s)) return '集团口径 · 非本主体';
  if(s==='本主体'||!s) return '本场招聘主体';
  return s;
}
function _rankHitsHTML(r){
  const hits=((r.v42||{}).rank_hits)||[];
  if(!hits.length) return '<div class="fine">没有可核对的榜单条目。</div>';
  return hits.map(function(h){
    const tier=_rankTierText(h.rank_tier);
    const rankTxt=String(h.rank==null?'':h.rank).trim();
    return '<div class="rank-hit">'
      + '<div class="rh-main"><b>'+e(h.list||'榜单')+'</b>'
      +   (h.year?' <span>'+e(h.year)+'</span>':'')
      +   (rankTxt?' <span>第 '+e(rankTxt)+' 名</span>':'')
      +   (!rankTxt?' <span>具体名次原文未列</span>':'')+'</div>'
      + '<div class="rh-meta">'+e(h.rank_dim==='industry'?'行业榜单':'综合规模榜单')
      +   (tier?' · '+e(tier):'')+' · '+e(_groupScopeText(h.group_scope))+'</div>'
      + (h.source_url?'<div class="rh-src">'+_srcLink(h.source_url,'榜单出处')+'</div>':'')
      + '</div>';
  }).join('');
}

function _opsEntity(field, value){
  const v=String(value||'');
  const m=v.match(/^([\u4e00-\u9fffA-Za-z0-9（）()·]{2,32}(?:有限公司|集团|股份|公司|厂|研究院|中心))[：:，,\s]/);
  if(m) return m[1];
  const all=(String(field||'')+' '+v).match(/([\u4e00-\u9fffA-Za-z0-9（）()·]{2,32}(?:有限公司|集团|股份|公司|厂))/);
  return all?all[1]:'原文未注明';
}
function _opsYear(text){
  const s=String(text||'');
  let m=s.match(/(20\d{2})\s*年/);
  if(m) return m[1]+' 年';
  m=s.match(/(20\d{2})\s*年?(?:上半年|Q[1-4]|上半年末)/i);
  if(m) return m[1]+' 年';
  m=s.match(/(20\d{2})[-/.]\d{1,2}/);
  if(m) return m[1]+' 年';
  return '年份未注明';
}
function _opsFactsHTML(r){
  const seen={}, items=[];
  ((r&&r.clues)||[]).forEach(function(c){
    const f=String((c&&c.field)||''), v=String((c&&c.value)||'').trim();
    if(!c.url||!v) return;
    if(!/经营健康度|经营效益|财务风险|修复预期|营收|净利|负债|现金流|回款|盈利能力|亏损|裁员信号|财务指标/.test(f)) return;
    const k=f+'|'+v.replace(/\s+/g,'').slice(0,60);
    if(seen[k]) return; seen[k]=1;
    items.push({field:f, value:v, url:c.url,
      entity:_opsEntity(f,v), year:_opsYear(f+' '+v)});
  });
  if(!items.length) return '';
  const neg=items.some(function(x){ return /负面|风险|预警|亏损|压力|回款|杠杆|偏负|承压|下滑|恶化/.test(x.field); });
  const pos=items.some(function(x){ return /正面|增长|改善|转正|修复|订单|盈利/.test(x.field); });
  const tone=neg&&pos?'mix':(neg?'risk':(pos?'good':'neutral'));
  const summary=neg&&pos?'经营面有增长或改善迹象，同时存在需要留意的风险项'
    :(neg?'公开资料显示存在经营或财务压力信号'
      :(pos?'公开资料显示经营状况偏正面':'公开经营资料偏中性'));
  return '<div class="ops-block"><div class="sub-h">经营状况</div>'
    + '<div class="ops-sum ops-sum-'+tone+'"><span>'+e(summary)+'</span></div>'
    + '<details class="more ops-more"><summary>查看原始数据与出处（'+items.length+' 条）</summary>'
    + '<div class="ops-list">'
    + items.slice(0,12).map(function(x){
        return '<div class="ops-item">'
          + '<div class="ops-main"><b>'+e(x.field)+'</b><span>'+e(short(x.value,180))+'</span></div>'
          + '<div class="ops-meta">实体：'+e(x.entity)+' · '+e(x.year)
          +   (x.url?' · '+_srcLink(x.url,'出处'):'')+'</div>'
          + '</div>';
      }).join('')
    + '</div></details></div>';
}
function _enterpriseHTML(r, co, P, cities, pj){
  const v=r.v42||{}, ev=r.evidence||{};
  const companyCities=_companyCities(r,co);
  const jobCityText=cities.level==='job'
    ? cities.cities.join('、')
    : (cities.level==='company'
        ? ('公告未逐岗写明；企业招聘城市：'+(cities.cities.join('、')||'未写明'))
        : '公告未写明');
  const facts=[];
  facts.push(['招聘涉及城市',jobCityText]);
  facts.push(['企业性质',r.nature||'未写明']);
  facts.push(['所属行业',(r.industry||'未写明')+(r.ind_name?' · '+r.ind_name:'')]);
  facts.push(['规模档',r.scale_tier||'未写明']);
  const _placeBits=[r.province,r.city].filter(Boolean).filter(function(x,i,arr){ return arr.indexOf(x)===i; });
  facts.push(['企业所在地',_placeBits.join(' · ')||'未写明']);
  facts.push(['企业招聘城市',companyCities.length?companyCities.join('、'):'未写明']);
  facts.push(['本次招聘主体',r.name]);
  facts.push(['资料时间',ev.date||'日期未注明']);
  const links=[], seenU={};
  const addLink=function(u,label){
    if(!u||!_urlIsHttp(u)||seenU[u]) return;
    seenU[u]=1; links.push({u:u,label:label});
  };
  addLink(ev.source,'招聘来源');
  if(v.work_cities_url) addLink(v.work_cities_url,'工作城市出处');
  if(v.nature_url) addLink(v.nature_url,'企业性质出处');
  if(v.industry_url) addLink(v.industry_url,'所属行业出处');
  if(v.scale_tier_url) addLink(v.scale_tier_url,'规模出处');
  if(v.growth_evidence_url) addLink(v.growth_evidence_url,'成长性依据');
  if(co&&co.field_urls){
    Object.keys(co.field_urls).forEach(function(k){ addLink(co.field_urls[k],'招聘资料'); });
  }
  const growthMap={rising_star:'高速成长（有明确成长证据）',note_only:'仅有成长备注（弱证据）',
    unknown:'未查到',none:'未查到'};
  const growth=growthMap[String(v.growth_tier||'')]||'';
  const originBits=[];
  if(v.industry_rank_label) originBits.push(['行业地位',v.industry_rank_label]);
  if(growth) originBits.push(['成长性',growth+(v.growth_note?'：'+short(v.growth_note,90):'')]);
  return '<section class="paper d-card" id="sec-ent">'
    + '<div class="card-head"><span class="eyebrow">企业画像</span></div>'
    + (v.segment?'<div class="seg-box"><div class="sub-h">主营业务</div><p>'+e(v.segment)+'</p>'
        +(v.segment_source_url&&_urlIsHttp(v.segment_source_url)?'<div class="mj-src">'+_srcLink(v.segment_source_url,'业务出处')+'</div>':'')+'</div>':'')
    + '<dl class="facts">' + facts.map(function(x){
        return '<div><dt>'+e(x[0])+'</dt><dd>'+e(x[1])+'</dd></div>';
      }).join('') + '</dl>'
    + (originBits.length?'<div class="kv-lines">'+originBits.map(function(x){
        return '<div class="kv-line"><b>'+e(x[0])+'</b><span>'+e(x[1])+'</span></div>';
      }).join('')+'</div>':'')
    + '<div class="sub-block"><div class="sub-h">榜单记录与归属</div>'
    +   _rankHitsHTML(r)
    + '</div>'
    + _opsFactsHTML(r)
    + '</section>';
}

function _matchDiffHTML(r, parts){
  const scored=(parts||[]).filter(function(p){ return p&&p.name&&Number(p.weight||0)>0; });
  const adv=scored.filter(function(p){ return Number(p.contribution||0)>0; })
    .sort(function(a,b){ return Number(b.contribution||0)-Number(a.contribution||0); }).slice(0,2);
  const gap=scored.filter(function(p){ return _partHasData(p) && Number(p.weight||0)-Number(p.contribution||0)>0.05; })
    .sort(function(a,b){ return (Number(b.weight||0)-Number(b.contribution||0))-(Number(a.weight||0)-Number(a.contribution||0)); }).slice(0,2);
  const miss=scored.filter(function(p){ return !_partHasData(p); });
  const gaps=((r&&r.gaps)||[]).slice(0,3);
  const gapRows=[], gapStats=[];
  gaps.forEach(function(g){
    if(g&&typeof g==='object'){
      const k=g.kind?String(g.kind):'';
      const t=String(g.why||g.text||g.question||'').trim();
      if(!t&&!k) return;
      if(k==='作息'||/公开\s*JD\s*中|出现\s*\d+\s*\/\s*\d+/.test(t)){
        gapRows.push('<div class="md-line"><b>'+e(k||'作息')+'</b><span>作息待确认</span></div>');
        if(t) gapStats.push((k?k+'：':'')+short(t,80));
        return;
      }
      gapRows.push('<div class="md-line">'+(k?'<b>'+e(k)+'</b>':'')+'<span>'+e(short(t,60))+'</span></div>');
      return;
    }
    const t=String(g==null?'':g).trim();
    if(t) gapRows.push('<div class="md-line"><span>'+e(short(t,60))+'</span></div>');
  });
  const gapStatsHtml=gapStats.length
    ? '<details class="more md-stats"><summary>统计依据</summary><div class="fine">'
      + gapStats.map(function(x){ return '<div>'+e(x)+'</div>'; }).join('')+'</div></details>'
    : '';
  const line=function(p){
    return '<div class="md-line"><b>'+e(_dimName(p.name))+'</b>'
      + '<span>'+e(_f1(p.contribution))+' / '+e(String(p.weight==null?'':p.weight))+'</span></div>';
  };
  return '<div class="match-diff">'
    + (adv.length?'<div class="md-block md-adv"><div class="md-h">匹配优势</div>'+adv.map(line).join('')+'</div>':'')
    + (gap.length?'<div class="md-block md-gap"><div class="md-h">主要差距</div>'+gap.map(line).join('')+'</div>':'')
    + ((miss.length||gapRows.length)?'<div class="md-block md-miss"><div class="md-h">信息不足</div>'
        + miss.map(function(p){ return '<div class="md-line"><b>'+e(_dimName(p.name))+'</b><span>缺少评分数据，本次按 0 计</span></div>'; }).join('')
        + gapRows.join('')
        + gapStatsHtml
        + '</div>':'')
    + '</div>';
}
// 只清理学生页摘要中的经验时长。保留同一字段里的学历、技术方向和毕业日期。
function _jobRequirementSummary(value){
  const raw=String(value||'').replace(/\s+/g,' ').trim();
  const duration=/(^|[^\d])(?:\d{1,2}|[一二三四五六七八九十]+)(\s*[-~～—至到]\s*(?:\d{1,2}|[一二三四五六七八九十]+))?\s*年(及以上|及以下|以上|以下|左右|起)?/g;
  return raw.split(/[；;]/).map(function(part){
    if(/^(?:职责[:：]\s*(?:未知|面议)$|工作地点[:：]|招聘阶段[:：])/.test(part.trim())) return '';
    const label=/^要求[:：]/.test(part.trim())?'要求：':'';
    const body=part.split(/[,，]/).map(function(field){
      const text=field.trim().replace(/^要求[:：]\s*/, '');
      return text.replace(duration,function(hit,prev,range,limit,index){
        const tail=text.slice(index+hit.length);
        const head=text.slice(0,index+prev.length).trim();
        const standalone=!tail && (!head || /(?:学历|本科|硕士|博士|大专|专科|高中|中专|经验[:：])$/.test(head));
        if(/^制/.test(tail)) return hit;
        if(!range && !limit && !standalone && !/^[^。；]{0,30}经验/.test(tail)) return hit;
        return prev;
      }).replace(/\s+/g,' ').trim()
        .replace(/^(?:工作经验|经验要求|经验年限)[:：]\s*/, '')
        .replace(/^(?:有|具备|具有|拥有)?(?:相关)?(?:工作)?经验(?:优先)?$/, '')
        .replace(/(本科|硕士|博士|大专|专科)(及以上)?(?:相关)?工作经验$/, '$1$2');
    }).filter(Boolean).join('，');
    return body?label+body:'';
  }).filter(Boolean).join('；').replace(/^要求[:：]/,'');
}
// 招聘表格转为纯文本后可能连入下一行。仅在本岗标题、学历和同企业下一岗位标题均明确时分行。
function _displayJobRecord(job, co){
  if(!job || !job.title || !job.requirements) return job;
  const raw=String(job.requirements).replace(/\s+/g,' ').trim();
  const title=String(job.title).trim();
  const start=raw.indexOf(title+' ');
  if(start<0) return job;
  const body=raw.slice(start+title.length).trim();
  if(!/^(?:博士|硕士|研究生|本科|大专|专科)/.test(body)) return job;
  let end=body.length;
  for(const other of ((co&&co.jobs)||[])){
    const name=String(other.title||'').trim();
    if(name.length<2 || name===title) continue;
    const n=(' '+body+' ').indexOf(' '+name+' ');
    if(n<=0 || n>=end) continue;
    const group=/\s+(?:研发|技术|职能|生产|销售|质量|营销|管理|制造|工程|运营)(?:类|岗)?$/.exec(body.slice(0,n).trimEnd());
    if(group) end=group.index;
  }
  if(end===body.length) return job;
  const section=body.slice(0,end).trim();
  const rec=Object.assign({},job,{requirements:section});
  const loc=section.match(/\s((?:浙江|江苏|山东|安徽|广东|福建|四川|河南|河北|湖北|湖南|江西|辽宁|陕西|云南|黑龙江|甘肃|吉林|贵州|海南|山西|青海|内蒙古|广西|新疆|西藏|宁夏)(?:省)?[\u4e00-\u9fa5]{2,5}|北京|上海|天津|重庆)$/);
  if(loc && !(job.work_cities||[]).length && !(job.cities||[]).length && !_jobCitiesFromReq(section).length) rec.work_cities=[loc[1]];
  return rec;
}
function _detailRecord(co,t){
  const list=(co&&co.jobs)||[];
  const job=list.find(x=>String(x.title||'').trim()===t)||list.find(x=>_titleMatch(x.title,t));
  return _displayJobRecord(job,co);
}
function _matchedJobsHTML(r){
  const jobs=[]; ((r.hits&&r.hits.length)?r.hits:(r.matched_jobs||[])).forEach(function(j){
    j=String(j&&j.title?j.title:j||'').trim(); if(j&&jobs.indexOf(j)<0) jobs.push(j);
  });
  if(!jobs.length) return '';
  const co=_companyOf(r);
  return '<section class="paper d-card" id="sec-matchjobs">'
    + '<div class="card-head"><span class="eyebrow">匹配岗位与关键要求 · '+jobs.length+'</span></div>'
    + jobs.slice(0,8).map(function(t){
        const j=_detailRecord(co,t);
        const edu=j?_eduOf(j.requirements):'';
        const where=_jobCities(j,co,r);
        const cities=where.level==='job'?where.cities:[];
        return '<div class="mj-row"><b>'+e(t)+'</b>'
          + (edu?'<span class="tag">学历 '+e(edu)+'</span>':'')
          + (cities.length?'<span class="tag">地点 '+e(cities.slice(0,3).join('、'))+'</span>':'')+'</div>';
      }).join('')
    + (jobs.length>8?'<div class="fine">另有 '+(jobs.length-8)+' 个匹配岗位，见匹配岗位卡。</div>':'')
    + '</section>';
}
function _scoringHTML(r, P, parts){
  parts=parts||[];
  const radarList=_radarParts(parts);
  const radar=radarList.length>=3
    ? '<div class="radar-box">'+radarSVG(parts)+'</div>'
      + '<div class="radar-legend"><span>企业档位（0–100）</span><span>个人权重（%）</span></div>'
    : '<div class="fine">评分维度数据不足，暂时画不出雷达图，请看下方分项表。</div>';
  const weighted=parts.filter(function(p){ return p&&p.name&&Number(p.weight||0)>0; })
    .sort(function(a,b){ return Number(b.weight||0)-Number(a.weight||0); });
  const table=weighted.length
    ? '<table class="tbl dim-table"><tr><th>维度</th><th>权重</th><th>档位</th><th>贡献</th></tr>'
      + weighted.map(function(p){
          return '<tr><td>'+e(_dimName(p.name))+'</td><td>'+e(String(p.weight==null?'':p.weight))+'%</td>'
            + '<td>'+_pct(p)+'</td><td>'+_f1(p.contribution)+'</td></tr>';
        }).join('')
      + '</table>'
    : '';
  const rows=parts.filter(function(p){ return p&&p.name; }).map(function(p){
    const st=_partState(p);
    return '<div class="score-row '+st.cls+'">'
      + '<div class="sr-head"><b>'+e(_dimName(p.name))+'</b>'
      +   '<span class="sr-contrib">+'+_f1(p.contribution)+'</span></div>'
      + '<div class="sr-calc">'+e(st.text)+' <span class="sr-tag">'+e(st.tag)+'</span></div>'
      + (st.basis?'<div class="sr-basis">'+e(st.basis)+'</div>':'')
      + '</div>';
  }).join('');
  const wSum=parts.reduce(function(n,p){ return n+Number(p.weight||0); },0);
  const basisFold='<details class="more d-fold"><summary>评分依据（各维度档位、算式与排序说明）</summary>'
    + '<div class="score-total"><div><span>排序分</span><b>'+e(String(r.score==null?'':r.score))+'</b></div></div>'
    + '<div class="score-rows">'+rows+'</div>'
    + '<table class="calc-table"><tr><th>维度</th><th>权重</th><th>档位</th><th>贡献</th></tr>'
    + parts.filter(function(p){return p&&p.name;}).map(function(p){
        return '<tr><td>'+e(_dimName(p.name))+'</td><td>'+e(String(p.weight==null?'':p.weight))+'</td>'
          + '<td>'+_pct(p)+'</td><td>+'+_f1(p.contribution)+'</td></tr>';
      }).join('')
    + '</table>'
    + '<div class="fine">权重合计 '+e(String(wSum))+'</div>'
    + (r.rank_reason?'<div class="fine">'+e(_flatParen(r.rank_reason))+'</div>':'')
    + '</details>';
  const basisCard='<section class="paper d-card" id="sec-score">'
    + '<div class="card-head"><span class="eyebrow">匹配分析</span>'+fitBadgeHTML(r)+'</div>'
    + '<div class="verdict-line">'+e(_verdictLine(r))+'</div>'
    + radar
    + table
    + _matchDiffHTML(r,parts)
    + '</section>';
  return basisCard + _matchedJobsHTML(r) + '<section class="paper d-card" id="sec-basis">'+basisFold+'</section>';
}

function detailPageHTML(r, position, total, prevT, nextT, P, infoHtml, pageOf){
  const ev=r.evidence||{}, parts=r.parts||[], v=r.v42||{};
  const co=_companyOf(r);
  const allJ=[];
  ((r.hits&&r.hits.length)?r.hits:(r.matched_jobs||[])).forEach(function(x){
    const t=String(x&&x.title?x.title:x||'').trim(); if(t&&allJ.indexOf(t)<0) allJ.push(t);
  });
  const pj=allJ.length?{title:allJ[0],rec:_detailRecord(co,allJ[0])}:_primaryJob(r,co);
  const cities=_jobCities(pj.rec,co,r);
  const items=questionItems(r,P);
  const directQ=items.slice(0,3), moreQ=items.slice(3);
  const allCities=cities.cities||[];
  const companyCities=_companyCities(r,co);
  const wanted=(P&&P.region_explicit&&String(P.region||'').trim())?String(P.region).trim():'';
  const backHref=reportHref();
  const metaBits=[r.industry,r.nature,r.scale_tier].filter(Boolean);
  const zq=_zqInfo(r);
  const ticket='<section class="pass">'
    + '<div class="pass-top"><div class="pass-co"><h1>'+e(r.name)+'</h1>'
    +   (metaBits.length?'<p class="pass-meta">'+e(metaBits.join(' · '))+'</p>':'')+'</div>'
    +   '<div class="pass-right"><button type="button" class="pass-score" data-company-tab-jump="score" aria-label="匹配分 '+e(String(r.score==null?'—':r.score))+'，查看匹配分析">匹配分 <b>'+e(String(r.score==null?'—':r.score))+'</b></button></div>'
    + '</div>'
    + (zq?'<div class="pass-zq">职Q <span aria-hidden="true">★</span> <b>'+e(zq.score)+'/5</b> · '+e(zq.count)+' 条点评</div>':'')
    + '</section>';
  const placeChips=function(list){
    return (list||[]).map(function(c){
      const on=!!(wanted&&c===wanted);
      return '<span class="place'+(on?' wanted':'')+'">'+e(c)+(on?' <em>你的意向</em>':'')+'</span>';
    }).join('');
  };
  const jobPlaces=cities.level==='job'?allCities:[];
  const sheetForJob=jobPlaces.length>1;
  const sheetPlaces=sheetForJob?jobPlaces:companyCities;
  const citySheet=sheetPlaces.length>1;
  const sheetTitle=sheetForJob?'该岗位工作地点':'企业招聘资料提及的城市';
  const sheetNote=sheetForJob?'来自本岗位招聘原文':'企业招聘范围，具体工作地点以各岗位为准。';
  const cityHtml=(jobPlaces.length===1?'<span class="tag">地点 '+e(jobPlaces[0])+'</span>':
      (!citySheet&&companyCities.length===1?'<span class="tag">企业招聘地 '+e(companyCities[0])+'</span>':''))
    +(citySheet?'<button type="button" class="city-more" data-city-open aria-haspopup="dialog">'
      +(sheetForJob?'岗位地点':'企业招聘地')+' · '+sheetPlaces.length+' 城 ›</button>':'');
  const sheetHtml=citySheet
    ? '<div class="dshade" data-city-close hidden></div>'
      + '<section class="dsheet" role="dialog" aria-modal="true" aria-labelledby="city-sheet-title" hidden>'
      + '<div class="dsheet-h"><h3 id="city-sheet-title">'+e(sheetTitle)+'</h3>'
      + '<button type="button" class="dsheet-x" data-city-close aria-label="关闭">'
      + '<svg viewBox="0 0 20 20" width="18" height="18" aria-hidden="true"><path d="M5 5l10 10M15 5L5 15" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>'
      + '</button></div>'
      + '<div class="places">'+placeChips(sheetPlaces)+'</div>'
      + '<p class="fine">'+e(sheetNote)+'</p>'
      + ((sheetForJob&&pj.rec&&pj.rec.source_url)||v.work_cities_url||ev.source
          ? '<div class="dsheet-src">'+_srcLink((sheetForJob&&pj.rec&&pj.rec.source_url)||v.work_cities_url||ev.source,'查看招聘资料')+'</div>':'')
      + '</section>'
    : '';
  const degreeTxt=pj.rec?(_eduOf(pj.rec.requirements)||'原文未写学历要求'):'公告未写学历要求';
  const hc=(pj.rec&&pj.rec.headcount!=null&&String(pj.rec.headcount)!=='')
    ? pj.rec.headcount : r.headcount;
  const reqSummary=_jobRequirementSummary(pj.rec&&pj.rec.requirements);
  const hardRows=[];
  if(reqSummary) hardRows.push(['岗位要求',reqSummary]);
  if(r.infer_notice) hardRows.push(['补充说明',r.infer_notice]);
  const _gradeOf=function(j){
    const req=String((j&&j.requirements)||'');
    const m=req.match(/20\d{2}\s*届|届次[:：]\s*[^；;]+/);
    return m?m[0]:'';
  };
  const _validHc=function(x){
    const t=String(x==null?'':x).trim();
    return t && !/未知|面议|^[-–—]+$/.test(t);
  };
  const jobRows=allJ.map(function(t,idx){
    const main=idx===0;
    const rec=main?pj.rec:_detailRecord(co,t);
    const recWhere=main?cities:_jobCities(rec,co,r);
    const recCities=recWhere.level==='job'?recWhere.cities:[];
    const edu=rec?_eduOf(rec.requirements):(main?degreeTxt:'');
    const hcj=rec&&_validHc(rec.headcount)?String(rec.headcount):(main&&_validHc(hc)?String(hc):'');
    const grade=_gradeOf(rec);
    const showCities=main?allCities:recCities;
    const srcUrl=(rec&&rec.source_url&&_urlIsHttp(rec.source_url))?rec.source_url
      :((ev.source&&_urlIsHttp(ev.source))?ev.source:'');
    return '<div class="mj-item'+(main?' is-main':'')+'">'
      + '<div class="mj-title"><b>'+e(t)+'</b>'+(main&&allJ.length>1?'<span class="mj-tag">首选</span>':'')+'</div>'
      + '<div class="job-tags">'
      +   (edu?'<span class="tag">学历 '+e(edu)+'</span>':'')
      +   (hcj?'<span class="tag">招 '+e(hcj)+' 人</span>':'')
      +   (!main&&showCities.length?'<span class="tag">地点 '+e(showCities.slice(0,3).join('、'))+'</span>':'')
      +   (main?cityHtml:'')
      +   (grade?'<span class="tag">'+e(grade)+'</span>':'')
      + '</div>'
      + (main?'':
          (srcUrl?'<div class="mj-src">'+_srcLink(srcUrl,'查看公告')+'</div>':''))
      + '</div>';
  });
  const boothTxt=boothLabel(r.booth);
  const mainSource=(pj.rec&&pj.rec.source_url)||'';
  const jobCard='<section class="paper d-card" id="sec-job">'
    + '<div class="card-head"><span class="eyebrow">匹配岗位 · '+(allJ.length||1)+'</span>'
    + (boothTxt?'<span class="job-booth">'+e(boothTxt)+'</span>':'')+'</div>'
    + (jobRows[0]||('<h2 class="job-title">'+e(pj.title||'岗位待确认')+'</h2>'))
    + '<div class="job-folds">'
    + (jobRows.length>1?'<details class="extra-jobs"><summary>其余 '+(jobRows.length-1)+' 个匹配岗位</summary>'+jobRows.slice(1).join('')+'</details>':'')
    + '<details class="job-source"><summary>岗位要求与出处</summary>'
    + hardRows.map(function(x){
        return '<div class="job-src-line"><b>'+e(x[0])+'</b><span>'+e(x[1])+'</span></div>';
      }).join('')
    + (mainSource&&mainSource!==ev.source&&_urlIsHttp(mainSource)?'<div class="job-src-line">'+_srcLink(mainSource,'查看岗位公告')+'</div>':'')
    +   '<div class="job-src-line"><b>核对状态</b><span>'+(r.state==='hit'?'公告对口':'待核实')+'</span></div>'
    +   '<div class="job-src-line"><b>资料日期</b><span>'+e(ev.date||'日期未注明')+'</span></div>'
    +   '<div class="job-src-line"><b>公告出处</b><span>'+e(_srcText(ev)||'未提供')
    +     (ev.jobSource?' · '+e(ev.jobSource):'')+(ev.source?' '+_srcLink(ev.source,'查看来源'):'')+'</span></div>'
    + '</details></div>'
    + '</section>';
  const camIcon='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M3 6h4l2-3h6l2 3h4a1 1 0 0 1 1 1v13H2V7Z"/><circle cx="12" cy="13" r="4"/></svg>';
  const qRow=function(x,i,withSrc){
    const src=(withSrc&&x.src&&_urlIsHttp(x.src))?'<div class="q-src">'+_srcLink(x.src,'出处')+'</div>':'';
    return '<div class="qrow"><span class="qnum">'+(i+1<10?'0':'')+(i+1)+'</span>'
      + '<div class="qbody"><p class="qtext">'+_markQuestion(x.text,r)+'</p>'+src+'</div></div>';
  };
  const qCard='<section class="paper d-card" id="sec-questions">'
      + '<div class="card-head"><span class="eyebrow">现场问这三句</span></div>'
      + (directQ.length
          ? directQ.map(function(x,i){ return qRow(x,i,false); }).join('')
          : '<p class="fine">这家暂时没有生成提问，现场可直接问工作内容、地点和名额。</p>')
      + '<div class="photo-actions">'
      +   '<button type="button" class="pa-btn pa-cam" data-site-cam="'+e(r.name)+'">'+camIcon+'拍照记录</button>'
      +   '<button type="button" class="pa-btn pa-alb" data-site-alb="'+e(r.name)+'">从相册选</button>'
      + '</div>'
      + '<div class="photo-strip" data-photo-strip="'+e(r.name)+'" hidden></div>'
      + '<form class="fform site-capture" data-site-form hidden data-company="'+e(r.name)+'">'
      +   '<input type="file" name="photo" accept="image/*" capture="environment" data-site-input="cam">'
      +   '<input type="file" name="photo_album" accept="image/*" data-site-input="alb">'
      + '</form>'
      + '</section>';
  const moreQCard=moreQ.length
    ? '<section class="paper d-card" id="sec-more-questions">'
      + '<div class="card-head"><span class="eyebrow">更多问题与出处</span>'
      +   '<span class="fine">'+moreQ.length+' 句</span></div>'
      + '<details class="more q-more"><summary>展开查看（含出处）</summary>'
      + moreQ.map(function(x,j){ return qRow(x,directQ.length+j,true); }).join('')
      + '</details></section>'
    : '';
  const reviewCard=goodHTML(r);
  const payCard='<section class="paper d-card" id="sec-pay">'
    + '<div class="card-head"><span class="eyebrow">福利与待遇</span>'
    +   '</div>'
    + coreBlockHTML(r,P)
    + '</section>';
  const entCard=_enterpriseHTML(r,co,P,cities,pj);
  const scoreCard=_scoringHTML(r,P,parts);
  const infoFold=(infoHtml && /[?&]demo=1(?:&|$)/.test(location.search||''))
    ? '<details class="more d-info"><summary>本页完整信息（统计 / 权重微调 / 筛选 / 现场进度）</summary>'
      + infoHtml+'</details>'
    : '';
  const barHtml='<div class="dbar" role="group" aria-label="现场标记">'
    + markBtnHtml(r.name,'visited')+markBtnHtml(r.name,'applied')+'</div>';
  /* 上一场现场记录：只展示审核过的字段/值/来源，不参与本次打分与排名。
     本场记录不算「上一场」——按当前场次再挡一次。 */
  const _curFair=(typeof fairEventId==='function'?fairEventId():'')||'';
  const _hv=(Array.isArray(r.history)?r.history:[]).filter(function(h){
    return !_curFair||!h.event_id||h.event_id!==_curFair;
  });
  const _histSource=function(h){
    const src=String(h.source||'').trim();
    if(src) return src;
    return [h.event_date,h.event_name].filter(Boolean).join(' ')
      || String(h.event_id||'');
  };
  const _hist=_hv.length
    ? '<div class="paper d-card hist-card"><div class="card-head"><span class="eyebrow">上一场已审核资料</span>'
      + '<span class="fine">'+e('共 '+_hv.length+' 条')+'</span></div>'
      + _hv.slice(0,4).map(function(h){
          const src=_histSource(h);
          return '<div class="job-req">· <b>'+e(h.field)+'</b>：'+e(h.value)
            + (src?' <span style="color:#8b94a3">'+e(src)+'</span>':'')+'</div>';
        }).join('')
      + '</div>'
    : '';
  const activeTab=COMPANY_TABS.some(function(t){return t[0]===companyTab;})?companyTab:'jobs';
  const tabsHtml='<div class="company-tabs" role="tablist" aria-label="企业详情标签">'
    + COMPANY_TABS.map(function(t){
        const on=t[0]===activeTab;
        return '<button type="button" role="tab" id="company-tab-'+t[0]+'" data-company-tab="'+t[0]+'" aria-controls="company-panel-'+t[0]+'" aria-selected="'+(on?'true':'false')+'" tabindex="'+(on?'0':'-1')+'">'+t[1]+'</button>';
      }).join('')+'</div>';
  const panelOpen=function(key){
    return '<div class="dtab-panel" role="tabpanel" id="company-panel-'+key+'" aria-labelledby="company-tab-'+key+'" data-company-panel="'+key+'"'+(activeTab===key?'':' hidden')+'>';
  };
  const profileBody=_hist
    ? '<div class="dpanel-grid"><div class="dcol-main">'+entCard+'</div><div class="dcol-side">'+_hist+'</div></div>'+infoFold
    : entCard+infoFold;
  const scoreBody=scoreCard;
  const jobsBody='<div class="dpanel-grid"><div class="dcol-main">'+jobCard+qCard+reviewCard+moreQCard+'</div><div class="dcol-side">'+payCard+'</div></div>';
  const navIcon=function(direction){
    return '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">'
      +(direction==='back'?'<path d="M19 12H5m7-7-7 7 7 7"/>':direction==='prev'?'<path d="m15 18-6-6 6-6"/>':'<path d="m9 18 6-6-6 6"/>')+'</svg>';
  };
  const navArrow=function(target,direction){
    const label=direction==='prev'?'上一家':'下一家';
    const icon=navIcon(direction);
    if(target){
      const href=reportHref(target.name, typeof pageOf==='function'?(direction==='prev'?pageOf(position-1):pageOf(position+1)):undefined);
      return '<a class="company-nav-btn" data-company-nav="'+direction+'" rel="'+direction+'" href="'+e(href)+'" aria-label="'+label+'：'+e(target.name)+'" title="'+label+'：'+e(target.name)+'">'+icon+'<span>'+label+'</span></a>';
    }
    return '<span class="company-nav-btn" data-company-nav="'+direction+'" aria-disabled="true" aria-label="没有'+label+'" title="没有'+label+'">'+icon+'<span>'+label+'</span></span>';
  };
  const bottomNavHtml=position>=0
    ? '<nav class="company-bottom-nav" aria-label="相邻企业导航">'
      + navArrow(prevT,'prev')
      + '<span class="company-position" aria-label="第 '+(position+1)+' 家，共 '+total+' 家"><strong>'+(position+1)+'</strong> / '+total+'</span>'
      + navArrow(nextT,'next')
      + '</nav>'
    : '';
  const fixedBottom='<div class="detail-fixed-bottom">'+barHtml+bottomNavHtml+'</div>';
  const _coId=String((r.id!=null&&r.id!=='')?r.id:r.name);
  const finalHtml='<div class="detail-page company-detail-row" data-company-id="'+e(_coId)+'">'
    + ticket+tabsHtml
    + '<main class="ddetails">'
    +   panelOpen('jobs')+jobsBody+'</div>'
    +   panelOpen('score')+scoreBody+'</div>'
    +   panelOpen('profile')+profileBody+'</div>'
    + '</main>'
    + fixedBottom+sheetHtml+'</div>';
  return finalHtml;
}

/* 榜单行卡：名次 + 企业名 + 对口标签 + 岗位 + 首句现场问 + 标记按钮 + 分数。 */
function reportHref(detail, pageOverride){
  const q=new URLSearchParams(location.search);
  if(detail){
    q.set('detail',detail);
  }else{
    q.delete('detail'); q.delete('name'); q.delete('from');
  }
  q.delete('report');
  if(sortMode!=='hit') q.set('sort',sortMode); else q.delete('sort');
  if(searchQuery) q.set('q',searchQuery); else q.delete('q');
  const _pg=(pageOverride!=null)?pageOverride:listPage;
  if(_pg>1) q.set('page',String(_pg)); else q.delete('page');
  return location.pathname+(q.toString()?'?'+q.toString():'')+location.hash;
}
function syncListPageUrl(){
  try{
    const q=new URLSearchParams(location.search);
    if(listPage>1) q.set('page',String(listPage)); else q.delete('page');
    if(searchQuery) q.set('q',searchQuery); else q.delete('q');
    const qs=q.toString();
    history.replaceState(null,'',location.pathname+(qs?'?'+qs:'')+location.hash);
  }catch(err){}
}
function saveListContext(){
  try{
    sessionStorage.setItem('fair_list_scroll', JSON.stringify({
      href: location.pathname+location.search,
      y: window.scrollY||window.pageYOffset||0,
      filter: filter,
      sortMode: sortMode,
      listPage: listPage
    }));
  }catch(err){}
}
function detailNameFromHref(href){
  try{ return new URL(href,location.href).searchParams.get('detail')||''; }catch(err){ return ''; }
}
function openCompanyDetail(name,opts){
  opts=opts||{};
  if(!name) return;
  DETAIL_NAME=name;
  const href=opts.href||reportHref(name);
  try{
    if(opts.historyMode==='replace') history.replaceState(null,'',href);
    else history.pushState(null,'',href);
  }catch(err){}
  companyTab='jobs';
  Object.keys(companyScrollState).forEach(function(k){ if(k.indexOf(name+'|')===0) delete companyScrollState[k]; });
  window.__detailShown=null;
  render();
  try{ window.scrollTo(0,0); }catch(err){}
}
function returnToList(href){
  const target=href||reportHref();
  let saved=null;
  try{ saved=JSON.parse(sessionStorage.getItem('fair_list_scroll')||'null'); }catch(err){}
  try{
    const u=new URL(target,location.href);
    sortMode=parseSortMode(u.searchParams.get('sort'));
    searchQuery=String(u.searchParams.get('q')||'').trim();
    listPage=Math.max(1,parseInt(u.searchParams.get('page')||'1',10)||1);
  }catch(err){}
  if(saved && saved.href===target && (saved.filter==='all'||saved.filter==='gap'||saved.filter==='infer')) filter=saved.filter;
  DETAIL_NAME='';
  window.__detailShown=null;
  try{ history.pushState(null,'',target); }catch(err){}
  render();
}
function _syncStateFromUrl(){
  const u=new URL(location.href);
  DETAIL_NAME=u.searchParams.get('detail')||'';
  sortMode=parseSortMode(u.searchParams.get('sort'));
  searchQuery=String(u.searchParams.get('q')||'').trim();
  listPage=Math.max(1,parseInt(u.searchParams.get('page')||'1',10)||1);
  if(!DETAIL_NAME){
    try{
      const raw=sessionStorage.getItem('fair_list_scroll');
      if(raw){
        const st=JSON.parse(raw);
        if(st && st.href===location.pathname+location.search && (st.filter==='all'||st.filter==='gap'||st.filter==='infer')) filter=st.filter;
      }
    }catch(err){}
  }
}
function bindDetailInteractions(){
  if(window.__detailUI) return;
  window.__detailUI=1;
  document.addEventListener('click',function(ev){
    const t=ev.target;
    if(!t||!t.closest) return;
    if(ev.metaKey||ev.ctrlKey||ev.shiftKey||ev.altKey) return;
    const back=t.closest('[data-back-list]');
    if(back){
      ev.preventDefault();
      returnToList(back.getAttribute('href')||reportHref());
      return;
    }
    const rowEl=t.closest('[data-detail]');
    if(rowEl){
      saveListContext();
      const name=rowEl.getAttribute('data-detail')||'';
      if(!name) return;
      ev.preventDefault();
      openCompanyDetail(name,{href:rowEl.getAttribute('href')||reportHref(name),historyMode:'push'});
      return;
    }
    const nav=t.closest('[data-company-nav]');
    if(nav){
      const target=nav.getAttribute('href');
      if(!target) return;
      ev.preventDefault();
      const name=detailNameFromHref(target);
      if(!name){ location.href=target; return; }
      const curKey=window.__detailKey||DETAIL_NAME;
      if(curKey) companyScrollState[curKey+'|'+companyTab]=window.scrollY||window.pageYOffset||0;
      openCompanyDetail(name,{href:target,historyMode:'replace'});
      return;
    }
  });
  window.addEventListener('popstate',function(){
    _syncStateFromUrl();
    window.__detailShown=null;
    render();
  });
  bindCompanyTabs();
}
function pageSeq(cur,total){
  if(total<=7){ const a=[]; for(let i=1;i<=total;i++) a.push(i); return a; }
  const out=[1];
  let start=Math.max(2,cur-1), end=Math.min(total-1,cur+1);
  if(cur<=3){ start=2; end=4; }
  if(cur>=total-2){ start=total-3; end=total-1; }
  if(start>2) out.push('…');
  for(let i=start;i<=end;i++) out.push(i);
  if(end<total-1) out.push('…');
  out.push(total);
  return out;
}
function pagerHtml(totalPages,total,bottom){
  if(totalPages<=1) return '';
  const from=(listPage-1)*PAGE_SIZE+1;
  const to=Math.min(listPage*PAGE_SIZE,total);
  const nums=pageSeq(listPage,totalPages).map(function(p){
    if(p==='…') return '<span class="pager-gap" aria-hidden="true">…</span>';
    const on=p===listPage;
    return '<button type="button" class="pager-num'+(on?' on':'')+'" data-page="'+p+'"'
      +(on?' aria-current="page"':'')+' aria-label="第 '+p+' 页">'+p+'</button>';
  }).join('');
  return '<nav class="rank-pager'+(bottom?' rank-pager-bottom':'')+'" aria-label="榜单翻页">'
    + '<button type="button" class="pager-btn pager-prev" data-page="'+(listPage-1)+'"'+(listPage<=1?' disabled':'')+' aria-label="上一页">← 上一页</button>'
    + '<div class="pager-nums">'+nums+'</div>'
    + '<button type="button" class="pager-btn pager-next" data-page="'+(listPage+1)+'"'+(listPage>=totalPages?' disabled':'')+' aria-label="下一页">下一页 →</button>'
    + '<span class="pager-info">第 '+from+'–'+to+' 家 · 共 '+total+' 家</span>'
    + '</nav>';
}
function rowMatchesSearch(r, q){
  const raw=String(q||'').trim().toLowerCase();
  if(!raw) return true;
  const compact=raw.replace(/\s+/g,'');
  const hay=[r.name,r.booth,boothLabel(r.booth)];
  ((r.hits&&r.hits.length)?r.hits:(r.matched_jobs||[])).forEach(function(j){
    hay.push(String(j&&j.title?j.title:j||''));
  });
  (r.matched_jobs||[]).forEach(function(j){ hay.push(String(j&&j.title?j.title:j||'')); });
  (r.job_titles||[]).forEach(function(j){ hay.push(String(j&&j.title?j.title:j||'')); });
  (r.intent_matches||[]).forEach(function(m){ if(m&&m.job) hay.push(String(m.job)); });
  return hay.some(function(x){
    const s=String(x==null?'':x).toLowerCase();
    return s.indexOf(raw)>=0 || s.replace(/\s+/g,'').indexOf(compact)>=0;
  });
}
/* 榜单行卡：名次 + 企业名 + 对口标签 + 岗位 + 标记按钮 + 分数。现场问只在详情显示。 */
function rowBrief(r, idx, byBooth, P){
  const rank=(r&&r.rank!=null&&isFinite(Number(r.rank)))?Number(r.rank):(idx+1);
  const rankClass=rank<=3?' rank-top medal m'+rank:' rank-standard';
  const _jobs=[];
  ((r.hits&&r.hits.length)?r.hits:(r.intent_matches||[]).map(function(m){return m.job;}))
    .forEach(function(j){ if(j&&_jobs.indexOf(j)<0) _jobs.push(j); });
  const _shortJob=function(j){ return String(j||'').replace(/[（(].*?[）)]/g,'').trim(); };
  const jobLine=_jobs.length?(_shortJob(_jobs[0])+(_jobs.length>1?' · '+_shortJob(_jobs[1]):'')
    +(_jobs.length>2?' 等 '+_jobs.length+' 个岗位':'')):'';
  const meta=[boothLabel(r.booth),r.city,r.industry].filter(Boolean).join(' · ');
  return '<a class="row'+rankClass+'" id="tri-'+idx+'" data-detail="'+e(r.name)+'" data-rank="'+rank+'"'
    + ' href="'+e(reportHref(r.name))+'">'
    + '<div class="rowhead">'
    + '<span class="rank-label num" aria-label="第 '+rank+' 名">'+rank+'</span>'
    + '<div class="nm">'
    + '<b>'+e(r.name)+'</b>'
    + '<span class="rank-meta">'+fitBadgeHTML(r)+'<span class="rank-meta-text">'+e(meta)+'</span></span>'
    + (jobLine?'<span class="rank-jobs">'+e(jobLine)+'</span>':'')
    + '<div class="mkbtns">'+markBtnHtml(r.name,'visited')+markBtnHtml(r.name,'applied')+'</div>'
    + '</div>'
    + '<div class="sc">'+e(String(r.score==null?'—':r.score))+'</div>'
    + '<span class="rank-chevron" aria-hidden="true"></span>'
    + '</div>'
    + '</a>';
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
function canSeeTestRecords(){ return !!window.__fairMaint; }
function endSessionBar(){
  var testLink = canSeeTestRecords()
    ? '<a href="/tests.html" target="_blank" style="font-size:12px;color:#0f7c63">'
      + '查看测试记录 →</a>'
    : '';
  return '<div style="margin:16px 0 6px;border-top:1px dashed #cfd6e4;padding-top:12px;'
    +'display:flex;gap:10px;align-items:center;flex-wrap:wrap">'
    + '<button type="button" class="btn btn-p" data-end-session '
    +   'style="font-size:13px;padding:8px 18px">结束并保存本次结果</button>'
    + testLink
    + '<span id="end-msg" role="status" style="font-size:12px"></span>'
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
        msg.textContent=d&&d.ok?(canSeeTestRecords()?('已存入测试记录 #'+d.id+'（'+d.n_rows+' 家企业）'):'本次结果已保存')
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
  var maint = canSeeTestRecords();
  var listLink = maint
    ? ' <a href="/tests.html" target="_blank" style="color:#0f7c63">打开独立测试记录页 →</a>'
    : '';
  return '<details style="margin:18px 0 0;border-top:1px dashed #cfd6e4;padding-top:10px">'
    + '<summary style="cursor:pointer;font-size:12px;color:#41506b">'
    + (maint ? '实验记录：保存本次填写与排序结果 / 查看并删除历史记录'
             : '实验记录：保存本次填写与排序结果')+'</summary>'
    + '<div class="note" style="font-size:12px;margin:8px 0">'
    + '当前共 '+rows.length+' 家企业参与排名；'+hfLine
    + '；教培类：'+(hf.accept_no_major?'已纳入':'已剔除')
    + '<br>测试跑出来的记录可逐条删除，只保留真人跑的；删除不影响企业库和画像。'
    + listLink
    + '</div>'
    + '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">'
    + '<input id="tst-tag" placeholder="标签：会场名 / 组别，如 南大场-A组" '
    +   'style="flex:1;min-width:180px;padding:6px 8px;border:1px solid #cfd6e4;border-radius:5px;font-size:12px">'
    + '<input id="tst-sid" placeholder="问卷编号（选填）" '
    +   'style="width:130px;padding:6px 8px;border:1px solid #cfd6e4;border-radius:5px;font-size:12px">'
    + '<button type="button" class="btn btn-p" data-test-save>保存到测试库</button>'
    + '<span id="tst-msg" style="font-size:12px;color:#0f9960"></span>'
    + '</div>'
    + (maint ? '<div id="tst-list" style="margin-top:10px"></div>' : '')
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
function _inheritedProfileNoticeHtml(){
  if(!D.profile_inherited) return '';
  const eid=(typeof fairEventId==='function')?fairEventId():'';
  const src=D.profile_from_event_name||D.profile_from_event||'之前的场次';
  const href='/fair.html'+(eid?'?event_id='+encodeURIComponent(eid):'');
  return '<div class="note" style="margin:0 0 12px;padding:9px 12px;border:1px solid #cfe6da;'
    +'border-radius:8px;background:#f2faf6;font-size:12.5px;line-height:1.8;color:#33404f">'
    +'当前沿用你在「'+e(src)+'」填写的画像，可直接查看本场匹配；本场未单独保存画像。'
    +'<a href="'+e(href)+'" style="color:#0f7c63;font-weight:600;margin-left:6px">'
    +'要修改本场画像 →</a></div>';
}
function blockHtml(kind){
  var _back=isMatchView()
    ?'<div style="margin-top:12px"><button type="button" id="block-change-event" '
      +'style="padding:7px 18px;border:1px solid #cfd6e0;border-radius:8px;background:#fff;'
      +'color:#33404f;font-size:13px;cursor:pointer">返回选场次 / 预约</button></div>'
    :'';
  if(kind==='profile-missing'){
    const eid=(typeof fairEventId==='function')?fairEventId():'';
    const href='/fair.html'+(eid?'?event_id='+encodeURIComponent(eid):'');
    const r=(matchReuse.event_id===eid)?matchReuse:null;
    const src=(r&&r.loaded&&r.profiles&&r.profiles.length)?r.profiles[0]:null;
    const busy=!!(r&&r.busy);
    let desc='';
    if(src){
      desc='你在「'+e(_reuseSourceLabel(src.event_id))+'」填过画像，可以直接沿用到本场。沿用会单独保存一份，原场画像保持不变。';
    }else if(r&&!r.loaded){
      desc='正在查看你其他场次的画像…';
    }else{
      desc='你还没有其他场次的画像。先花一分钟填一份，回来就能看到这场的企业排行。';
    }
    const primaryBase='padding:8px 20px;border:1px solid #0f7c63;border-radius:8px;font-size:14px;'
      +'line-height:1.5;font-family:inherit';
    const primary=src
      ?'<button type="button" id="block-reuse-profile" data-src="'+e(src.event_id)+'"'+(busy?' disabled':'')
        +' style="'+primaryBase+';background:#0f7c63;color:#fff;cursor:pointer'+(busy?';opacity:.65':'')+'">'
        +(busy?'正在沿用…':'沿用旧画像')+'</button>'
      :'';
    const errHtml=(r&&r.error)
      ?'<div style="margin-top:10px;font-size:12.5px;color:#c0392b">'+e(r.error)+'</div>'
      :'';
    const linkStyle='padding:8px 20px;border-radius:8px;font-size:14px;line-height:1.5;text-decoration:none;'
      +'display:inline-block;border:1px solid '+(primary?'#bfe0d4':'#0f7c63')
      +';background:'+(primary?'#fff':'#0f7c63')+';color:'+(primary?'#0f7c63':'#fff');
    const link='<a href="'+e(href)+'" style="'+linkStyle+'">'
      +(src?'重填本场画像 →':'去采集端填这份画像 →')+'</a>';
    const actions='<div style="display:flex;flex-wrap:wrap;justify-content:center;gap:10px;margin-top:16px">'
      +primary+link+'</div>';
    const retry=(r&&r.error)
      ?'<div style="margin-top:8px"><button type="button" id="block-reuse-retry" '
        +'style="padding:0;border:0;background:none;color:#0f7c63;font-size:13px;cursor:pointer;text-decoration:underline">'
        +'重试读取</button></div>'
      :'';
    return '<div style="max-width:560px;margin:56px auto;padding:30px 26px;border:1px solid #bfe0d4;'
      +'border-radius:14px;background:#f2faf6;text-align:center;font-size:14px;color:#33404f;line-height:1.8">'
      +'<div style="font-size:17px;font-weight:700;margin-bottom:10px;color:#0f7c63">这个场次还没有你的画像</div>'
      +'<div>'+desc+'</div>'+errHtml+actions+retry+_back+'</div>';
  }
  if(kind==='roster-pending'){
    return '<div style="max-width:560px;margin:56px auto;padding:30px 26px;border:1px solid #e3e8ef;'
      +'border-radius:14px;background:#fafbfc;text-align:center;font-size:14px;color:#33404f;line-height:1.8">'
      +'<div style="font-size:17px;font-weight:700;margin-bottom:10px;color:#5c6675">这场名单还没发布</div>'
      +'<div>参会企业和展位信息还没导入，所以现在不排榜。名单发布后刷新本页即可看到排行；'
      +'这不是你的画像有问题。</div>'
      +'<button type="button" id="block-retry" style="margin-top:16px;padding:8px 20px;border:1px solid #cfd6e0;'
      +'border-radius:8px;background:#fff;color:#33404f;font-size:14px;cursor:pointer">刷新看看</button>'+_back+'</div>';
  }
  if(kind==='roster-no-jobs'){
    const n=(D.roster&&D.roster.count)||0;
    return '<div style="max-width:560px;margin:56px auto;padding:30px 26px;border:1px solid #e3e8ef;'
      +'border-radius:14px;background:#fafbfc;text-align:center;font-size:14px;color:#33404f;line-height:1.8">'
      +'<div style="font-size:17px;font-weight:700;margin-bottom:10px;color:#5c6675">这场暂时没有可用的岗位信息</div>'
      +'<div>参会名单已发布'+(n?'（'+n+' 家）':'')+'，但名单里还没有提供岗位信息，'
      +'所以暂时无法生成匹配排行。这不是你的画像问题，可以先去现场和企业聊。</div>'+_back+'</div>';
  }
  if(kind==='no-match'){
    return '<div style="max-width:560px;margin:56px auto;padding:30px 26px;border:1px solid #e3e8ef;'
      +'border-radius:14px;background:#fafbfc;text-align:center;font-size:14px;color:#33404f;line-height:1.8">'
      +'<div style="font-size:17px;font-weight:700;margin-bottom:10px;color:#5c6675">这场没有匹配到合适的企业</div>'
      +'<div>名单已经发布，但按你现在的意向岗位，本轮没有被判为对口的企业。'
      +'可以回采集端调整意向后再来，或直接去现场和企业聊。</div>'+_back+'</div>';
  }
  var busy=(kind==='busy'||kind==='preview-busy');
  var accent=busy?'#0f7c63':'#c0392b';
  var border=busy?'#bfe0d4':'#ffd7d7';
  var bg=busy?'#f2faf6':'#fff8f8';
  const pending=kind==='still-computing';
  var title=busy?'正在生成你的匹配结果':(pending?'匹配仍在后台进行':'暂时没拿到匹配结果');
  var desc=busy
    ? '生成完成后会自动显示排行，请稍候。'
    : (pending?'稍后可直接查看进度，无需重新提交画像。':'匹配结果没有生成成功，无需重新填写画像，点击下方再获取一次。');
  var btn=busy?''
    :'<button type="button" id="block-retry" style="margin-top:16px;padding:8px 20px;border:0;'
     +'border-radius:8px;background:#0f7c63;color:#fff;font-size:14px;cursor:pointer">'+(pending?'查看进度':'重新获取结果')+'</button>';
  var detail=(kind==='failed' && MATCH_LAST_ERROR)
    ?'<div style="margin-top:10px;font-size:12.5px;color:#8a4b4b;line-height:1.6;word-break:break-all">'
      +'原因：'+e(String(MATCH_LAST_ERROR).slice(0,180))+'</div>'
    :'';
  return '<div style="max-width:560px;margin:56px auto;padding:30px 26px;border:1px solid '+border
    +';border-radius:14px;background:'+bg+';text-align:center;font-size:14px;color:#33404f;line-height:1.8">'
    +'<div style="font-size:17px;font-weight:700;margin-bottom:10px;color:'+accent+'">'+title+'</div>'
    +'<div>'+desc+'</div>'+detail+btn+_back+'</div>';
}
function bindBlock(box){
  var back=box.querySelector('#block-change-event');
  if(back) back.onclick=exitMatchRanking;
  var reuse=box.querySelector('#block-reuse-profile');
  if(reuse) reuse.onclick=function(){ applyReuseProfile(reuse.getAttribute('data-src')||''); };
  var reuseRetry=box.querySelector('#block-reuse-retry');
  if(reuseRetry) reuseRetry.onclick=function(){
    loadReuseProfiles((typeof fairEventId==='function')?fairEventId():'',true);
    render();
  };
  if(COMPUTE_STATE==='profile-missing'){
    const eid=(typeof fairEventId==='function')?fairEventId():'';
    if(eid) loadReuseProfiles(eid);
  }
  var b=box.querySelector('#block-retry');
  if(!b) return;
  b.onclick=function(){
    b.disabled=true; b.textContent='正在重试……';
    /* 清掉预览缓存再拉一次：signature 相同会被当成“已请求过”，必须重置。 */
    window.__payloadRetry=true;
    cancelMatchRequests(); COMPUTE_STATE='busy'; lastSig=''; stopMatchingWait();
    if(isMatchView()){ matchPreparing=true; payloadReady=false; }
    render();
    refreshFromServer();
  };
}

/* 2026-12-06：重绘保住展开状态。
   render() 每次都 box.innerHTML=html 全量重建，<details> 的 open 会全部丢失。
   而版本轮询（15s）、薪资轮询（60s）、画像 sig 轮询（1.2s）、MutationObserver
   都会触发重绘——学生刚点开的「补充信息 / 细节与出处」过几秒就自己合上，
   甚至点开瞬间被冲掉，看着像「展开不动」。这里重绘前记下哪些是展开的，
   重绘后按同样位置恢复；默认折叠的仍然默认折叠，只有用户点过的才复原。 */
var _foldPersist={};
function foldKey(d){
  var row=d.closest?d.closest('.row'):null;
  var scope=(row&&row.id)?row.id:'root';
  if(!row && d.closest){
    var co=d.closest('.company-detail-row');
    if(co){
      var panel=d.closest('[data-company-panel]');
      var sec=d.closest('section, .paper');
      var cid=co.getAttribute('data-company-id')||window.__detailKey||DETAIL_NAME||'';
      scope='detail:'+cid+':'+(panel?panel.getAttribute('data-company-panel'):'')+':'+(sec&&sec.id?sec.id:'');
    }
  }
  var sm=d.querySelector('summary');
  var label=sm?String(sm.textContent||'').replace(/\s+/g,' ').replace(/\d+/g,'#').trim().slice(0,60):'';
  return scope+'|'+label;
}
function captureFolds(box){
  var s={};
  box.querySelectorAll('details').forEach(function(d){
    var k=foldKey(d);
    if(d.open){ s[k]=1; _foldPersist[k]=1; }
    else { delete _foldPersist[k]; }
  });
  return s;
}
function restoreFolds(box,s){
  box.querySelectorAll('details').forEach(function(d){
    var k=foldKey(d);
    if((s&&s[k])||_foldPersist[k]) d.open=true;
  });
}

function render(){
  const box=document.getElementById('mres');
  if(!box) return;
  const _matchStart=isMatchStart();
  const _payloadWaiting=isMatchView() && matchEntered && !payloadReady
    && COMPUTE_STATE==='idle';
  const _waitCard=isMatchView() && (matchPreparing || _payloadWaiting || COMPUTE_STATE==='busy');
  document.body.classList.toggle('match-landing',
    isMatchView() && (_matchStart || _waitCard));
  document.body.classList.toggle('detail-report', !!DETAIL_NAME);
  if(_matchStart){
    stopMatchingWait();
    box.innerHTML=matchStartHtml();
    bindMatchStart(box);
    currentRows=[];
    return;
  }
  if(_waitCard){
    showMatchingCard(box);
    return;
  }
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
    else if(COMPUTE_STATE==='still-computing') _block='still-computing';
    else if(COMPUTE_STATE==='roster-pending') _block='roster-pending';
    else if(COMPUTE_STATE==='roster-no-jobs') _block='roster-no-jobs';
    else if(COMPUTE_STATE==='no-match') _block='no-match';
    else if(_customNow && _pvSame && PREVIEW.empty) _block='no-match';
    else if(_customNow && !_pvReady) _block=(_pvSame && !PREVIEW.inflight)?'preview-failed':'preview-busy';
    if(_block){
      if(_block==='busy'||_block==='preview-busy'){
        showMatchingCard(box);
        return;
      }
      stopMatchingWait();
      semNote('');
      suppress=true;
      box.innerHTML=blockHtml(_block);
      bindBlock(box);
      currentRows=[];
      setTimeout(function(){ suppress=false; },60);
      return;
    }
  }
  const {rows,hiddenCount}=filterReportRows(allRows,filter,hideMarks,false);
  /* 复检判 no 的**总家数**：后端已撤出榜单、只留在 payload.biz_fit_no 的那批，
     加上换画像后本地才判出 no、还没被撤掉的那几行（去重后相加）。 */
  const _noArch=(D.biz_fit_no&&D.biz_fit_no.items)||[];
  const _noArchNames={};
  _noArch.forEach(function(it){ if(it&&it.name) _noArchNames[it.name]=1; });
  const _noAll=_noArch.length
    + rows.filter(function(r){
      return offRank(r) && !_noArchNames[r.name];
      }).length;
  if(sortMode==='booth'){
    rows.sort(function(a,b){
      return String(a.booth||'zzz').localeCompare(String(b.booth||'zzz'),'zh',{numeric:true});
    });
    // 导逛模式下补站位，避免卡片仍写「队列第 N 位」与实际位置不符。
    rows.forEach(function(r,i){ r.tour_pos=i+1; });
  }
  if(sortMode==='score'){
    rows.sort(function(a,b){
      const as=Number(a.score), bs=Number(b.score);
      const av=isFinite(as)?as:-Infinity, bv=isFinite(bs)?bs:-Infinity;
      return (bv-av)
        || ((Number(a.rank)||9999)-(Number(b.rank)||9999))
        || String(a.booth||'999').localeCompare(String(b.booth||'999'),'zh',{numeric:true})
        || a.name.localeCompare(b.name);
    });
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
  const _infoHtml='<div class="note" style="display:block;overflow-x:auto;background:#eef7f2;border:1px solid #cfe6da;border-radius:8px;'
    +'padding:9px 12px;margin:0 0 14px;font-size:12px;line-height:1.8">'
    +'<b>三端协调报告 · v7 现场回流 / 展位动线</b>　'+live+'<br>'
    +'数据生成于 '+e(fmtGen(D.generated_at))+'<br>'
    +(_customNow
      ? '<span style="color:#b7791f">⚠ 当前画像来自浏览器本地（'+e(P.fair_id)+'），'
        +'<b>分数、岗位命中/层级提示已按这套画像重算</b>；企业理由、现场提问、'
        +'缺口说明仍是服务端「'+e(D.active_fair_id)+'」那份，只作展示。'
        +'要按当前画像完整重算，请把这套 JSON 提交到 /api/fair/profile。</span><br>'
      : '')
    +'写库：'+(P.saved_to_db
        ? '✓ 本次画像已写入 careersafari.db（'+e(P.db_fair_id)+'），匹配端已按它重建'
        : (P.db_fair_id ? '库内生效画像 '+e(P.db_fair_id)+'；本次会话尚未提交新画像'
                        : '未连接服务：画像仅保存在浏览器本地，未写入数据库'))+'<br>'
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
      +'；名单仅列岗位名称，未核实 JD/学历/待遇'
      +'；待确认项按类型标出（缺口/推断/核实/追问/大类）'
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
    + '</div>';

  /* v11：列表页默认只给「按排名 / 按展位排行」两个显示选项。
     原有统计说明、权重微调、筛选不删，收进折叠区；
     点企业卡片进另一个页面看完整报告。 */
  let html='';
  /* 业务判定为「与你的方向无关」（biz_fit.fit='no'）的企业：不进排行，
     收到列表底部一个折叠组里。数据、展位号、导逛路线一律不动 ——
     0 岗 ≠ 不招，这里只是「这次别把排队时间花在那里」。
     换画像后 payload 的判定不再对应当前意向（state_recalc），就不折叠。 */
  const _noRows = rows.filter(offRank);
  const _mainRows = _noRows.length
    ? rows.filter(function(r){ return _noRows.indexOf(r)<0; })
    : rows;
  const _searchText=String(searchQuery||'').trim();
  const _searchActive=!!_searchText;
  const _shownRows=_searchActive
    ? _mainRows.filter(function(r){ return rowMatchesSearch(r,_searchText); })
    : _mainRows;
  const _totalPages=Math.max(1,Math.ceil(_shownRows.length/PAGE_SIZE));
  if(listPage>_totalPages) listPage=_totalPages;
  if(listPage<1) listPage=1;
  const _pageStart=(listPage-1)*PAGE_SIZE;
  const _pageRows=_shownRows.slice(_pageStart,_pageStart+PAGE_SIZE);
  const _pageOf=function(pos){ return Math.floor(pos/PAGE_SIZE)+1; };
  // 可见序号由 rowBrief 按下标生成，不覆盖匹配时的原始名次。
  if(DETAIL_NAME){
    let detailRow=null;
    const t=rows.findIndex(function(r){return r.name===DETAIL_NAME;});
    if(t>=0) detailRow=rows[t];
    else{
      const allForDetail=filterReportRows(allRows,filter,hideMarks,true).rows;
      const ti=allForDetail.findIndex(function(r){return r.name===DETAIL_NAME;});
      if(ti>=0) detailRow=allForDetail[ti];
    }
    const position=_mainRows.findIndex(function(r){return r.name===DETAIL_NAME;});
    const prevT=position>0?_mainRows[position-1]:null;
    const nextT=(position>=0&&position+1<_mainRows.length)?_mainRows[position+1]:null;
    const nav='<nav class="company-report-nav" aria-label="企业详情导航">'
      + '<a class="report-back" href="'+e(reportHref())+'" data-back-list aria-label="返回榜单"><span class="chevron-left" aria-hidden="true"></span>返回榜单</a>'
      + (detailRow?'<span class="dpos">'+(position>=0?('第 '+(position+1)+' / '+_mainRows.length+' 家'):'榜外档案')+'</span>':'')
      + '</nav>';
    if(!detailRow){
      window.__detailKey='off:'+DETAIL_NAME;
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
      window.__detailKey=String((detailRow.id!=null&&detailRow.id!=='')?detailRow.id:detailRow.name);
      html=nav+detailPageHTML(detailRow, position, _mainRows.length, prevT, nextT, P, _infoHtml, _pageOf);
    }
  }else{
    /* 2026-12-06：顶部信息条只留学生决策要用的「共几家 / 命中几家 / 我的意向岗位」。
       岗位总数、撤出数、工程时间戳属于采集端/评审视角，挪到「更多设置」折叠区，
       常显一行不再挤成两行。 */
    /* 2026-12-11 用户口径：排行榜顶部只留学生真会用的——共几家 + 两个排序。
       画像 ID / 命中统计 / 意向串 / 筛选说明 / 更多设置 / 实验记录 / 分组标题
       全部收进一个默认折叠（演示、验收、调试时才展开）。 */
    const _rosterPending = !!(D.roster && D.roster.pending && !rows.length);
    const _activeHide=(hideMarks.applied?1:0)+(hideMarks.visited?1:0);
    const _titleTxt=_rosterPending?'名单还没发布':
      (_searchActive?'找到 '+_shownRows.length+' 家':
        (hiddenCount && !_mainRows.length?'推荐企业已全部隐藏':'推荐 '+_mainRows.length+' 家'));
    const _filterPanel=_rosterPending?'':'<details class="rank-filter" id="rank-filter">'
      + '<summary'+(_activeHide?' data-count="'+_activeHide+'"':'')+'>筛选</summary>'
      + '<div class="rank-filter-panel">'
      + hideMarkBtnHtml('applied')
      + hideMarkBtnHtml('visited')
      + '</div></details>';
    const _searchBox=_rosterPending?'':'<div class="rank-search">'
      + '<input id="rank-search" type="search" inputmode="search" enterkeyhint="search" autocomplete="off" placeholder="搜企业/岗位/展位" aria-label="搜索企业、岗位或展位" value="'+e(searchQuery)+'">'
      + '<button type="button" class="rank-search-clear" data-search-clear aria-label="清除搜索"'+(searchQuery?'':' hidden')+'>×</button>'
      + '</div>';
    html='<header class="rank-heading">'
      + '<div class="rank-head-top">'
      + '<div class="rank-title">'+_titleTxt+'</div>'
      + _filterPanel
      + '</div>'
      + (_rosterPending?'':('<div class="rank-toolbar">'
        + '<div class="rank-sorts" role="group" aria-label="榜单排序">'
        + '<button type="button" data-sort="hit" aria-pressed="'+(sortMode==='hit')+'">推荐顺序</button>'
        + '<button type="button" data-sort="booth" aria-pressed="'+(sortMode==='booth')+'">按展位</button>'
        + '<button type="button" data-sort="score" aria-pressed="'+(sortMode==='score')+'">按分数</button>'
        + '</div>'
        + _searchBox
        + '</div>'))
      + '</header>'
      + (hiddenCount?'<div class="rank-hidden" role="status">已隐藏 '+hiddenCount+' 家'
        + '<button type="button" data-restore-marks>恢复显示</button></div>':'');
    html+=matchHeaderEventHtml();
    html+=_inheritedProfileNoticeHtml();
    /* 演示 / 验收入口：默认彻底不出现在学生页面，只有 URL 带 ?demo=1 才显示。 */
    if(/[?&]demo=1/.test(location.search||'')){
      html+='<details style="margin:0 0 12px"><summary style="cursor:pointer;font-size:11.5px;color:#8b94a3">'
      + '演示设置（画像 · 筛选 · 统计 · 权重 · 现场进度）</summary>'
      + '<div style="font-size:12px;margin:8px 0 10px">'+live
        + ' · 明确命中 '+_hitN+' / 推断 '+_infN
        + ' · 意向岗位 '+e((P.intended_jobs||[]).join('、')||'—')+'</div>'
      + hardFilterNote(_customNow)
      + '<div style="font-size:12px;margin:8px 0 10px">换个身份看效果：'
      + '<a href="/test_users.html" target="_blank">测试数据（3 套随机画像）</a>'
      + (canSeeTestRecords() ? ' · <a href="/tests.html" target="_blank">测试记录</a>' : '')+'</div>'
      + _infoHtml
      + testSaveBox(rows) + '</details>';
    }
  }
  // 实验记录已收进「更多设置」折叠，不再常显在榜单上方。
  // 排名模式不再按「命中/推断/不对口」分组渲染——那会把全局分数顺序打乱，
  // 出现第 4 名分数低于第 5 名的情况。现在只有一条连续的榜单，名次即分数序；
  // 岗位状态仍逐条显示在卡片上（展示，不影响名次）。
  const _rosterPendingList = !!(D.roster && D.roster.pending && !rows.length);
  if(!DETAIL_NAME){
    if(_shownRows.length){
      html+='<div class="rank-list">';
      _pageRows.forEach(function(r,i){ html+=rowBrief(r,_pageStart+i,sortMode==='booth',P); });
      html+='</div>';
      if(_totalPages>1) html+=pagerHtml(_totalPages,_shownRows.length,true);
    }else if(_searchActive){
      html+='<p class="note rank-empty">没有找到匹配的企业，换个企业名、岗位名或展位号试试。</p>';
    }else if(!_rosterPendingList && !hiddenCount){
      html+='<p class="note rank-empty">当前条件下暂无上榜企业。</p>';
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
    ((D.roster&&D.roster.missing)||[]).forEach(function(it){
      const nm=it&&it.name;
      if(!nm||_noSeen[nm]) return;
      _noSeen[nm]=1;
      _archive.push({name:nm, why:it.why||((it.reasons&&it.reasons[0])||'')||'未进推荐榜（不对口或待核实）'});
    });
    if(_archive.length){
      html+='<details class="tier" style="margin:14px 0 0">'
        + '<summary class="tier-h" style="cursor:pointer">'
        + '不对口折起 · 未进推荐榜 <em>'+_archive.length+' 家</em>'
        + '<span style="font-weight:400;font-size:12px;color:#8a94a6;margin-left:8px">'
        + '没有对口岗位或名单限制，不给名次；展位与岗位数据照旧</span></summary>'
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
  stopMatchingWait();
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
      if(isMatchStart() || (matchPreparing && isMatchView())) return;
      var _reqEid=(typeof fairEventId==='function')?fairEventId():'';
      fetch(SEM_BASE+'/api/fair/version'+(_reqEid?'?event_id='+encodeURIComponent(_reqEid):''))
       .then(function(r){return r.json();}).then(function(v){
        if(!v||!v.ok) return;
        var _nowEid=(typeof fairEventId==='function')?fairEventId():'';
        if(_nowEid!==_reqEid) return;                 /* 切场丢弃迟到响应 */
        if(_reqEid && v.fair_id && v.fair_id!==_reqEid) return;
        var _ver=String(v.version||v.generated_at||'');
        if(!_ver) return;
        if(window.__verSeenEid!==_nowEid){
          window.__verSeenEid=_nowEid; window.__verSeen=_ver; return;
        }
        if(_ver===window.__verSeen) return;
        if(window.__verWarn) return;
        window.__verWarn=1;
        window.__verSeen=_ver;   /* 一次变化只自动刷新一次，刷新失败也不循环 */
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
      if(listPage!==1){ listPage=1; syncListPageUrl(); }
      render();
    };
  });
  box.querySelectorAll('[data-wreset]').forEach(function(b){
    b.onclick=function(){
      wOverride=null;
      if(listPage!==1){ listPage=1; syncListPageUrl(); }
      render();
    };
  });
  box.querySelectorAll('[data-filter]').forEach(function(b){
    b.onclick=function(){
      filter=b.dataset.filter;
      if(listPage!==1){ listPage=1; syncListPageUrl(); }
      render();
    };
  });
  (function bindRankSearch(){
    const inp=box.querySelector('#rank-search');
    if(!inp) return;
    if(!window.__rankFilterOutside){
      window.__rankFilterOutside=1;
      document.addEventListener('click',function(ev){
        const d=document.querySelector('#mres .rank-filter');
        const inFilter=ev.target&&ev.target.closest&&ev.target.closest('.rank-filter');
        if(d&&d.open&&!inFilter) d.open=false;
      });
    }
    let composing=false, timer=null;
    const commit=function(){
      clearTimeout(timer);
      const v=String(inp.value||'').trim();
      if(v===searchQuery) return;
      searchQuery=v; listPage=1;
      try{
        const q=new URLSearchParams(location.search);
        if(searchQuery) q.set('q',searchQuery); else q.delete('q');
        q.delete('page');
        const qs=q.toString();
        history.replaceState(null,'',location.pathname+(qs?'?'+qs:'')+location.hash);
      }catch(err){}
      render();
      requestAnimationFrame(function(){
        const ni=box.querySelector('#rank-search');
        if(!ni) return;
        try{ ni.focus({preventScroll:true}); }catch(err){ ni.focus(); }
        try{ ni.setSelectionRange(ni.value.length,ni.value.length); }catch(err){}
      });
    };
    inp.addEventListener('compositionstart',function(){ composing=true; });
    inp.addEventListener('compositionend',function(){ composing=false; commit(); });
    inp.addEventListener('input',function(){
      if(composing) return;
      clearTimeout(timer);
      timer=setTimeout(commit,160);
    });
    inp.addEventListener('keydown',function(ev){
      if(ev.key==='Enter'){ ev.preventDefault(); clearTimeout(timer); commit(); }
      else if(ev.key==='Escape' && inp.value){ ev.preventDefault(); inp.value=''; commit(); }
    });
    const cl=box.querySelector('[data-search-clear]');
    if(cl){
      cl.onclick=function(){
        searchQuery=''; listPage=1;
        try{
          const q=new URLSearchParams(location.search);
          q.delete('q'); q.delete('page');
          const qs=q.toString();
          history.replaceState(null,'',location.pathname+(qs?'?'+qs:'')+location.hash);
        }catch(err){}
        render();
        requestAnimationFrame(function(){ const ni=box.querySelector('#rank-search'); if(ni) ni.focus(); });
      };
    }
  })();
  box.querySelectorAll('[data-sort]').forEach(function(b){
    b.onclick=function(){
      const next=parseSortMode(b.dataset.sort);
      if(sortMode===next) return;
      sortMode=next;
      listPage=1;
      try{
        const q=new URLSearchParams(location.search);
        if(sortMode!=='hit') q.set('sort',sortMode); else q.delete('sort');
        if(searchQuery) q.set('q',searchQuery); else q.delete('q');
        q.delete('page');
        const qs=q.toString();
        history.replaceState(null,'',location.pathname+(qs?'?'+qs:'')+location.hash);
      }catch(err){}
      render();
    };
  });
  box.querySelectorAll('[data-page]').forEach(function(b){
    b.onclick=function(){
      if(b.disabled) return;
      const n=parseInt(b.dataset.page,10);
      if(!n||n===listPage) return;
      listPage=n;
      syncListPageUrl();
      render();
      requestAnimationFrame(function(){
        const anchor=box.querySelector('.rank-heading')||box;
        if(anchor&&anchor.scrollIntoView) anchor.scrollIntoView({behavior:'smooth',block:'start'});
        const fb=box.querySelector('.rank-pager [data-page="'+listPage+'"]:not([disabled])');
        if(fb) fb.focus({preventScroll:true});
      });
    };
  });
  box.querySelectorAll('[data-hide-mark],[data-restore-marks]').forEach(function(b){
    b.onclick=function(){
      const k=b.dataset.hideMark;
      if(b.hasAttribute('data-restore-marks')){
        hideMarks.applied=hideMarks.visited=false;
      }else if(k==='applied'||k==='visited'){
        hideMarks[k]=!hideMarks[k];
      }else return;
      saveHideMarks();
      if(listPage!==1){ listPage=1; syncListPageUrl(); }
      render();
      const target=box.querySelector('[data-hide-mark="'+(k||'applied')+'"]');
      if(target) target.focus({preventScroll:true});
    };
  });
  box.querySelectorAll('[data-city-open]').forEach(function(b){
    b.onclick=function(ev){
      if(ev&&ev.preventDefault) ev.preventDefault();
      const page=b.closest('.detail-page')||box;
      const sh=page.querySelector('.dsheet'), sd=page.querySelector('.dshade');
      if(!sh) return;
      sh.hidden=false; if(sd) sd.hidden=false;
      document.body.classList.add('city-open');
      const cl=sh.querySelector('[data-city-close]'); if(cl) cl.focus();
    };
  });
  box.querySelectorAll('[data-city-close]').forEach(function(b){
    b.onclick=function(){
      const page=b.closest('.detail-page')||box;
      const sh=page.querySelector('.dsheet'), sd=page.querySelector('.dshade');
      if(sh) sh.hidden=true; if(sd) sd.hidden=true;
      document.body.classList.remove('city-open');
    };
  });
  box.querySelectorAll('.dshade').forEach(function(sd){
    sd.addEventListener('click', function(){
      const page=sd.closest('.detail-page')||box;
      const sh=page.querySelector('.dsheet');
      if(sh) sh.hidden=true; sd.hidden=true;
      document.body.classList.remove('city-open');
    });
  });
  if(DETAIL_NAME){
    if(window.__dnavSpy){ window.removeEventListener('scroll', window.__dnavSpy); window.__dnavSpy=null; }
    const _curCo=window.__detailKey||DETAIL_NAME;
    try{
      const _prow=document.querySelector('.detail-page.company-detail-row');
      const _pform=_prow&&_prow.querySelector('[data-site-form]');
      if(_pform && _pform.getAttribute('data-company')===DETAIL_NAME) renderSitePhotos(DETAIL_NAME,_pform);
    }catch(err){}
    if(window.__detailShown!==_curCo){
      window.__detailShown=_curCo;
      const _savedY=companyScrollState[_curCo+'|'+companyTab];
      const _y=(typeof _savedY==='number'&&_savedY>0)?_savedY:0;
      requestAnimationFrame(function(){ window.scrollTo(0,_y); });
    }
  }else{
    if(window.__dnavSpy){ window.removeEventListener('scroll', window.__dnavSpy); window.__dnavSpy=null; }
    window.__detailShown=null;
    window.__detailKey=null;
    try{
      const raw=sessionStorage.getItem('fair_list_scroll');
      if(raw){
        const st=JSON.parse(raw);
        if(st && st.href===location.pathname+location.search){
          sessionStorage.removeItem('fair_list_scroll');
          if(st.y>0) requestAnimationFrame(function(){ window.scrollTo(0, st.y); });
        }
      }
    }catch(err){}
  }
  if(!window.__cityEscBound){
    window.__cityEscBound=1;
    document.addEventListener('keydown', function(ev){
      if(ev.key!=='Escape') return;
      document.querySelectorAll('.detail-page .dsheet').forEach(function(sh){
        if(sh.hidden) return;
        sh.hidden=true;
        const sd=sh.parentNode?sh.parentNode.querySelector('.dshade'):null;
        if(sd) sd.hidden=true;
        document.body.classList.remove('city-open');
      });
    });
  }
  box.querySelectorAll('[data-mark]').forEach(function(b){
    b.onclick=function(ev){
      if(ev&&ev.preventDefault) ev.preventDefault();
      if(ev&&ev.stopPropagation) ev.stopPropagation();
      toggleMark(b.dataset.company||'', b.dataset.mark||'');
    };
  });
  box.querySelectorAll('[data-next]').forEach(function(b){
    b.onclick=function(){
      const t=rows.findIndex(function(r){return r.name===b.dataset.next;});
      const el=document.getElementById('tri-'+t);
      if(el){ el.scrollIntoView({behavior:'smooth',block:'start'}); el.style.outline='2px solid #0f7c63'; }
      const cur=b.closest('.row'); if(cur) cur.style.opacity='.45';
      visitedSet[b.dataset.name||'']=1;
      visited++; remainMin=Math.max(0,remainMin-1); render();
    };
  });
  box.querySelectorAll('[data-done]').forEach(function(b){
    b.onclick=function(){
      const cur=b.closest('.row'); if(cur) cur.style.opacity='.45';
      const dp=b.closest('.detail-page'); if(dp) dp.classList.add('is-done');
      visitedSet[b.dataset.name||'']=1;
      visited++; remainMin=Math.max(0,remainMin-8); render();
    };
  });
  injected=true;
}

function schedule(){ if(suppress||isMatchStart()) return; clearTimeout(timer); timer=setTimeout(render,700); }

/* #mres 出现后接管内容；同时持续监听采集端画像变化 */
(function(){
  try{
    if(DETAIL_NAME) return;
    const raw=sessionStorage.getItem('fair_list_scroll');
    if(!raw) return;
    const st=JSON.parse(raw);
    if(st && st.href===location.pathname+location.search && (st.filter==='all'||st.filter==='gap'||st.filter==='infer')) filter=st.filter;
  }catch(err){}
})();
bindDetailInteractions();
let wait;
wait=setInterval(function(){
  const box=document.getElementById('mres');
  if(!box) return;
  clearInterval(wait);
  new MutationObserver(schedule).observe(box,{childList:true,subtree:true});
  setTimeout(function(){ if(!injected && !box.innerHTML.trim()) render(); },2500);
  if(!payloadReady) refreshFromServer();
  loadEvents();                 // 场次切换：登录后有多场才显示选择器
  loadMarks();                  // 用户级「已去 / 已投递」：跨场读取，未登录回退本机
  bindFieldUI();                // 2026-12-04：关注项切换 + 现场薪酬表单（全局委托）
  loadPublishedSalary();        // 已审核的现场薪酬；变了才重绘
  setInterval(loadPublishedSalary, 60000);
  lastSig=JSON.stringify(getProfile());
  setInterval(function(){
    if(suppress) return;              /* 正在重绘时别插队，否则会和 render 互相触发 */
    const sig=JSON.stringify(getProfile());
    if(isMatchStart()){ lastSig=sig; return; }   /* 选场次页保持稳定，不被后台整页重绘 */
    if(sig!==lastSig){ lastSig=sig; render(); }
  },1200);
},200);
})();
