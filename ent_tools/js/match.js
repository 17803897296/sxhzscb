
<style>
#matchbox{margin:26px 0 60px}
#matchbox .mb-card{background:var(--surface,#fff);border:0;border-radius:18px;
 padding:24px;box-shadow:0 4px 24px rgba(0,0,0,.04)}
#matchbox h3{margin:0 0 4px;font-size:17px;font-weight:650;color:var(--ink)}
#matchbox .mb-sub{color:var(--muted);font-size:13px;margin:0 0 14px}
#matchbox textarea{width:100%;min-height:88px;border:1px solid var(--line);border-radius:10px;
 padding:10px 12px;font:13px/1.6 inherit;resize:vertical;box-sizing:border-box}
#matchbox .mb-inputs{display:flex;gap:8px;align-items:center;margin-bottom:10px}
#matchbox .mb-plus{flex:0 0 auto;width:44px;height:44px;border-radius:11px;border:1px dashed #c3cbd8;
 background:var(--bg);color:var(--accent);font-size:24px;font-weight:300;line-height:42px;text-align:center;
 cursor:pointer;user-select:none}
#matchbox .mb-plus:hover{background:var(--bg);border-color:#9db2e0}
#matchbox #murl{flex:1;height:44px;border:1px solid var(--line);border-radius:11px;padding:0 12px;
 font:13px/1.4 inherit;box-sizing:border-box}
#matchbox .chip{display:inline-flex;align-items:center;gap:6px;background:var(--bg);color:var(--accent);
 border-radius:999px;font-size:12px;padding:5px 10px;margin:0 6px 8px 0}
#matchbox .chip b{font-weight:600}
#matchbox .chip i{font-style:normal;cursor:pointer;opacity:.6}
#matchbox .chip i:hover{opacity:1}
#matchbox .mb-row{display:flex;gap:8px;margin-top:10px;flex-wrap:wrap}
#matchbox button{cursor:pointer;border:0;border-radius:9999px;padding:10px 16px;
 font:inherit;font-size:14px;line-height:1.2;font-weight:600;transition:all var(--ease,.25s cubic-bezier(.25,.1,.25,1))}
#matchbox .mb-ghost{background:var(--bg);color:var(--ink-2)}
#matchbox .mb-go{background:var(--accent);color:#fff;flex:1;min-width:160px}
#matchbox .mb-go:hover{background:var(--accent-ink)}
#matchbox .mb-fast{background:var(--bg);color:var(--ink-2)}
#matchbox .mb-fast:hover{background:#eeebf8}
#matchbox .mb-view{background:#fff;color:var(--ink-2);border:1px solid var(--line)}
#matchbox .mb-view:hover{background:var(--bg)}
#matchbox .mb-view:disabled{background:var(--bg);color:var(--muted);border-color:var(--line);cursor:not-allowed}
#mcontentsdialog{width:min(900px,calc(100vw - 32px));max-height:min(86vh,900px);padding:0;
 border:1px solid rgba(53,64,111,.12);border-radius:20px;box-shadow:0 8px 32px rgba(53,64,111,.12);
 background:rgba(255,255,255,.72);backdrop-filter:blur(20px) saturate(180%);color:#17233b}
#mcontentsdialog::backdrop{background:rgba(29,29,31,.19)}
#mcontentsdialog .mc-head{position:sticky;top:0;z-index:2;display:flex;align-items:flex-start;
 gap:14px;padding:24px;background:rgba(255,255,255,.72);backdrop-filter:blur(20px) saturate(180%);border-bottom:1px solid rgba(53,64,111,.12)}
#mcontentsdialog .mc-head h3{margin:0;font-size:18px}
#mcontentsdialog .mc-head p{margin:4px 0 0;color:var(--muted);font-size:12.5px}
#mcontentsdialog .mc-close{margin-left:auto;width:34px;height:34px;border:0;border-radius:9px;
 background:var(--bg);color:var(--ink-2);font-size:20px;line-height:1;cursor:pointer}
#mcontentsdialog .mc-body{padding:24px;overflow:auto;max-height:calc(86vh - 86px)}
#mcontentsdialog .mc-sum{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:24px}
#mcontentsdialog .mc-stat{background:var(--bg);border:1px solid var(--line);border-radius:9px;
 padding:7px 10px;font-size:12.5px;color:var(--ink-2)}
#mcontentsdialog .mc-stat b{color:var(--ink)}
#mcontentsdialog .mc-section{margin-top:18px}
#mcontentsdialog .mc-section h4{margin:0 0 8px;font-size:13px;color:var(--ink-2)}
#mcontentsdialog .mc-list{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:24px}
#mcontentsdialog .mc-item{border-radius:16px;padding:24px;min-width:0;
 background:#fff;box-shadow:0 4px 24px rgba(0,0,0,.04);font-size:13px;line-height:1.55}
#mcontentsdialog .mc-item-head{display:flex;gap:8px;align-items:baseline;justify-content:space-between}
#mcontentsdialog .mc-item-head b{font-weight:650;color:var(--ink)}
#mcontentsdialog .mc-badge{flex:none;border-radius:999px;padding:2px 8px;font-size:11px;
 background:var(--bg);color:var(--ink-2)}
#mcontentsdialog .mc-badge.ok{background:var(--ok-soft);color:var(--ok)}
#mcontentsdialog .mc-badge.warn{background:var(--warn-soft);color:var(--warn)}
#mcontentsdialog .mc-meta{color:var(--muted);font-size:12px;margin-top:3px}
#mcontentsdialog .mc-jobs{color:var(--ink-2);font-size:12px;margin-top:5px}
#mcontentsdialog .mc-empty{color:var(--muted);font-size:12.5px;padding:8px 0}
#mres{margin-top:24px}
.work-title{margin:0;color:var(--ink);font-size:clamp(25px,3.2vw,34px);font-weight:700;line-height:1.24;letter-spacing:-.035em}
.work-intro{margin:7px 0 0;color:var(--muted);font-size:14px;line-height:1.65}
.work-title-icon{display:inline-grid;place-items:center;width:38px;height:38px;vertical-align:middle;margin-right:12px;
 border-radius:12px;background:#eae6fd;color:#594da1}
.work-title-icon svg{width:20px;height:20px;fill:none;stroke:currentColor;stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round}
.rank-heading,.company-report-nav,.report-neighbors,.company-report-nav a,.rank-sorts{display:flex;align-items:center}
.rank-heading{justify-content:space-between;align-items:flex-end;flex-wrap:wrap;gap:16px;margin-bottom:20px}
.work-intro strong{color:var(--ink-2)}
.rank-sorts{background:#eaeaf4;border:1px solid var(--line);border-radius:12px;padding:3px;gap:2px;max-width:100%}
#matchbox .rank-sorts button{border-radius:9px;background:transparent;color:var(--ink-2);font-size:13px;padding:9px 12px}
#matchbox .rank-sorts button:hover{background:rgba(255,255,255,.62)}
#matchbox .rank-sorts button[aria-pressed=true]{color:#fff;background:#434fc0;box-shadow:0 2px 5px #25275522}
.company-report-nav{justify-content:space-between;gap:6px;flex-wrap:wrap;padding:5px 8px;margin:0 0 14px;
 background:var(--surface);border:1px solid var(--line);border-radius:14px}
.company-report-nav a{gap:8px;justify-content:center;min-height:36px;padding:0 12px;border-radius:9px;
 font-weight:650;font-size:13px;color:var(--ink-2);text-decoration:none}
.report-neighbors{gap:4px;margin-left:auto}
.report-position{font-size:12px;white-space:nowrap;color:var(--muted);padding:0 10px;font-variant-numeric:tabular-nums}
.report-position strong{color:var(--ink)}
.company-report-nav a:hover{color:var(--accent-ink);background:var(--accent-soft)}
.company-report-nav [rel=next]{background:#eeeffc;color:#3e46a7}
.chevron-left,.rank-chevron{display:inline-block;flex:none;width:7px;height:7px;border:solid currentColor;
 border-width:1.7px 1.7px 0 0;transform:rotate(45deg)}
.chevron-left{transform:rotate(-135deg)}
.company-report-nav a:focus-visible,#matchbox .rank-sorts button:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
#mres .tier{margin-bottom:24px}
#mres .tier-h{display:flex;align-items:baseline;gap:8px;margin:0 0 10px;
 font-size:13px;font-weight:650;letter-spacing:.3px}
#mres .tier-h em{font-style:normal;font-weight:400;color:var(--muted);font-size:12px}
#mres .t1 .tier-h{color:var(--ok)}
#mres .t2 .tier-h{color:var(--accent)}
#mres .t3 .tier-h{color:var(--muted)}
#mres .t4 .tier-h{color:var(--muted)}
#mres .row{background:#fff;border-radius:18px;min-width:0;
 padding:24px;margin-bottom:24px;box-shadow:0 4px 24px rgba(0,0,0,.04)}
#mres div.tier{display:grid;grid-template-columns:minmax(0,1fr);gap:24px}
#mres div.tier > .tier-h{grid-column:1/-1;margin:0}
#mres div.tier > .row{margin-bottom:0}
#mres .rank-list{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px 14px;margin:0 0 22px}
#mres .row[data-detail]{display:flex;align-items:center;margin:0;min-width:0;cursor:pointer;text-decoration:none;
 border:1px solid var(--line);border-radius:16px;box-shadow:none;transition:transform var(--ease),box-shadow var(--ease)}
#mres .row[data-detail] .rowhead{width:100%;align-items:center}
#mres .row[data-detail]:hover{transform:translateY(-2px);box-shadow:0 8px 28px rgba(53,64,111,.12)}
#mres .row[data-detail]:active{transform:translateY(0)}
#mres .row[data-detail]:focus-visible{outline:2px solid #4966d8;outline-offset:2px}
@media(min-width:740px){#mres div.tier{grid-template-columns:repeat(2,minmax(0,1fr))}}
#mres .rowhead{display:flex;align-items:flex-start;gap:14px}
#mres .rowhead .nm{flex:1;min-width:0}
#mres .rowhead .nm b{display:block;font-size:15px;font-weight:650;color:#17233b;overflow-wrap:anywhere}
#mres .rowhead .nm .meta{display:block;font-size:12px;color:var(--muted);margin-top:4px;line-height:1.65}
#mres .rowhead .nm .line{display:block;font-size:12px;color:var(--muted);margin-top:2px;line-height:1.6}
#mres .rowhead .nm .hits{display:block;font-size:12px;color:var(--ok);margin-top:4px;line-height:1.65}
#mres .rowhead .nm .misses{display:block;font-size:11.5px;color:var(--muted);margin-top:2px;line-height:1.6}
#mres .rowhead .sc{flex:none;font-size:21px;font-weight:700;color:var(--ink);
 font-variant-numeric:tabular-nums;text-align:right;line-height:1.15}
#mres .rowhead .sc em{display:block;font-size:10px;font-style:normal;color:var(--muted);
 font-weight:400;margin-top:2px}
#mres .rank-label{font-size:12px;font-weight:650;font-variant-numeric:tabular-nums;color:var(--muted)}
#mres .rank-meta{display:block;margin-top:5px;font-size:12px;color:#52617b;line-height:1.6}
#mres .rank-list .rank-chevron{color:#79849d}
#mres .rank-list .rank-standard{grid-column:1/-1;min-height:56px;padding:9px 20px;border-radius:12px}
#mres .rank-standard .nm{display:flex;align-items:center;gap:15px}
#mres .rank-standard .rank-label{flex:none;min-width:44px}
#mres .rank-standard .sc{font-size:18px}
#mres .rank-list .rank-top{min-height:108px;padding:16px 20px;background:#f0eafa;border-color:#e1d8f5}
#mres .rank-list .rank-2{background:#eaf1ff;border-color:#d6e3f9}
#mres .rank-top .rank-label{display:inline-block;margin-bottom:5px;color:#574487}
#mres .rank-top .sc{color:#554180;font-size:28px;letter-spacing:-.035em}
#mres .rank-2 .rank-label,#mres .rank-2 .sc{color:#355593}
#mres .rank-list .rank-1{grid-column:1/-1;min-height:132px;padding:22px 26px;isolation:isolate;overflow:hidden;position:relative;
 border-color:transparent;background:linear-gradient(110deg,#292d68,#394393 56%,#535ac3);box-shadow:0 5px 16px #373e961c}
#mres .rank-1::before{content:"";position:absolute;z-index:-1;inset:0;pointer-events:none;
 background:radial-gradient(ellipse 64% 220% at 37% -55%,transparent 76%,#ffffff16 76.3%,transparent 76.7%,transparent 84%,#ffffff16 84.3%,transparent 84.7%,transparent 92%,#ffffff16 92.3%,transparent 92.7%)}
#mres .rank-1 .rank-label{color:#fff;background:#ffffff22;border-radius:6px;padding:2px 8px}
#mres .rank-1 .nm b{color:#fff;font-size:clamp(20px,2.5vw,27px);font-weight:700;letter-spacing:-.025em}
#mres .rank-1 .sc{color:#fff;font-size:clamp(33px,5vw,48px)}
#mres .rank-1 .rank-meta,#mres .rank-1 .sc em,#mres .rank-1 .rank-chevron{color:#e2e6ff}
#mres .rank-top .sc em{font-size:11px;letter-spacing:0}
#mres .rank-empty{padding:24px;border-radius:16px;background:var(--surface)}
#mres .calc{margin-top:16px;padding:16px;background:var(--bg);
 border-radius:16px;font-size:11.8px;color:var(--ink-2);line-height:1.75}
#mres .calc b{color:var(--ink)}
#mres .calc .calc-sub{margin-top:3px;color:var(--muted)}
#mres .calc details{margin-top:6px}
#mres .calc details>summary{font-size:11.8px}
#mres .jobbox details>summary{line-height:1.7}
#mres .calc summary{cursor:pointer;color:var(--accent);font-size:11.5px;font-weight:600}
/* 2026-12-04：现场重点 + 现场薪酬回流。只展示不打分，配色沿用报告的蓝灰系。 */
#mres .core{margin-top:16px;padding:24px;background:#f7f6fc;border-radius:16px;font-size:12px;color:#3b4b65}
#mres .core-h{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
#mres .core-h>b{font-size:12.5px;color:var(--ink)}
#mres .focus-chips{display:flex;gap:5px}
#mres .fchip{padding:1px 8px;border-radius:999px;border:1px solid var(--line);background:#fff;
 color:var(--muted);font-size:11px;cursor:pointer;line-height:1.7}
#mres .fchip.on{background:var(--accent-soft);border-color:#b9cdf5;color:var(--accent);font-weight:600}
#mres .fbtn{margin-left:auto;padding:2px 9px;border-radius:6px;border:1px solid var(--line);
 background:#fff;color:var(--accent);font-size:11.5px;cursor:pointer}
#mres .fbtn:hover{background:var(--bg)}
#mres .core-row{display:flex;align-items:baseline;gap:8px;margin-top:7px;flex-wrap:wrap}
#mres .core-row span em{font-style:normal;color:var(--muted);font-size:10.5px;margin-left:4px}
#mres .core-row b{min-width:32px;color:var(--ink);font-weight:600}
#mres .core-row span{flex:1;min-width:0;color:var(--ink-2);line-height:1.6}
#mres .core-row i{font-style:normal;font-size:10.5px;padding:0 6px;border-radius:999px;
 background:var(--bg);color:var(--muted);white-space:nowrap}
#mres .core-row i.ok{background:var(--ok-soft);color:var(--ok)}
#mres .core-row i.ask{background:var(--warn-soft);color:var(--warn)}
#mres .core-more{margin-top:7px;font-size:11px;color:var(--muted);line-height:1.65}
#mres .focus-recs{margin-top:8px;padding-top:8px;border-top:1px dashed var(--line)}
#mres .focus-sub{font-size:11.5px;color:var(--muted);font-weight:600}
#mres .frec{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap;margin-top:5px}
#mres .frec b{font-size:13px;color:var(--ink)}
#mres .frec span{font-size:11.5px;color:var(--ink-2)}
#mres .frec i{font-style:normal;font-size:10.5px;color:var(--muted)}
#mres .fform{margin-top:9px;padding:10px;background:#fff;border:1px solid var(--line);border-radius:8px}
#mres .fform .frow{display:flex;gap:10px;flex-wrap:wrap;margin-top:6px}
#mres .fform .frow:first-child{margin-top:0}
#mres .fform label{flex:1;min-width:150px;display:flex;flex-direction:column;gap:3px;
 font-size:11px;color:var(--muted)}
#mres .fform input,#mres .fform select{font-size:12px;padding:4px 6px;border:1px solid var(--line);
 border-radius:6px;color:var(--ink);background:var(--bg)}
#mres .fform .fsub{align-items:center;gap:8px}
#mres .fform button[type=submit]{padding:4px 12px;border-radius:6px;border:1px solid var(--accent);
 background:var(--accent);color:#fff;font-size:12px;cursor:pointer}
#mres .fform button[type=submit][disabled]{opacity:.6;cursor:default}
#mres .fform button[type=button]{padding:4px 10px;border-radius:6px;border:1px solid var(--line);
 background:#fff;color:var(--muted);font-size:12px;cursor:pointer}
#mres .fform .fmsg{font-size:11px;color:var(--warn)}
@media (max-width:640px){
 #mres .core{padding:10px 11px}
 #mres .fbtn{margin-left:0}
 #mres .fform .frow{flex-direction:column;gap:6px}
}
#mres .jobbox{margin-top:8px;border-top:1px dashed var(--line);padding-top:8px;font-size:12px}
#mres .jobbox summary{cursor:pointer;color:var(--accent);font-weight:600;line-height:1.7}
#mres .jobbox .job{margin-top:12px;padding:14px;background:var(--bg);border-radius:12px}
#mres .jobbox .job-h{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap}
#mres .jobbox .job-h b{font-size:12.5px;color:var(--ink)}
#mres .jobbox .job-h span{font-size:11px;color:var(--muted)}
#mres .jobbox .job-req{margin-top:3px;font-size:11.5px;color:var(--muted);line-height:1.7}
#mres .jobbox .job-empty{color:var(--muted);line-height:1.7}
#mres .jobbox .jobfill{margin-left:8px;border:1px solid var(--line);background:#fff;
 color:var(--accent);border-radius:6px;padding:2px 9px;font-size:11.5px;cursor:pointer}
#mres .jobbox .jobfill:hover{border-color:var(--accent)}
#mres .jobbox .jobfill:disabled{opacity:.6;cursor:default}
#mres .note{font-size:12px;color:var(--muted);margin-top:14px;line-height:1.75}
#mres .row:not([data-detail]) .rowhead .nm > b:first-child{font-size:22px;letter-spacing:-.02em}
#mres .company-report-nav ~ .row > .rowhead{padding-bottom:16px;border-bottom:1px solid var(--line)}
#mres .company-report-nav ~ .row > .rowhead .sc{padding:10px 14px;border-radius:12px;background:#eeeffc;color:#424b9e;font-size:26px}
#mres .rowhead .nm .meta{display:flex;align-items:center;flex-wrap:wrap;gap:6px 10px;margin-top:10px}
#mres .rowhead .nm .meta b{display:inline;font-size:inherit}
#mres .rowhead .nm .meta .booth{padding:2px 8px;border-radius:9999px;background:var(--bg);color:var(--ink)}
#mres .rowhead .nm .hits{margin-top:8px}
#mres .row:has(> .d-sec){display:grid;grid-template-columns:minmax(0,1fr);gap:24px}
#mres .row:has(> .d-sec)>*{grid-column:1/-1;min-width:0;margin-top:0}
#mres .d-sec{padding:24px;border-radius:16px;background:var(--bg)}
#mres .d-sec-h{margin-bottom:12px;font-size:15px;font-weight:700;letter-spacing:-.02em}
#mres .d-sec-h em{font-weight:400;font-size:12px;color:var(--muted);font-style:normal;margin-left:6px}
#mres .rd svg{display:block;max-width:100%;height:auto;margin:auto}
#mres .rd .lg,#mres .ask-empty{font-size:12px;color:var(--ink-2)}
#mres .rd .lg i{display:inline-block;width:6px;height:6px;border-radius:50%;margin-right:5px}
#mres .ask{display:grid;grid-template-columns:auto minmax(0,1fr);gap:8px;align-items:baseline;font-size:13px;line-height:1.6}
#mres .ask+.ask{margin-top:8px}
#mres .d-kv{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,180px),1fr));gap:12px;margin:12px 0}
#mres .d-kv > div{display:grid;gap:4px;padding:12px;border-radius:11px;background:var(--bg)}
#mres .d-fold{border-top:1px solid var(--line);padding-top:10px}
#mres .d-fold summary em{font-size:11px;font-style:normal;color:var(--muted);margin-left:6px}
#sem-note{
  top:auto!important;bottom:12px;width:max-content;max-width:min(520px,calc(100% - 24px))!important;
  background:rgba(250,248,255,.88)!important;color:#3b4b65!important;
  backdrop-filter:blur(20px) saturate(180%);border:1px solid rgba(53,64,111,.12);
  border-radius:12px!important;box-shadow:0 4px 24px rgba(0,0,0,.04)!important;pointer-events:none;
}
/* v11.1 报告模式（?detail=企业名 / ?report=1）：只显示报告，不跑采集问卷 */
body.report-only .chat-head,
body.report-only #composer{display:none}
body.report-only .chat-wrap{max-width:1160px}
body.report-only #chat{padding-top:0}
body.report-only #mres{margin-top:0}
body.report-only #matchbox{margin:0 0 40px}
body.report-only #matchbox>.mb-card{padding:0;background:transparent;box-shadow:none}
body.report-only #matchbox > .mb-card > h3,
body.report-only #matchbox .mb-sub,
body.report-only #matchbox .mb-inputs,
body.report-only #matchbox #mfilelist,
body.report-only #matchbox #mnames,
body.report-only #matchbox .mb-row,
body.report-only #matchbox #mhint,
body.report-only #matchbox #mthink,
body.report-only #matchbox #mstat{display:none}
@media(min-width:740px){
 #mres .row:has(> .d-sec + .d-sec){grid-template-columns:repeat(2,minmax(0,1fr))}
 #mres .row:has(> .d-sec + .d-sec)>.d-sec{grid-column:auto}
}
@media(max-width:640px){
 #mres .rank-list{grid-template-columns:minmax(0,1fr)}
 #mres .rank-list .rank-top{min-height:82px;padding:14px 16px}
 #mres .rank-list .rank-1{min-height:108px}
 #mres .rank-list .rank-standard{padding:9px 14px}
 #mres .rank-standard .nm{gap:8px}
 #mres .rank-list .rowhead{gap:9px}
 .company-report-nav a{min-width:44px;min-height:44px}
 #matchbox .rank-sorts button{padding:8px 9px;min-height:40px}
 #mres .row,#mres .core,#mres .d-sec,#mcontentsdialog .mc-item{padding:18px}
 #mres div.tier,#mcontentsdialog .mc-list{gap:16px}
 #mcontentsdialog .mc-head,#mcontentsdialog .mc-body{padding:18px}
}
@media(max-width:420px){
 .company-report-nav .neighbor-label{display:none}
 .report-position{padding:0 4px}
 #mres .company-report-nav ~ .row > .rowhead .sc{padding:6px 8px;font-size:20px}
 #mres .rank-top .rowhead{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:4px 8px}
 #mres .rank-top .rank-chevron{display:none}
}
@media(prefers-reduced-motion:reduce){
 #mres .row[data-detail]{transition:none}
 #mres .row[data-detail]:hover{transform:none}
}


/* 只作用于岗位匹配榜单，不影响企业详情和外层工作台。 */
#matchbox #mres .rank-heading { display:flex; align-items:center; justify-content:flex-start; margin:0 0 22px; border-bottom:1px solid #dce0eb; }
#matchbox #mres .rank-sorts { display:flex; align-items:center; gap:28px; padding:0; border:0; border-radius:0; background:transparent; }
#matchbox #mres .rank-sorts button { appearance:none; border:0; border-bottom:3px solid transparent; border-radius:0; background:transparent; color:#64748b; font:inherit; font-size:16px; font-weight:650; line-height:1.4; padding:12px 2px 14px; white-space:nowrap; cursor:pointer; }
#matchbox #mres .rank-sorts button:hover { color:#454fc2; background:transparent; }
#matchbox #mres .rank-sorts button[aria-pressed="true"] { color:#454fc2; border-bottom-color:#454fc2; background:transparent; box-shadow:none; }
#matchbox #mres .rank-list { display:grid !important; grid-template-columns:minmax(0,1fr); gap:12px; margin:0; padding:0; }
#matchbox #mres .rank-list > a.row { display:block !important; position:relative; box-sizing:border-box; grid-column:1 / -1; min-width:0; margin:0 !important; padding:12px 20px; border:1px solid #dfe3ee; border-radius:12px; background:#fff; color:#17233b; text-decoration:none; box-shadow:none; overflow:hidden; transition:transform .18s ease,box-shadow .18s ease,border-color .18s ease; }
#matchbox #mres .rank-list > a.row:hover { transform:translateY(-2px); box-shadow:0 6px 20px #303d7210; border-color:#aab7e4; }
#matchbox #mres .rank-list > a.row:focus-visible { outline:2px solid #4966d8; outline-offset:3px; }
#matchbox #mres .rank-list > a.row .rowhead { display:flex !important; position:relative; z-index:1; align-items:center; justify-content:space-between; gap:16px; margin:0; padding:0; min-width:0; background:none; border:0; }
#matchbox #mres .rank-list > a.row .nm { display:flex !important; flex-direction:column; align-items:flex-start; gap:6px; flex:1; min-width:0; margin:0; padding:0; }
#matchbox #mres .rank-list > a.row .nm > b { display:block; flex:none; min-width:0; margin:0; font-size:15px; font-weight:700; color:inherit; line-height:1.5; overflow-wrap:anywhere; white-space:normal; }
#matchbox #mres .rank-list > a.row .rank-label { display:inline-flex; position:relative; align-items:center; justify-content:center; flex:0 0 32px; align-self:center; width:32px; height:36px; min-width:0; margin:0; padding:0; border:0; border-radius:0; background:transparent; color:#64748b; font-size:18px; font-weight:700; font-variant-numeric:tabular-nums; line-height:1; white-space:nowrap; }
/* 仅显示分数数字，不显示“排序分”标签。 */
#matchbox #mres .rank-list > a.row .sc { display:block !important; flex:none; min-width:46px; margin:0; padding:0; color:inherit; font-size:22px; font-weight:750; line-height:1.15; text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; }
#matchbox #mres .rank-list > a.row .sc em { display:none !important; }
#matchbox #mres .rank-list > a.row.rank-1 .sc { font-size:48px; color:#454fc2; }
#matchbox #mres .rank-list > a.row.rank-1 .rank-chevron { color:#6876a2; }
#matchbox #mres .rank-list > a.row.rank-2 .sc { font-size:34px; color:#355992; }
#matchbox #mres .rank-list > a.row.rank-3 .sc { font-size:34px; color:#604b91; }
@media(max-width:640px) { #matchbox #mres .rank-list > a.row.rank-1 .sc { font-size:36px; } #matchbox #mres .rank-list > a.row.rank-2 .sc,#matchbox #mres .rank-list > a.row.rank-3 .sc { font-size:28px; } }
#matchbox #mres .rank-list > a.row .rank-chevron { display:block !important; flex:0 0 8px; width:8px; height:8px; margin:0 3px 0 0; border:solid currentColor; border-width:0 2px 2px 0; background:none; transform:rotate(-45deg); opacity:.65; }
#matchbox #mres .rank-list > a.row .rank-chevron::before, #matchbox #mres .rank-list > a.row .rank-chevron::after { content:none; }
#matchbox #mres .rank-list > a.row.rank-top { padding:16px 24px; min-height:106px; border-radius:16px; }
#matchbox #mres .rank-list > a.row.rank-top .rowhead { height:100%; }
#matchbox #mres .rank-list > a.row.rank-top .nm { flex-direction:column; align-items:flex-start; justify-content:center; gap:6px; }
#matchbox #mres .rank-list > a.row.rank-top .rank-label { align-self:center; }
#matchbox #mres .rank-list > a.row.rank-top .nm > b { flex:none; font-size:18px; }
#matchbox #mres .rank-list > a.row .rank-meta { display:flex; flex-wrap:wrap; align-items:center; gap:6px 8px; margin:0; color:#64748b; opacity:1; font-size:13px; font-weight:400; line-height:1.6; }
#matchbox #mres .rank-list > a.row.rank-1 { grid-column:1 / -1; min-height:132px; padding:20px 24px; border-color:#d6dcf8; color:#17233b; background:linear-gradient(115deg,#edf2ff,#f0ebff); }
#matchbox #mres .rank-list > a.row.rank-1::before { content:none; }
#matchbox #mres .rank-list > a.row.rank-1 .nm > b { font-size:24px; }
#matchbox #mres .rank-list > a.row.rank-2 { grid-column:1 / -1; background:linear-gradient(115deg,#eaf2fd,#e3edfb); border-color:#d1dff4; }
#matchbox #mres .rank-list > a.row.rank-3 { grid-column:1 / -1; background:linear-gradient(115deg,#f0ebfc,#eae5f9); border-color:#ded5f0; }

/* 前三项以金、银、铜六边形徽章包住序号。 */
#matchbox #mres .rank-list > a.row.rank-top .rank-label { gap:0; border-radius:0; clip-path:polygon(50% 0,95% 25%,95% 75%,50% 100%,5% 75%,5% 25%); color:#fff; text-shadow:0 1px 2px #4f391755; }
#matchbox #mres .rank-list > a.row.rank-top .rank-label::before { content:""; position:absolute; inset:2px; width:auto; height:auto; clip-path:inherit; background:linear-gradient(140deg,#ffffff55,transparent 65%); -webkit-mask:none; mask:none; pointer-events:none; }
#matchbox #mres .rank-list > a.row.rank-1 .rank-label { background:linear-gradient(135deg,#f6cc73,#ce861b); }
#matchbox #mres .rank-list > a.row.rank-2 .rank-label { background:linear-gradient(135deg,#d9dde8,#9299ac); }
#matchbox #mres .rank-list > a.row.rank-3 .rank-label { background:linear-gradient(135deg,#e7bfa5,#b77b5c); }
#matchbox #mres .rank-list > a.row.rank-standard { min-height:50px; }
#matchbox #mres .rank-list > a.row.rank-standard .rank-label { min-width:0; }

@media(max-width:640px) {
 #matchbox #mres .rank-list { grid-template-columns:minmax(0,1fr); gap:10px; }
 #matchbox #mres .rank-list > a.row.rank-2,#matchbox #mres .rank-list > a.row.rank-3 { grid-column:1 / -1; }
 #matchbox #mres .rank-list > a.row.rank-top { padding:16px; min-height:106px; }
 #matchbox #mres .rank-list > a.row.rank-1 .nm > b { font-size:18px; }
 #matchbox #mres .rank-list > a.row .rowhead { gap:10px; }
 #matchbox #mres .rank-list > a.row .rank-label { flex-basis:28px; width:28px; height:32px; padding:0; font-size:16px; }
 #matchbox #mres .rank-list > a.row.rank-1 .sc { font-size:32px; }
 #matchbox #mres .rank-list > a.row .nm { gap:10px; }
 #matchbox #mres .rank-sorts { gap:24px; }
 #matchbox #mres .rank-sorts button { padding:10px 2px 12px; font-size:15px; }
}
#matchbox #mres .rank-list .rank-fit { display:inline-flex; align-items:center; vertical-align:middle; margin:0; padding:2px 8px; border:1px solid; border-radius:6px; font-size:11px; font-weight:600; line-height:1.6; letter-spacing:0; white-space:nowrap; }
#matchbox #mres .rank-list .rank-fit-0 { color:#126443; background:#e6f4ec; border-color:#bce3cf; }
#matchbox #mres .rank-list .rank-fit-1 { color:#875715; background:#fff3d9; border-color:#ead3a5; }
#matchbox #mres .rank-list .rank-fit-2 { color:#3659a6; background:#edf2ff; border-color:#c8d6f5; }
#matchbox #mres .rank-list .rank-fit-3 { color:#596579; background:#f0f2f6; border-color:#d6dce5; }
@media(prefers-reduced-motion:reduce) { #matchbox #mres .rank-list > a.row { transition:none; } }

/* 「已去 / 已投递」标记按钮：与卡片层级同用一套 token，不抢占主信息 */
#mres .mkbtns{display:flex;flex-wrap:wrap;gap:4px;align-items:center;margin-top:6px}
#mres .mkbtn{font:inherit;font-size:11px;line-height:1.5;padding:2px 8px;border-radius:999px;
 border:1px solid var(--line);background:var(--surface);color:var(--muted);cursor:pointer;white-space:nowrap}
#mres .mkbtn:hover{border-color:#b9c8e9;color:var(--accent);background:var(--accent-soft)}
#mres .mkbtn.on{background:var(--accent-soft);border-color:#b9cdf5;color:var(--accent-ink);font-weight:600}
#mres .mkbtn[data-mark="visited"].on{background:var(--ok-soft);border-color:#bfe0cd;color:var(--ok)}
#mres .mkbtn:disabled{opacity:.5;cursor:wait}
#mres .rank-list .mkbtns{margin-top:4px}
#mres .rank-heading .rank-title{font-size:22px;font-weight:750;color:var(--ink);line-height:1.3;margin:0 0 12px}
#mres .rank-actions{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
#mres .rank-actions .btn{min-height:34px;padding:6px 12px;font-size:12.5px;border-radius:999px}
#matchbox #mres .rank-heading{justify-content:space-between;align-items:flex-end;gap:10px 16px;flex-wrap:wrap}
#matchbox #mres .rank-heading>div:first-child{min-width:0}
#matchbox #mres .rank-heading .rank-sorts{margin-top:0}
body.report-only .footer{display:none}
body.report-only #mres .row>.rowhead{padding-bottom:16px;border-bottom:1px solid var(--line)}
</style>

<script>
/* ── 与 page 一致的企业数据 ─────────────────────────────────────── */
const COMPANIES = __COMPANIES__;
const BUILTIN_NAMES = __NAMES__;
let POOL = COMPANIES.slice();

/* 排序对象 = 当前名单。
   名单从哪来：用户自己录/上传的名单优先，没录就是内置名单（__NAMES__，即库里这批企业）。
   以前直接把 POOL 丢给 match()，而 POOL 是「内置企业 + 这次补到的」，
   于是录取名单以外的企业一直混在榜里——换一场双选会，学生看到的榜还掺着上一场的公司。
   现在按名单逐个取画像，取不到就给一条「尚未采集」占位，照样进「资料不全」层，
   不会被悄悄丢掉。 */
function rosterStub(name){
  return { id: "roster-" + name, name: name, city: "未知", province: "",
           nature: "未知", industry: "未知", jobs: [], jobSource: "未知",
           roster_stub: true };
}

function rosterPool(names){
  const byName = new Map();
  POOL.forEach(c => { if (c && c.name) byName.set(c.name, c); });
  const pool = [];
  names.forEach(n => {
    const c = byName.get(n);
    if (c) { pool.push(c); byName.delete(n); return; }
    pool.push(rosterStub(n));
  });
  return pool;
}

const DIM_KEYS = ["salary","stability","growth","autonomy","impact","balance"];
const DIM_LABEL = { salary:"薪资", stability:"稳定", growth:"成长",
                    autonomy:"自主", impact:"影响", balance:"平衡" };
const NATURE_LEVEL = { "央企":1.0, "事业单位":1.0, "国企":0.9, "合资":0.6, "外企":0.5, "民企":0.35 };
const DIM_RULES = {
  growth:   [["培训","导师","带教","晋升","轮岗","成长","培养"], []],
  autonomy: [["自主","独立负责","独立完成","牵头"], ["协助","配合","执行上级"]],
  impact:   [["影响","服务客户","价值","成果应用"], []],
  balance:  [["双休","不加班","弹性","八小时","8小时"], ["倒班","轮班","长期出差","驻场"]]
};
const clamp01 = x => Math.max(0, Math.min(1, x));

function weightsOf(prof){
  const raw = (prof && prof.values) || {};
  const vals = {}; let total = 0;
  DIM_KEYS.forEach(k => { vals[k] = Math.max(0, Number(raw[k]) || 0); total += vals[k]; });
  if (total <= 0){ const even = Math.floor(100 / DIM_KEYS.length);
    DIM_KEYS.forEach(k => vals[k] = even); return { vals, uncollected: true }; }
  return { vals, uncollected: false };
}

function dimScores(c){
  const jobs = c.jobs || [];
  const text = jobs.map(j => j.requirements || "").join(" ");
  const salaryText = jobs.map(j => j.salary || "").join(" ");
  const out = { stability: NATURE_LEVEL[c.nature] ?? 0.5 };
  const notes = {
    stability: c.nature && NATURE_LEVEL[c.nature] != null
      ? "企业性质：" + c.nature + " → " + NATURE_LEVEL[c.nature].toFixed(2)
      : "企业性质未知，按中性分 0.50"
  };

  if (!salaryText || salaryText === "未知") {
    out.salary = 0.5;
    notes.salary = "岗位薪资未知，按中性分 0.50";
  } else if (/\d/.test(salaryText)) {
    out.salary = 1.0;
    notes.salary = "岗位薪资写明数字 → 1.00";
  } else {
    out.salary = 0.6;
    notes.salary = "岗位薪资只写「" + salaryText.slice(0, 12) + "」→ 0.60";
  }

  Object.keys(DIM_RULES).forEach(dim => {
    const [pos, neg] = DIM_RULES[dim];
    if (!text) {
      out[dim] = 0.5;
      notes[dim] = "没有岗位描述，按中性分 0.50";
      return;
    }
    const posHits = pos.filter(k => text.includes(k));
    const negHits = neg.filter(k => text.includes(k));
    let s = 0.5;
    let why = "岗位描述未命中关键词，按中性分 0.50";
    if (posHits.length) { s = 1.0; why = "命中「" + posHits.join("、") + "」→ 1.00"; }
    if (negHits.length) { s = 0.1; why = "命中反向词「" + negHits.join("、") + "」→ 0.10"; }
    out[dim] = s;
    notes[dim] = why;
  });
  return { scores: out, notes };
}

function baseOf(prof, c){
  const regions = Array.isArray(prof.region) ? prof.region
                : String(prof.region || "").split(/[、/，,\s]+/).filter(Boolean);
  const city = String(c.city || "未知");
  let cityPart = 0.6;
  let cityNote = "未填期望城市，按中性分 0.60";
  if (city === "未知") {
    cityNote = "企业城市未知，按中性分 0.60";
  } else if (regions.includes("不限")) {
    cityNote = "期望城市不限，按中性分 0.60";
  } else if (regions.length) {
    const hit = regions.find(r => r && (city.includes(r) || r.includes(city)));
    cityPart = hit ? 1.0 : 0;
    cityNote = hit ? "在期望城市「" + hit + "」→ 1.00" : "不在期望城市（企业城市：" + city + "）→ 0.00";
  }

  const words = String(prof.direction_interest || "").split(/[、/，,\s]+/).filter(w => w.length >= 2);
  const jobs = c.jobs || [];
  const blob = jobs.map(j => (j.title || "") + (j.requirements || "")).join(" ");
  let dirPart;
  let dirNote;
  let dirHits = [];
  if (!words.length) {
    dirPart = 0.5;
    dirNote = "未填期望方向，按中性分 0.50";
  } else if (!jobs.length) {
    dirPart = 0.3;
    dirNote = "没有岗位资料，方向只能按 0.30";
  } else {
    dirHits = words.filter(w => blob.includes(w));
    dirPart = clamp01(dirHits.length / words.length * 1.5);
    dirNote = dirHits.length
      ? "岗位命中方向词「" + dirHits.join("、") + "」→ " + dirPart.toFixed(2)
      : "岗位描述没有命中方向词「" + words.join("、") + "」→ 0.00";
  }

  const jobWithUrgency = jobs.find(j => ["高","中","低"].includes(j.urgency));
  const u = jobWithUrgency ? jobWithUrgency.urgency : "";
  const urgPart = { "高":1.0, "中":0.6, "低":0.2 }[u] ?? 0.4;
  const urgNote = u
    ? "岗位标注紧急度「" + u + "」→ " + urgPart.toFixed(2)
    : "岗位未标注紧急度，按 0.40";

  return {
    base: 40*cityPart + 35*dirPart + 25*urgPart,
    cityPart, dirPart, urgPart, cityNote, dirNote, urgNote, dirHits
  };
}

function profileFromDoc(doc){
  const a = (doc && doc.answers) || {};
  const f = (doc && doc.fair) || {};
  const id = (doc && doc.identity) || {};
  return {
    region: a.region || "", home_city: f.home_city || "",
    direction_interest: a.direction_interest || "",
    major_fit: a.major_fit || "不限专业，都看看",
    values: a.values || {}, target_company_types: f.target_company_types || [],
    stage_detail: f.stage_detail || "", major: id.major || ""
  };
}

const shortNote = s => String(s || "").replace(/\s*→\s*[\d.]+\s*$/, "").trim();

function match(companies, prof){
  const weightInfo = weightsOf(prof);
  const vals = weightInfo.vals;
  const types = Array.isArray(prof.target_company_types) ? prof.target_company_types : [];
  const home = String(prof.home_city || "未知");

  const scored = companies.map(c => {
    const baseInfo = baseOf(prof, c);
    const dimInfo = dimScores(c);
    const dims = dimInfo.scores;
    const dimNotes = dimInfo.notes;
    const preferencePoints = DIM_KEYS.reduce((n, k) => n + vals[k] * dims[k], 0);
    const factor = 1 + preferencePoints / 100;

    const reasons = [];
    if (baseInfo.cityPart >= 1) reasons.push("在期望城市");
    if (baseInfo.dirPart >= 1) reasons.push("方向对口");
    let bonus = 0;
    const bonusReasons = [];
    if (types.includes(c.nature)) {
      bonus += 5;
      bonusReasons.push("命中企业类型偏好 +5");
      reasons.push("命中企业类型偏好");
    }
    if (home !== "未知" && c.city === home) {
      bonus += 8;
      bonusReasons.push("就在家乡 +8");
      reasons.push("就在家乡");
    }
    const jobs = c.jobs || [];
    const hot = jobs.find(j => j.urgency === "高");
    if (hot) reasons.push(hot.title + " 急招");
    const top = jobs[0];

    // 命中 / 没中：把这家企业到底吃到了哪些分写清楚
    const hits = [];
    const misses = [];

    if (baseInfo.cityPart >= 1) {
      hits.push("城市（在期望城市「" + (c.city || "未知") + "」）");
    } else if (baseInfo.cityPart === 0) {
      misses.push("城市（不在期望城市，企业城市：" + (c.city || "未知") + "）");
    }

    const dirHits = baseInfo.dirHits || [];
    if (baseInfo.dirPart >= 1) {
      hits.push("方向（命中「" + dirHits.join("、") + "」）");
    } else if (baseInfo.dirPart > 0 && jobs.length) {
      hits.push("方向（部分命中 " + f2(baseInfo.dirPart) + "）");
    } else if (baseInfo.dirPart === 0) {
      misses.push("方向（未命中「" + String(prof.direction_interest || "") + "」）");
    }

    if (hot) {
      hits.push("急招（" + (hot.title || "岗位") + "）");
    } else if (baseInfo.urgPart >= 0.6) {
      hits.push("紧急度（中）");
    } else if (baseInfo.urgPart === 0.2) {
      misses.push("紧急度（低）");
    }

    DIM_KEYS.forEach(k => {
      const s = dims[k];
      if (s >= 0.6) {
        hits.push(DIM_LABEL[k] + "（" + shortNote(dimNotes[k]) + "）");
      } else if (s <= 0.1) {
        misses.push(DIM_LABEL[k] + "（" + shortNote(dimNotes[k]) + "）");
      }
    });

    if (types.includes(c.nature)) hits.push("企业类型（" + c.nature + " +5）");
    if (home !== "未知" && c.city === home) hits.push("家乡（" + home + " +8）");
    if (!jobs.length) misses.push("岗位（未查到，方向和紧急度只能按中性分）");

    const hitLine = hits.join(" · ") || "没有明显命中项，主要按中性分计算";
    const missLine = misses.join(" · ");
    const score = Math.round((baseInfo.base * factor + bonus) * 10) / 10;

    return {
      id: c.id, name: c.name, nature: c.nature, city: c.city,
      industry: c.industry || "未知", jobSource: c.jobSource || "未知",
      jobs: jobs,
      score: score,
      line: reasons.join(" · ") || (top ? top.title : "按综合条件"),
      hits: hits, misses: misses, hitLine: hitLine, missLine: missLine,
      gap: jobs.length ? "" : "未查到岗位，仅按企业与地域排序",
      calc: {
        base: baseInfo.base,
        cityPart: baseInfo.cityPart, dirPart: baseInfo.dirPart, urgPart: baseInfo.urgPart,
        cityNote: baseInfo.cityNote, dirNote: baseInfo.dirNote, urgNote: baseInfo.urgNote,
        dims: dims, dimNotes: dimNotes, weights: vals,
        preferencePoints: preferencePoints, factor: factor,
        bonus: bonus, bonusReasons: bonusReasons,
        uncollected: weightInfo.uncollected
      }
    };
  }).sort((a, b) => b.score - a.score);

  const withJobs = scored.filter(r => r.jobs && r.jobs.length);
  const noJobs = scored.filter(r => !(r.jobs && r.jobs.length));

  // 学生选「只看和专业对口的」→ 方向不成立的不进推荐榜，直接压到放弃
  const strict = String(prof.major_fit || "").indexOf("只看") === 0;
  const gated = strict ? withJobs.filter(r => r.calc.dirPart < 0.5) : [];
  const pool = strict ? withJobs.filter(r => r.calc.dirPart >= 0.5) : withJobs;

  pool.forEach((r, i) => {
    const n = pool.length;
    r.tier = i < Math.max(1, Math.round(n * 0.3)) ? "优先去"
           : i < Math.max(2, Math.round(n * 0.7)) ? "可以看" : "建议放弃";
  });
  gated.forEach(r => {
    r.tier = "建议放弃";
    r.line = "专业方向不对口 · " + r.line;
    r.misses.push("方向（你选了「只看专业对口的」，这家不进推荐榜）");
  });
  noJobs.forEach(r => { r.tier = "资料不全"; });

  return pool.concat(gated).concat(noJobs);
}

const esc2 = s => String(s == null ? "" : s).replace(/[&<>"]/g,
  c => ({ "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;" }[c]));

const TIER_META = [
  { key: "优先去",   cls: "t1", note: "先走这几家" },
  { key: "可以看",   cls: "t2", note: "有余力再去" },
  { key: "建议放弃", cls: "t3", note: "别把时间花在这" },
  { key: "资料不全", cls: "t4", note: "未查到岗位，先补数据" }
];

const f1 = n => Number(n || 0).toFixed(1);
const f2 = n => Number(n || 0).toFixed(2);

function companyInfoLine(r){
  const jobs = r.jobs || [];
  return [
    "城市：" + (r.city || "未知"),
    "性质：" + (r.nature || "未知"),
    "行业：" + (r.industry || "未知"),
    jobs.length ? "岗位：" + jobs.length + " 个" : "岗位：未查到",
    "来源：" + (r.jobSource || "未知")
  ].join(" · ");
}

function renderCalc(r){
  const c = r.calc;
  const baseLine = "城市 40×" + f2(c.cityPart) + "=" + f1(40 * c.cityPart)
    + " + 方向 35×" + f2(c.dirPart) + "=" + f1(35 * c.dirPart)
    + " + 紧急度 25×" + f2(c.urgPart) + "=" + f1(25 * c.urgPart)
    + " → 基础分 " + f1(c.base);
  const prefParts = DIM_KEYS.map(k =>
    DIM_LABEL[k] + " " + c.weights[k] + "×" + f2(c.dims[k]) + "=" + f1(c.weights[k] * c.dims[k])
  );
  const prefLine = "偏好：" + prefParts.join(" + ")
    + " = " + f1(c.preferencePoints)
    + " → 系数 1 + " + f1(c.preferencePoints) + "/100 = " + f2(c.factor);
  const bonusLine = c.bonus
    ? "加分：" + c.bonusReasons.join("；") + " → +" + c.bonus
    : "加分：无";

  const dimLines = DIM_KEYS.map(k =>
    DIM_LABEL[k] + "：" + c.dimNotes[k] + "（权重 " + c.weights[k] + "）"
  ).join("；");

  return '<div class="calc">'
    + '<div><b>分数怎么算：</b>' + esc2(baseLine)
    + "；× 偏好系数 " + f2(c.factor)
    + (c.bonus ? " + 加分 " + c.bonus : "")
    + " = <b>" + f1(r.score) + "</b></div>"
    + '<div class="calc-sub">' + esc2(prefLine) + "。" + esc2(bonusLine) + "。</div>"
    + '<div class="calc-sub">' + esc2("城市：" + c.cityNote + "；方向：" + c.dirNote + "；紧急度：" + c.urgNote) + "。</div>"
    + (c.uncollected ? '<div class="calc-sub">没有填写偏好，六项按等权（各 16）计算。</div>' : "")
    + '<details><summary>每一项匹配度怎么来的</summary>'
    + '<div class="calc-sub">' + esc2(dimLines) + "。</div>"
    + '</details>'
    + '</div>';
}

function renderJobs(r){
  const jobs = r.jobs || [];
  if (!jobs.length) {
    return '<div class="jobbox job-empty">未查到岗位：以上分数只用企业城市、性质、方向和偏好计算，没有岗位信息加成。'
      + '<button class="jobfill" data-name="' + esc2(r.name) + '">补岗位</button></div>';
  }
  const _platHost = function (u) {
    return /zhaopin|51job|liepin|zhipin|58\.com|kanzhun|yingjiesheng|shixiseng|guopin/.test(String(u || ""));
  };
  const salClues = ((r.clues || []).filter(function (c) {
    return /薪|薪酬|收入|定薪/.test(String((c && c.field) || ""));
  })).length;
  const body = jobs.map(j => {
    const tags = [];
    if (j.urgency && j.urgency !== "未知") tags.push("紧急度 " + j.urgency);
    if (j.headcount !== "未知" && j.headcount != null) tags.push("招聘 " + j.headcount + " 人");
    if (j.salary && j.salary !== "未知") tags.push(j.salary);
    if (j.group && j.group !== "未知") tags.push(j.group);
    return '<div class="job"><div class="job-h"><b>' + esc2(j.title || "未知")
      + '</b><span>' + esc2(tags.join(" · ")) + "</span></div>"
      + (j.requirements && j.requirements !== "未知"
          ? '<div class="job-req">' + esc2(j.requirements) + "</div>" : "")
      /* 2026-11-29：薪资出处（回填自岗位采集页 / 逐岗薪资证据），只展示不改分 */
      + (j.salary_source_url ? '<div class="job-req"><a href="' + esc2(j.salary_source_url)
          + '" target="_blank" rel="noopener" style="color:#1a56db">薪资出处 ↗</a>'
          + (j.salary_source ? '<span style="color:#8b94a3"> ' + esc2(j.salary_source) + "</span>" : "")
          + "</div>" : "")
      /* 2026-11-29：平台来源的薪资不是校招官方口径；薪资未知时指向公司级线索 */
      + (j.salary && j.salary !== "未知" && _platHost(j.salary_source_url)
          ? '<div class="job-req" style="color:#8b6d1f">薪资来自平台在招岗（社招为主），不是校招官方口径</div>' : "")
      + ((!j.salary || j.salary === "未知") && salClues
          ? '<div class="job-req" style="color:#8b94a3">这家公司另有 ' + salClues
            + ' 条薪资参考（见下方「网上信息」）</div>' : "")
      + "</div>";
  }).join("");
  return '<details class="jobbox"><summary>岗位与要求（' + jobs.length + " 个）</summary>"
    + body + "</details>";
}

window.__mountMatch = function(doc, opts){
  if (document.getElementById("matchbox")) return;      // 只挂一次
  /* v12 分端：rosterOnly=true 只挂「导入参会企业名单」块（企业端用），
     不渲染开始匹配按钮和结果区——匹配排行归匹配端（/match.html）。
     缺省（学生端离线流程）保持原来的完整块。 */
  const rosterOnly = !!(opts && opts.rosterOnly);
  const wrap = document.createElement("div");
  wrap.id = "matchbox";
  wrap.innerHTML =
    '<div class="mb-card">'
    + '<h3>' + (rosterOnly ? "导入参会企业名单" : "接下来：导入参会企业名单") + '</h3>'
    + '<p class="mb-sub">' + (rosterOnly
        ? "上传名单文件、贴一个网址，或直接粘贴。搜索会补全企业档案与岗位。"
        : "上传名单文件、贴一个网址，或直接粘贴。都可以。") + '</p>'
    + '<div class="mb-inputs">'
    +   '<label class="mb-plus" for="mfiles" title="上传名单文件">+</label>'
    +   '<input id="mfiles" type="file" accept=".txt,.csv,.md,.text,.xlsx,.xls" multiple hidden>'
    +   '<input id="murl" type="url" placeholder="或者贴一个网址（招聘公告 / 名单页）">'
    + '</div>'
    + '<div id="mfilelist"></div>'
    + '<textarea id="mnames" placeholder="也可以直接粘贴，一行一家"></textarea>'
    + '<div class="mb-row">'
    +   '<button type="button" class="mb-ghost" id="mfill">用内置名单（' + BUILTIN_NAMES.length + ' 家）</button>'
    +   '<button type="button" class="mb-ghost" id="mlookup">搜索</button>'
    +   '<button type="button" class="mb-view" id="mcontents" disabled>查看搜索内容</button>'
    +   (rosterOnly ? '' : '<button type="button" class="mb-go" id="mgo">开始匹配</button>')
    + '</div>'
    + '<div class="note" id="mhint" style="margin-top:8px">'
    +   '搜索：对名单里每一家企业，先从本地数据库取已有档案，再联网查找校招公告补全岗位与画像。'
    +   '下方会实时显示进度。没抓到岗位的企业也保留，按企业资料参与匹配。'
    + '</div>'
    + '<div id="mthink"></div>'
    + '<div class="note" id="mstat"></div>'
    + '</div>'
    + '<dialog id="mcontentsdialog" aria-labelledby="mcontents-title">'
    +   '<div class="mc-head"><div><h3 id="mcontents-title">本次搜索内容</h3>'
    +     '<p>这里显示本次实际参与搜索的全部企业，不截断结果。</p></div>'
    +     '<button type="button" class="mc-close" id="mcontents-close" aria-label="关闭">×</button></div>'
    +   '<div class="mc-body" id="mcontents-body"></div>'
    + '</dialog>'
    + (rosterOnly ? '' : '<div id="mres"></div>');

  const chat = document.getElementById("chat");
  (chat || document.body).appendChild(wrap);

  const stat = wrap.querySelector("#mstat");
  const res = wrap.querySelector("#mres");
  const box = wrap.querySelector("#mnames");
  const fileList = wrap.querySelector("#mfilelist");
  const contentsBtn = wrap.querySelector("#mcontents");
  const contentsDialog = wrap.querySelector("#mcontentsdialog");
  const contentsBody = wrap.querySelector("#mcontents-body");
  let lastSearchReport = null;

  // 手动补岗位：资料不全的企业可以贴招聘页链接或岗位文本（结果区仅在匹配端渲染）
  if (res) res.addEventListener("click", async ev => {
    const btn = ev.target.closest(".jobfill");
    if (!btn) return;
    const name = btn.dataset.name || "";
    if (!name) return;
    const raw = prompt("粘贴「" + name + "」的招聘页链接，或直接粘贴岗位列表：");
    if (!raw || !raw.trim()) return;
    const isUrl = /^https?:\/\//i.test(raw.trim());
    btn.disabled = true;
    btn.textContent = "补录中…";
    try {
      const r = await fetch("/api/jobs/import", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(isUrl ? { name: name, url: raw.trim() }
                                   : { name: name, text: raw })
      });
      const d = await r.json();
      if (!d.ok) {
        alert(d.error || "补录失败");
        btn.disabled = false;
        btn.textContent = "补岗位";
        return;
      }
      const idx = POOL.findIndex(c => c.name === name);
      if (idx >= 0) POOL[idx] = d.company; else POOL.push(d.company);
      try { localStorage.setItem("companies", JSON.stringify(POOL)); } catch (e) {}
      wrap.querySelector("#mgo").click();
    } catch (e) {
      alert("补录失败：本地服务可能没起来");
      btn.disabled = false;
      btn.textContent = "补岗位";
    }
  });

  function resultMap(report){
    return new Map([...(report.companies || []), ...(report.missed || [])]
      .map(c => [c.name, c]));
  }

  function renderSearchContents(){
    const report = lastSearchReport;
    if (!report) {
      contentsBody.innerHTML = '<div class="mc-empty">还没有搜索记录。先点「搜索」。</div>';
      return;
    }
    const resultByName = resultMap(report);
    const completed = report.completed || 0;
    const jobsCount = (report.companies || []).length;
    const missedCount = (report.missed || []).length;
    const excluded = report.excludedNames || [];
    const items = (report.candidates || []).map((name, index) => {
      const c = resultByName.get(name);
      let badge = "待搜索", badgeClass = "";
      let meta = "", jobs = "";
      if (c) {
        const jobList = c.jobs || [];
        if (jobList.length) {
          badge = "已补全"; badgeClass = "ok";
          jobs = "岗位：" + jobList.map(j => j.title).filter(Boolean).join("、");
        } else {
          badge = "未查到岗位"; badgeClass = "warn";
          jobs = "未抓到可用招聘页，匹配时保持未知。";
        }
        meta = [c.city && c.city !== "未知" ? "城市：" + c.city : "",
                c.industry && c.industry !== "未知" ? "行业：" + c.industry : "",
                c.nature && c.nature !== "未知" ? "性质：" + c.nature : ""]
          .filter(Boolean).join(" · ");
        if (!meta) meta = "企业画像字段均为未知";
      } else if (report.failed && completed <= index) {
        badge = "搜索中断"; badgeClass = "warn";
        meta = report.error || "本地服务未返回结果";
      } else if (completed > index) {
        badge = "等待返回"; badgeClass = "warn";
      }
      return '<div class="mc-item">'
        + '<div class="mc-item-head"><b>' + (index + 1) + '. ' + esc2(name) + '</b>'
        + '<span class="mc-badge ' + badgeClass + '">' + badge + '</span></div>'
        + (meta ? '<div class="mc-meta">' + esc2(meta) + '</div>' : "")
        + (jobs ? '<div class="mc-jobs">' + esc2(jobs) + '</div>' : "")
        + '</div>';
    }).join("");
    const candidateSection = items
      ? '<div class="mc-section"><h4>搜索候选（' + report.candidates.length + ' 家）</h4>'
        + '<div class="mc-list">' + items + '</div></div>'
      : '<div class="mc-section"><h4>搜索候选</h4><div class="mc-empty">没有候选企业。</div></div>';
    const excludedSection = excluded.length
      ? '<div class="mc-section"><h4>初筛已排除（' + excluded.length + ' 家）</h4>'
        + '<div class="mc-list">' + excluded.map(n =>
            '<div class="mc-item"><div class="mc-item-head"><b>' + esc2(n) + '</b>'
            + '<span class="mc-badge warn">初筛排除</span></div></div>').join("") + '</div></div>'
      : "";
    const modeText = "完整搜索";
    contentsBody.innerHTML =
      '<div class="mc-sum">'
      + '<span class="mc-stat">模式 <b>' + modeText + '</b></span>'
      + '<span class="mc-stat">导入 <b>' + report.inputCount + '</b> 家</span>'
      + '<span class="mc-stat">候选 <b>' + report.candidates.length + '</b> 家</span>'
      + '<span class="mc-stat">已处理 <b>' + completed + '</b> 家</span>'
      + '<span class="mc-stat">补全 <b>' + jobsCount + '</b> 家</span>'
      + '<span class="mc-stat">未查到岗位 <b>' + missedCount + '</b> 家</span>'
      + (excluded.length ? '<span class="mc-stat">初筛排除 <b>' + excluded.length + '</b> 家</span>' : "")
      + '</div>'
      + candidateSection + excludedSection
      + (report.finished ? "" : '<div class="mc-empty">搜索仍在进行，重新点击入口可查看最新进度。</div>');
  }

  function updateSearchReport(report){
    lastSearchReport = report;
    contentsBtn.disabled = false;
    contentsBtn.textContent = "查看搜索内容（" + report.candidates.length + "）";
    if (contentsDialog.open) renderSearchContents();
  }

  contentsBtn.addEventListener("click", () => {
    renderSearchContents();
    if (typeof contentsDialog.showModal === "function") contentsDialog.showModal();
    else contentsDialog.setAttribute("open", "");
  });
  wrap.querySelector("#mcontents-close").addEventListener("click", () => contentsDialog.close());
  contentsDialog.addEventListener("click", ev => {
    if (ev.target === contentsDialog) contentsDialog.close();
  });

  /* 企业名判定：与服务端 portal.looks_like_company 同口径。
     以前这里只要求「4~40 字、含中文」，于是 CSV 表头「所属行业」、岗位列
     「人事行政、财务」都被当成企业名塞进名单，检索时白跑一趟还显示「未找到」。 */
  const CO_RE = /公司|集团|银行|支行|分行|营业部|研究院|研究所|设计院|科学院|大学|学院|中学|小学|学校|医院|中心|事务所|事业单位|出版社|报社|杂志社|合作社|大队|联络处|办事处|委员会|人才|组织部|人社|社会保障局|管理局|行政审批|政务服务|(?:财政|税务|市场监督|生态环境|人力资源|统计|气象|地震|邮政|铁路|海关|药监|烟草)局|(?:机械|印刷|纺织|食品|化工|电子|建材|造纸|钢铁|冶炼|加工|制造)厂/;
  const HEAD_RE = /^(序号|编号|企业名称|公司名称|单位名称|企业|单位|公司名|所属行业|行业|单位性质|性质|展位号|展位|招聘岗位数|岗位数|岗位方向|岗位|备注|说明|地址|联系人|联系电话|电话|人数|专业|学历|要求)$/;

  function pickNames(text, strict){
    return String(text || "").split(/[\n\r,，、;；\t]+/)
      .map(s => s.replace(/^\s*\d+[\s.、)）]*/, "").replace(/["']/g, "").trim())
      .filter(s => s.length >= 4 && s.length <= 40 && /[\u4e00-\u9fa5A-Za-z]/.test(s))
      .filter(s => !HEAD_RE.test(s))
      .filter(s => !/序号|岗位|专业|人数|展位|备注|要求|所属行业|单位性质/.test(s))
      .filter(s => (strict ? CO_RE.test(s) : true))
      .filter((s, i, arr) => arr.indexOf(s) === i);
  }

  /* 先按严格口径（必须有 公司/集团/银行… 这类后缀）解析；一个都没有才退回
     宽松口径——粘贴的短名单（「华为」「小米」）还能用，CSV 表头/备注列又进不来。 */
  function pickNamesSmart(text){
    const strict = pickNames(text, true);
    return strict.length ? strict : pickNames(text, false);
  }

  function addToBox(list){
    const have = new Set(pickNames(box.value));
    const add = list.filter(n => !have.has(n));
    box.value = (box.value.trim() ? box.value.trim() + "\n" : "") + add.join("\n");
    return add.length;
  }

  wrap.querySelector("#mfiles").addEventListener("change", ev => {
    const files = Array.from(ev.target.files || []);
    if (!files.length) return;

    files.forEach(f => {
      const isText = /\.(txt|csv|md|text)$/i.test(f.name);
      const isXlsx = /\.(xlsx|xlsm)$/i.test(f.name);
      const isOldXls = /\.xls$/i.test(f.name);

      const chip = document.createElement("span");
      chip.className = "chip";
      chip.innerHTML = '<b>' + esc2(f.name) + '</b>';
      fileList.appendChild(chip);

      const fail = msg => {
        chip.style.background = "#fdecec";
        chip.style.color = "#b4453f";
        chip.innerHTML = '<b>' + esc2(f.name) + '</b>（' + esc2(msg) + '）';
      };

      if (isOldXls) { fail("请另存为 xlsx 或 csv"); return; }

      if (isXlsx) {
        chip.innerHTML = '<b>' + esc2(f.name) + '</b> 解析中…';
        /* 文件名放查询串，不放请求头：头只能用 ISO-8859-1，中文文件名会让
           fetch 直接抛错（页面上显示「本地服务没起来」，请求根本没发出去）。 */
        fetch("/api/names?f=" + encodeURIComponent(f.name), { method: "POST", body: f })
          .then(r => r.json())
          .then(d => {
            if (!d.ok) { fail(d.error || "解析失败"); return; }
            const n = addToBox(d.names || []);
            if (!n) {                       // 解析成功但一个都没认出：别只说 +0
              fail((d.count ? "读到 " + d.count + " 条但都不像企业名" : "没认出企业名") +
                   "，检查是不是名称列不对，或直接粘贴名单");
              return;
            }
            chip.innerHTML = '<b>' + esc2(f.name) + '</b> +' + n;
            stat.textContent = "已从 Excel 读到 " + pickNamesSmart(box.value).length + " 家。";
          })
          .catch(() => fail("本地服务没起来"));
        return;
      }

      if (!isText) { fail("只读 txt / csv / md / xlsx"); return; }

      /* 编码：Excel「另存为 CSV」默认是 GBK，按 utf-8 硬读会整片变问号，
         名单直接归零。先按 utf-8 解，出现替换字符就退回 GBK 再解一次。 */
      f.arrayBuffer().then(buf => {
        let text = "";
        try {
          text = new TextDecoder("utf-8").decode(buf);
          if (text.indexOf("\uFFFD") >= 0) {
            try { text = new TextDecoder("gbk").decode(buf); } catch (e) {}
          }
        } catch (e) {
          fail("这个文件读不出来");
          return;
        }
        const n = addToBox(pickNamesSmart(text));
        if (!n) {
          fail("没认出企业名，检查是不是名称列不对，或直接粘贴名单");
          return;
        }
        chip.innerHTML = '<b>' + esc2(f.name) + '</b> +' + n;
        stat.textContent = "已从文件读到 " + pickNamesSmart(box.value).length + " 家。";
      }).catch(() => fail("这个文件读不出来"));
    });
    ev.target.value = "";
  });

  /* 内置名单是库里 company_jobs 的真实参会企业（145 家，含学校/机关这类
     事业单位）。点「用内置名单」后不过 pickNamesSmart 清洗——那道清洗会把
     学校、政府机关滤掉，145 家进来只剩 132 家（2026-11-19 用户实测踩坑）。
     用户手动改了名单就恢复清洗。 */
  let builtinFilled = false;
  wrap.querySelector("#mfill").addEventListener("click", () => {
    box.value = BUILTIN_NAMES.join("\n");
    builtinFilled = true;
    stat.textContent = "已放入内置名单 " + BUILTIN_NAMES.length + " 家。";
  });
  box.addEventListener("input", () => { builtinFilled = false; });


  wrap.querySelector("#mlookup").addEventListener("click", async () => {
    const btn = wrap.querySelector("#mlookup");
    const raw = box.value.trim();
    const urlImport = rosterOnly && window.__rosterUrlImport;
    const all = urlImport && urlImport.text === raw ? urlImport.names.slice()
      : (!raw || builtinFilled) ? BUILTIN_NAMES.slice() : pickNamesSmart(raw);
    if (!all.length) { stat.textContent = "先导入或粘贴企业名单。"; return; }

    const CHUNK = 8;
    let done = 0, gotTotal = 0, missTotal = 0, addedTotal = 0;
    const started = Date.now();
    const report = {
      mode: "full", inputCount: all.length, candidates: all.slice(),
      excludedNames: [], companies: [], missed: [],
      completed: 0, finished: false, failed: false, error: ""
    };
    updateSearchReport(report);

    btn.disabled = true;
    btn.textContent = "搜索中…";
    stat.innerHTML = "正在从本地数据库读取企业名单…";

    for (let i = 0; i < all.length; i += CHUNK) {
      const batch = all.slice(i, i + CHUNK);
      const eta = done ? Math.round((Date.now() - started) / done * (all.length - done) / 1000) : "?";
      stat.innerHTML = "正在查找企业档案与校招公告（<b>" + done + " / " + all.length + "</b>）…"
        + " 已补到 " + gotTotal + " 家 · 约剩 " + eta + " 秒";
      try {
        const r = await fetch("/api/lookup", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ names: batch })
        });
        const data = await r.json();
        const got = data.companies || [];
        const missed = data.missed || [];
        gotTotal += got.length;
        missTotal += missed.length;
        report.companies.push(...got);
        report.missed.push(...missed);
        report.completed = Math.min(all.length, i + batch.length);
        updateSearchReport(report);

        // 没抓到岗位的企业也放进匹配池，避免 43 家初筛最后只剩有岗位的 10 家。
        const incoming = [...got, ...missed];
        const byName = new Map();
        incoming.forEach(c => {
          const prev = byName.get(c.name);
          if (!prev || ((c.jobs || []).length > (prev.jobs || []).length)) byName.set(c.name, c);
        });
        POOL = POOL.map(c => byName.get(c.name) || c);
        const known = new Set(POOL.map(c => c.name));
        const fresh = [...byName.values()].filter(c => !known.has(c.name));
        POOL = POOL.concat(fresh);
        addedTotal += fresh.length;
      } catch (e) {
        report.failed = true;
        const firstFail = (i === 0 && gotTotal === 0);
        report.error = firstFail ? "连不上本地服务（第一批就失败）" : "中途失败，本地服务可能断了";
        report.finished = true;
        updateSearchReport(report);
        if (firstFail) {
          stat.innerHTML = "⚠️ 连不上本地服务（联网搜索必须连它）。<br>"
            + "请先在 ent_tools 目录运行 <code>python -X utf8 fair_server.py</code>，"
            + "再用 <b>统一入口首页（/）</b> 打开本页重试。";
          btn.disabled = false; btn.textContent = "重试";
        } else {
          stat.innerHTML = "中途失败：已补到 " + gotTotal + " 家。点「继续搜索」接着补。";
          btn.disabled = false; btn.textContent = "继续搜索";
        }
        return;
      }
      done = Math.min(all.length, i + CHUNK);
    }
    stat.innerHTML = "正在把结果写回本地缓存…";
    report.finished = true;
    updateSearchReport(report);

    const secs = Math.round((Date.now() - started) / 1000);
    try { localStorage.setItem("companies", JSON.stringify(POOL)); } catch (e) {}
    /* 名单落库（2026-11-18）：以前只写 localStorage，服务端一无所知，点「去匹配端
       看排行」看到的还是全库排行——「匹配池共 132 家」是句空话。落库后 build 按
       名单收口，榜单才是「这场会的企业」；没抓到岗位的进 payload.roster.missing
       留档，不凭空消失。重建在后台跑，页面立即可以用，重排完刷新即见。 */
    let saved = 0, rebuilding = false;
    try {
      const rr = await fetch("/api/fair/roster", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          names: all,
          /* 名单按当前场次落库；没选场次时服务端回退到全局生效画像。 */
          fair_id: (typeof fairEventId === 'function' ? fairEventId() : ''),
          missing: (report.missed || []).map(m => ({ name: m.name, note: m.note || "" }))
        })
      });
      const rj = await rr.json();
      saved = rj.count || 0;
      rebuilding = !!(rj.rebuilding || rj.busy);
    } catch (e) { /* 落库失败不挡住本页：至少 localStorage 里还有一份 */ }
    stat.innerHTML = "搜索完成：名单 <b>" + all.length + "</b> 家 · 补到岗位 <b>"
      + gotTotal + "</b> 家 · 没抓到 <b>" + missTotal + "</b> 家（仍保留，按企业资料参与匹配）· 耗时 "
      + secs + " 秒<br>现在匹配池里共 <b>" + POOL.length + "</b> 家企业。"
      + (saved ? "<br>名单已落库（<b>" + saved + "</b> 家），榜单将只排这些企业"
                + (rebuilding ? "；排行正在后台按名单重排，约半分钟，稍后刷新即见。" : "。")
              : "")
      + (rosterOnly
          ? '<br>名单已就绪，<a href="/match.html"><b>去匹配端看排行 →</b></a>'
          : "");
    btn.textContent = "重新搜索";
    btn.disabled = false;
  });

  const mgoBtn = wrap.querySelector("#mgo");
  if (mgoBtn) mgoBtn.addEventListener("click", () => {
    const urlInput = wrap.querySelector("#murl");
    const url = (urlInput.value || "").trim();
    const raw = box.value.trim();
    const names = (!raw || builtinFilled) ? BUILTIN_NAMES.slice() : pickNamesSmart(raw);

    const prof = profileFromDoc(doc);

    if (!names.length) {
      stat.innerHTML = "名单是空的。先上传名单文件或粘贴企业名；"
        + "不上传名单就按内置的 <b>" + BUILTIN_NAMES.length + "</b> 家排。";
      return;
    }

    /* 只排名单里的企业：名单里没采集到画像的，给一条占位进「资料不全」。 */
    const pool = rosterPool(names);
    const rows = match(pool, prof);

    const withProfile = pool.filter(c => !c.roster_stub).length;
    const pending = pool.length - withProfile;
    const fromBuiltin = !raw;

    res.innerHTML = TIER_META.map(t => {
      const list = rows.filter(r => r.tier === t.key);
      if (!list.length) return "";
      return '<div class="tier ' + t.cls + '">'
        + '<div class="tier-h">' + t.key + ' ' + list.length + ' 家 <em>' + t.note + '</em></div>'
        + list.map(r =>
            '<div class="row">'
            + '<div class="rowhead">'
            +   '<div class="nm"><b>' + esc2(r.name) + '</b>'
            +     '<span class="meta">' + esc2(companyInfoLine(r)) + '</span>'
            +     '<span class="hits">命中：' + esc2(r.hitLine) + '</span>'
            +     (r.missLine ? '<span class="misses">没中：' + esc2(r.missLine) + '</span>' : '')
            +   '</div>'
            +   '<div class="sc">' + r.score.toFixed(1) + '<em>分</em></div>'
            + '</div>'
            + renderCalc(r)
            + renderJobs(r)
            + '</div>').join("")
        + '</div>';
    }).join("");

    const w = weightsOf(prof);
    const wline = DIM_KEYS.filter(k => w.vals[k] > 0)
      .map(k => DIM_LABEL[k] + w.vals[k])
      .join(" · ");

    let extra = "";
    if (url) {
      extra = "<br>网址 <b>" + esc2(url) + "</b>：这里先不抓这个网址，"
            + "直接按名单里的企业匹配（抓网址在企业端导入名单那一步做）。";
    }

    stat.innerHTML = "排序范围：<b>" + (fromBuiltin
        ? "内置名单 " + BUILTIN_NAMES.length + " 家（没上传名单）"
        : "你录入的名单 " + names.length + " 家") + "</b>"
      + " · 其中 <b>" + withProfile + "</b> 家有企业画像"
      + (pending ? " · 另有 <b>" + pending + "</b> 家尚未采集，列在「资料不全」" : "")
      + "<br>加权：" + esc2(wline || "未填偏好，按等权")
      + "<br>分数 = 基础分（城市 40 + 方向 35 + 紧急度 25）× 偏好系数（1 + 六项偏好加权/100）+ 加分（企业类型 5 / 家乡 8），最后四舍五入到 1 位小数。"
      + "<br>每家下面会写「命中 / 没中」：城市、方向、紧急度、六项偏好、企业类型、家乡。"
      + "<br>分档：有岗位的企业按分数从高到低，前 30% 为「优先去」，30%–70% 为「可以看」，其余「建议放弃」。"
      + "<br>未查到岗位的企业单独放在「资料不全」，不占上面三档的名额。"
      + extra;

    wrap.querySelector("#mgo").textContent = "重新匹配";
    res.scrollIntoView({ behavior: "smooth", block: "start" });
  });
};
</script>
