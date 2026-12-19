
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
#matchbox .mb-fast:hover{background:#e0f0e9}
#matchbox .mb-view{background:#fff;color:var(--ink-2);border:1px solid var(--line)}
#matchbox .mb-view:hover{background:var(--bg)}
#matchbox .mb-view:disabled{background:var(--bg);color:var(--muted);border-color:var(--line);cursor:not-allowed}
#mcontentsdialog{width:min(900px,calc(100vw - 32px));max-height:min(86vh,900px);padding:0;
 border:1px solid rgba(19,62,49,.12);border-radius:20px;box-shadow:0 12px 36px rgba(17,62,49,.14);
 background:rgba(255,255,255,.9);backdrop-filter:blur(20px) saturate(180%);color:#13231f}
#mcontentsdialog::backdrop{background:rgba(29,29,31,.19)}
#mcontentsdialog .mc-head{position:sticky;top:0;z-index:2;display:flex;align-items:flex-start;
 gap:14px;padding:24px;background:rgba(255,255,255,.9);backdrop-filter:blur(20px) saturate(180%);border-bottom:1px solid rgba(19,62,49,.12)}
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
 border-radius:12px;background:#e0f1ea;color:#0a6350}
.work-title-icon svg{width:20px;height:20px;fill:none;stroke:currentColor;stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round}
.rank-heading,.company-report-nav,.report-neighbors,.company-report-nav a,.rank-sorts{display:flex;align-items:center}
.rank-heading{justify-content:space-between;align-items:flex-end;flex-wrap:wrap;gap:16px;margin-bottom:20px}
.work-intro strong{color:var(--ink-2)}
.rank-sorts{background:#e6f1ec;border:1px solid var(--line);border-radius:12px;padding:3px;gap:2px;max-width:100%}
#matchbox .rank-sorts button{border-radius:9px;background:transparent;color:var(--ink-2);font-size:13px;padding:9px 12px}
#matchbox .rank-sorts button:hover{background:rgba(255,255,255,.62)}
#matchbox .rank-sorts button[aria-pressed=true]{color:#fff;background:#0f7c63;box-shadow:0 3px 10px #0b5a4833}
.company-report-nav{justify-content:space-between;gap:6px;flex-wrap:wrap;padding:5px 8px;margin:0 0 14px;
 background:var(--surface);border:1px solid var(--line);border-radius:14px}
.company-report-nav a{gap:8px;justify-content:center;min-height:36px;padding:0 12px;border-radius:9px;
 font-weight:650;font-size:13px;color:var(--ink-2);text-decoration:none}
.report-neighbors{gap:4px;margin-left:auto}
.report-position{font-size:12px;white-space:nowrap;color:var(--muted);padding:0 10px;font-variant-numeric:tabular-nums}
.report-position strong{color:var(--ink)}
.company-report-nav a:hover{color:var(--accent-ink);background:var(--accent-soft)}
.company-report-nav [rel=next]{background:#e8f4ee;color:#0a6350}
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
#mres .row[data-detail]:focus-visible{outline:2px solid #0f7c63;outline-offset:2px}
@media(min-width:740px){#mres div.tier{grid-template-columns:repeat(2,minmax(0,1fr))}}
#mres .rowhead{display:flex;align-items:flex-start;gap:14px}
#mres .rowhead .nm{flex:1;min-width:0}
#mres .rowhead .nm b{display:block;font-size:15px;font-weight:650;color:#13231f;overflow-wrap:anywhere}
#mres .rowhead .nm .meta{display:block;font-size:12px;color:var(--muted);margin-top:4px;line-height:1.65}
#mres .rowhead .nm .line{display:block;font-size:12px;color:var(--muted);margin-top:2px;line-height:1.6}
#mres .rowhead .nm .hits{display:block;font-size:12px;color:var(--ok);margin-top:4px;line-height:1.65}
#mres .rowhead .nm .misses{display:block;font-size:11.5px;color:var(--muted);margin-top:2px;line-height:1.6}
#mres .rowhead .sc{flex:none;font-size:21px;font-weight:700;color:var(--ink);
 font-variant-numeric:tabular-nums;text-align:right;line-height:1.15}
#mres .rowhead .sc em{display:block;font-size:10px;font-style:normal;color:var(--muted);
 font-weight:400;margin-top:2px}
#mres .rank-label{font-size:12px;font-weight:650;font-variant-numeric:tabular-nums;color:var(--muted)}
#mres .rank-meta{display:block;margin-top:5px;font-size:12px;color:#5c726b;line-height:1.6}
#mres .rank-list .rank-chevron{color:#7d948d}
#mres .rank-list .rank-standard{grid-column:1/-1;min-height:56px;padding:9px 20px;border-radius:12px}
#mres .rank-standard .nm{display:flex;align-items:center;gap:15px}
#mres .rank-standard .rank-label{flex:none;min-width:44px}
#mres .rank-standard .sc{font-size:18px}
#mres .rank-list .rank-top{min-height:108px;padding:16px 20px;background:#eef8f3;border-color:#d5e9df}
#mres .rank-list .rank-2{background:#edf7f2;border-color:#d0e8dd}
#mres .rank-top .rank-label{display:inline-block;margin-bottom:5px;color:#3d6b5d}
#mres .rank-top .sc{color:#0f7c63;font-size:28px;letter-spacing:-.035em}
#mres .rank-2 .rank-label,#mres .rank-2 .sc{color:#2a6b5a}
#mres .rank-list .rank-1{grid-column:1/-1;min-height:132px;padding:22px 26px;isolation:isolate;overflow:hidden;position:relative;
 border-color:transparent;background:linear-gradient(110deg,#0b3a31,#0e6654 56%,#128a70);box-shadow:0 6px 18px #0b4a3a22}
#mres .rank-1::before{content:"";position:absolute;z-index:-1;inset:0;pointer-events:none;
 background:radial-gradient(ellipse 64% 220% at 37% -55%,transparent 76%,#ffffff16 76.3%,transparent 76.7%,transparent 84%,#ffffff16 84.3%,transparent 84.7%,transparent 92%,#ffffff16 92.3%,transparent 92.7%)}
#mres .rank-1 .rank-label{color:#fff;background:#ffffff22;border-radius:6px;padding:2px 8px}
#mres .rank-1 .nm b{color:#fff;font-size:clamp(20px,2.5vw,27px);font-weight:700;letter-spacing:-.025em}
#mres .rank-1 .sc{color:#fff;font-size:clamp(33px,5vw,48px)}
#mres .rank-1 .rank-meta,#mres .rank-1 .sc em,#mres .rank-1 .rank-chevron{color:#d6efe5}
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
#mres .core{margin-top:16px;padding:24px;background:#f4faf7;border-radius:16px;font-size:12px;color:#3c524b}
#mres .core-h{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
#mres .core-h>b{font-size:12.5px;color:var(--ink)}
#mres .focus-chips{display:flex;gap:5px}
#mres .fchip{padding:1px 8px;border-radius:999px;border:1px solid var(--line);background:#fff;
 color:var(--muted);font-size:11px;cursor:pointer;line-height:1.7}
#mres .fchip.on{background:var(--accent-soft);border-color:#bfe0d4;color:var(--accent);font-weight:600}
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
#mres .company-report-nav ~ .row > .rowhead .sc{padding:10px 14px;border-radius:12px;background:#e8f4ee;color:#0a6350;font-size:26px}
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
#mres .ask-lead{grid-template-columns:minmax(0,1fr);gap:6px;padding:15px 16px;border:1px solid var(--line);border-radius:14px;background:#fff;color:var(--ink);font-size:16px;font-weight:650;line-height:1.55}
#mres .ask-lead .tag{font-size:12px;font-weight:700;letter-spacing:.02em}
#mres .d-kv{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,180px),1fr));gap:12px;margin:12px 0}
#mres .d-kv > div{display:grid;gap:4px;padding:12px;border-radius:11px;background:var(--bg)}
#mres .d-fold{border-top:1px solid var(--line);padding-top:10px}
#mres .d-fold summary em{font-size:11px;font-style:normal;color:var(--muted);margin-left:6px}
#sem-note{
  top:auto!important;bottom:12px;width:max-content;max-width:min(520px,calc(100% - 24px))!important;
  background:rgba(248,252,250,.94)!important;color:#3c524b!important;
  backdrop-filter:blur(20px) saturate(180%);border:1px solid rgba(19,62,49,.12);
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
}
@media(prefers-reduced-motion:reduce){
 #mres .row[data-detail]{transition:none}
 #mres .row[data-detail]:hover{transform:none}
}


/* 只作用于岗位匹配榜单，不影响企业详情和外层工作台。 */
#matchbox #mres .rank-heading { display:flex; align-items:center; justify-content:flex-start; margin:0 0 18px; padding:0 2px; border-bottom:1px solid #dbe8e2; }
#matchbox #mres .rank-sorts { display:flex; align-items:center; gap:28px; padding:0; border:0; border-radius:0; background:transparent; }
#matchbox #mres .rank-sorts button { appearance:none; border:0; border-bottom:3px solid transparent; border-radius:0; background:transparent; color:#6e827c; font:inherit; font-size:16px; font-weight:650; line-height:1.4; padding:12px 2px 14px; white-space:nowrap; cursor:pointer; }
#matchbox #mres .rank-sorts button:hover { color:#0f7c63; background:transparent; }
#matchbox #mres .rank-sorts button[aria-pressed="true"] { color:#0f7c63; border-bottom-color:#0f7c63; background:transparent; box-shadow:none; }
#matchbox #mres .rank-list { display:grid !important; grid-template-columns:minmax(0,1fr); gap:12px; margin:0; padding:0; }
#matchbox #mres .rank-list > a.row { display:block !important; position:relative; box-sizing:border-box; grid-column:1 / -1; min-width:0; margin:0 !important; padding:14px 20px; border:1px solid #dfeae4; border-radius:16px; background:#fff; color:#13231f; text-decoration:none; box-shadow:0 2px 10px rgba(17,62,49,.03); overflow:hidden; transition:transform .18s ease,box-shadow .18s ease,border-color .18s ease; }
#matchbox #mres .rank-list > a.row:hover { transform:translateY(-2px); box-shadow:0 8px 24px rgba(17,62,49,.09); border-color:#a9d2c2; }
#matchbox #mres .rank-list > a.row:focus-visible { outline:2px solid #0f7c63; outline-offset:3px; }
#matchbox #mres .rank-list > a.row .rowhead { display:flex !important; position:relative; z-index:1; align-items:center; justify-content:space-between; gap:16px; margin:0; padding:0; min-width:0; background:none; border:0; }
#matchbox #mres .rank-list > a.row .nm { display:flex !important; flex-direction:column; align-items:flex-start; gap:6px; flex:1; min-width:0; margin:0; padding:0; }
#matchbox #mres .rank-list > a.row .nm > b { display:block; flex:none; min-width:0; margin:0; font-size:15px; font-weight:700; color:inherit; line-height:1.5; overflow-wrap:anywhere; white-space:normal; }
#matchbox #mres .rank-list > a.row .rank-label { display:inline-flex; position:relative; align-items:center; justify-content:center; flex:0 0 34px; align-self:center; width:34px; height:34px; min-width:0; margin:0; padding:0; border:0; border-radius:11px; background:#eef7f3; color:#45655c; font-size:14px; font-weight:700; font-variant-numeric:tabular-nums; line-height:1; white-space:nowrap; }
/* 仅显示分数数字，不显示“排序分”标签。 */
#matchbox #mres .rank-list > a.row .sc { display:block !important; flex:none; min-width:46px; margin:0; padding:0; color:#0f7c63; font-size:22px; font-weight:750; line-height:1.15; text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; }
#matchbox #mres .rank-list > a.row .sc em { display:none !important; }
#matchbox #mres .rank-list > a.row.rank-1 .sc { font-size:48px; color:#0a6350; }
#matchbox #mres .rank-list > a.row.rank-1 .rank-chevron { color:#5d8576; }
#matchbox #mres .rank-list > a.row.rank-2 .sc { font-size:34px; color:#2a6b5a; }
#matchbox #mres .rank-list > a.row.rank-3 .sc { font-size:34px; color:#3f7d6c; }
@media(max-width:640px) { #matchbox #mres .rank-list > a.row.rank-1 .sc { font-size:36px; } #matchbox #mres .rank-list > a.row.rank-2 .sc,#matchbox #mres .rank-list > a.row.rank-3 .sc { font-size:28px; } }
#matchbox #mres .rank-list > a.row .rank-chevron { display:block !important; flex:0 0 8px; width:8px; height:8px; margin:0 3px 0 0; border:solid currentColor; border-width:0 2px 2px 0; background:none; transform:rotate(-45deg); opacity:.65; }
#matchbox #mres .rank-list > a.row .rank-chevron::before, #matchbox #mres .rank-list > a.row .rank-chevron::after { content:none; }
#matchbox #mres .rank-list > a.row.rank-top { padding:16px 24px; min-height:106px; border-radius:18px; }
#matchbox #mres .rank-list > a.row .question { display:flex; align-items:flex-start; gap:7px; box-sizing:border-box; width:100%; max-width:100%; min-width:0; margin:10px 0 0; padding:8px 10px; border-radius:10px; background:#f3f7f5; color:#425a52; font-size:12px; line-height:1.65; white-space:normal; text-align:left; overflow-wrap:anywhere; }
#matchbox #mres .rank-list > a.row .question b { display:inline-flex; align-items:center; justify-content:center; flex:none; height:20px; margin:0; padding:0 6px; border-radius:5px; background:#e2f3ec; color:#07775e; font-size:11px; font-weight:700; line-height:1; white-space:nowrap; }
#matchbox #mres .rank-list > a.row .question span { flex:1 1 auto; min-width:0; margin:0; line-height:1.65; overflow-wrap:anywhere; word-break:break-word; }
#matchbox #mres .rank-list > a.row.rank-top .nm { flex-direction:column; align-items:flex-start; justify-content:center; gap:6px; }
#matchbox #mres .rank-list > a.row.rank-top .rank-label { align-self:center; }
#matchbox #mres .rank-list > a.row.rank-top .nm > b { flex:none; font-size:18px; }
#matchbox #mres .rank-list > a.row .rank-meta { display:flex; flex-wrap:wrap; align-items:center; gap:6px 8px; margin:0; color:#6b8079; opacity:1; font-size:13px; font-weight:400; line-height:1.6; }
#matchbox #mres .rank-list > a.row.rank-1 { grid-column:1 / -1; min-height:132px; padding:20px 24px; border-color:#bfe0d3; color:#13231f; background:linear-gradient(115deg,#e4f4ec,#f1faf5); box-shadow:0 6px 22px rgba(15,124,99,.10); }
#matchbox #mres .rank-list > a.row.rank-1::before { content:none; }
#matchbox #mres .rank-list > a.row.rank-1 .nm > b { font-size:24px; }
#matchbox #mres .rank-list > a.row.rank-2 { grid-column:1 / -1; background:linear-gradient(115deg,#eff8f4,#f7fbf9); border-color:#d3e9df; }
#matchbox #mres .rank-list > a.row.rank-3 { grid-column:1 / -1; background:linear-gradient(115deg,#f3f9f6,#f8fcfa); border-color:#dcebe4; }

/* 前三项以绿金、灰绿、浅青六边形徽章包住序号。 */
#matchbox #mres .rank-list > a.row.rank-top .rank-label { flex:0 0 40px; width:40px; height:44px; gap:0; border-radius:0; clip-path:polygon(50% 0,95% 25%,95% 75%,50% 100%,5% 75%,5% 25%); color:#fff; font-size:20px; text-shadow:0 1px 2px #0b3a3155; }
#matchbox #mres .rank-list > a.row.rank-top .rank-label::before { content:""; position:absolute; inset:2px; width:auto; height:auto; clip-path:inherit; background:linear-gradient(140deg,#ffffff55,transparent 65%); -webkit-mask:none; mask:none; pointer-events:none; }
#matchbox #mres .rank-list > a.row.rank-1 .rank-label { flex-basis:48px; width:48px; height:52px; font-size:26px; background:linear-gradient(135deg,#15806a,#0a5546); }
#matchbox #mres .rank-list > a.row.rank-top .rank-fit { font-size:12px; padding:3px 9px; }
#matchbox #mres .rank-list > a.row.rank-2 .rank-label { background:linear-gradient(135deg,#6fa896,#3d7c6c); }
#matchbox #mres .rank-list > a.row.rank-3 .rank-label { background:linear-gradient(135deg,#a8cbbd,#6a9d8d); }
#matchbox #mres .rank-list > a.row.rank-standard { min-height:52px; }
#matchbox #mres .rank-list > a.row.rank-standard .rank-label { min-width:0; }

/* 榜单翻页：每页 10 家，桌面一行，手机上下两排按钮 + 居中页码。 */
#matchbox #mres .rank-pager { display:flex; flex-wrap:wrap; align-items:center; gap:8px 10px; margin:0 0 14px; padding:10px 12px; border:1px solid #dfeae4; border-radius:16px; background:#fff; box-shadow:0 2px 10px rgba(17,62,49,.03); }
#matchbox #mres .rank-pager-bottom { margin:16px 0 0; }
#matchbox #mres .pager-btn { appearance:none; border:1px solid #cfe3d9; border-radius:999px; background:#fff; color:#0a6350; font:inherit; font-size:13px; font-weight:650; line-height:1.2; padding:8px 14px; min-height:38px; cursor:pointer; white-space:nowrap; transition:background .15s ease,border-color .15s ease; }
#matchbox #mres .pager-btn:hover:not(:disabled) { background:#e8f4ee; border-color:#a9d2c2; }
#matchbox #mres .pager-btn:disabled { opacity:.45; cursor:not-allowed; color:#7b9089; border-color:#e1ebe6; background:#f7fbf9; }
#matchbox #mres .pager-nums { display:flex; align-items:center; gap:6px; flex-wrap:wrap; }
#matchbox #mres .pager-num { appearance:none; min-width:36px; height:36px; padding:0 9px; border:1px solid transparent; border-radius:11px; background:transparent; color:#3c524b; font:inherit; font-size:13px; font-weight:650; cursor:pointer; font-variant-numeric:tabular-nums; line-height:1; }
#matchbox #mres .pager-num:hover { background:#eef7f3; color:#0a6350; }
#matchbox #mres .pager-num.on { background:#0f7c63; border-color:#0f7c63; color:#fff; box-shadow:0 4px 12px rgba(15,124,99,.22); }
#matchbox #mres .pager-gap { min-width:18px; text-align:center; color:#8aa39a; font-size:13px; }
#matchbox #mres .pager-info { margin-left:auto; color:#6e827c; font-size:12.5px; white-space:nowrap; font-variant-numeric:tabular-nums; }
#matchbox #mres .pager-btn:focus-visible, #matchbox #mres .pager-num:focus-visible { outline:2px solid #0f7c63; outline-offset:2px; }
@media(max-width:640px) {
 #matchbox #mres .rank-list { grid-template-columns:minmax(0,1fr); gap:10px; }
 #matchbox #mres .rank-list > a.row.rank-2,#matchbox #mres .rank-list > a.row.rank-3 { grid-column:1 / -1; }
 #matchbox #mres .rank-list > a.row.rank-top { padding:16px; min-height:106px; }
 #matchbox #mres .rank-list > a.row.rank-1 .nm > b { font-size:18px; }
 #matchbox #mres .rank-list > a.row .rowhead { gap:10px; }
 #matchbox #mres .rank-list > a.row .rank-label { flex-basis:28px; width:28px; height:32px; padding:0; font-size:16px; border-radius:10px; }
 #matchbox #mres .rank-list > a.row.rank-top .rank-label { border-radius:0; flex-basis:38px; width:38px; height:42px; font-size:18px; }
 #matchbox #mres .rank-list > a.row.rank-1 .rank-label { flex-basis:42px; width:42px; height:46px; font-size:20px; }
 #matchbox #mres .rank-list > a.row .question { margin-top:10px; padding:8px 10px; font-size:12px; }
 #matchbox #mres .rank-list > a.row.rank-1 .sc { font-size:32px; }
 #matchbox #mres .rank-list > a.row .nm { gap:10px; }
 #matchbox #mres .rank-sorts { gap:24px; }
 #matchbox #mres .rank-sorts button { padding:10px 2px 12px; font-size:15px; }
 #matchbox #mres .rank-pager { display:grid; grid-template-columns:1fr 1fr; gap:8px; padding:10px; }
 #matchbox #mres .pager-nums { grid-column:1 / -1; grid-row:1; justify-content:center; }
 #matchbox #mres .pager-prev { grid-column:1; grid-row:2; width:100%; }
 #matchbox #mres .pager-next { grid-column:2; grid-row:2; width:100%; }
 #matchbox #mres .pager-info { grid-column:1 / -1; grid-row:3; margin-left:0; text-align:center; white-space:normal; }
 #matchbox #mres .pager-num { min-width:34px; height:36px; padding:0 7px; }
}
#matchbox #mres .rank-list .rank-fit { display:inline-flex; align-items:center; vertical-align:middle; margin:0; padding:2px 8px; border:1px solid; border-radius:999px; font-size:11px; font-weight:600; line-height:1.6; letter-spacing:0; white-space:nowrap; }
#matchbox #mres .rank-list .rank-fit-0 { color:#0a6350; background:#e6f4ed; border-color:#bce3cf; }
#matchbox #mres .rank-list .rank-fit-1 { color:#875715; background:#fff3d9; border-color:#ead3a5; }
#matchbox #mres .rank-list .rank-fit-2 { color:#0a6350; background:#e8f4ee; border-color:#c6e2d7; }
#matchbox #mres .rank-list .rank-fit-3 { color:#5c6c66; background:#f0f5f2; border-color:#d6e3dc; }
@media(prefers-reduced-motion:reduce) { #matchbox #mres .rank-list > a.row { transition:none; } }

/* 「已去 / 已投递」标记按钮：与卡片层级同用一套 token，不抢占主信息 */
#mres .mkbtns{display:flex;flex-wrap:wrap;gap:4px;align-items:center;margin-top:6px}
#mres .mkbtn{font:inherit;font-size:11px;line-height:1.5;padding:2px 8px;border-radius:999px;
 border:1px solid var(--line);background:var(--surface);color:var(--muted);cursor:pointer;white-space:nowrap}
#mres .mkbtn:hover{border-color:#b9d8cb;color:var(--accent);background:var(--accent-soft)}
#mres .mkbtn.on{background:var(--accent-soft);border-color:#bfe0d4;color:var(--accent-ink);font-weight:600}
#mres .mkbtn[data-mark="visited"].on{background:var(--ok-soft);border-color:#bfe0cd;color:var(--ok)}
#mres .mkbtn:disabled{opacity:.5;cursor:wait}
#mres .rank-list .mkbtns{margin-top:4px}
#mres .rank-heading .rank-title{font-size:22px;font-weight:750;color:var(--ink);line-height:1.3;margin:0 0 12px}
#mres .rank-actions{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
#mres .rank-actions .btn{min-height:34px;padding:6px 12px;font-size:12.5px;border-radius:999px}
#mres .rank-hidden{display:flex;align-items:center;gap:12px;margin:-8px 0 10px;color:var(--muted);font-size:14px}
#mres .rank-hidden button{font:inherit;font-weight:600;background:transparent;color:var(--accent-ink);border:0;min-height:40px;padding:0 6px;cursor:pointer}
#mres .rank-hidden button:hover{text-decoration:underline}
#matchbox #mres .rank-heading{justify-content:space-between;align-items:flex-end;gap:10px 16px;flex-wrap:wrap}
#matchbox #mres .rank-heading>div:first-child{min-width:0}
#matchbox #mres .rank-heading .rank-sorts{margin-top:0}
body.report-only .footer{display:none}
body.report-only #mres .row>.rowhead{padding-bottom:16px;border-bottom:1px solid var(--line)}

/* 匹配端开始页：一个场次下拉框 + 状态主按钮 + 新增双选会通知开关 */
body.match-landing #matchbox{margin:0}
body.match-landing #matchbox>.mb-card{display:none}
body.match-landing #mres{margin-top:0}
body.match-landing .footer{display:none}
.match-start{max-width:620px;margin:36px auto 64px;padding:0 4px}
.match-start-card{box-sizing:border-box;padding:30px 30px 26px;border:1px solid #cfe3d9;border-radius:20px;
 background:linear-gradient(160deg,#ffffff,#f3faf6);box-shadow:0 10px 32px rgba(15,124,99,.08);color:#13231f}
.ms-eyebrow{display:inline-flex;align-items:center;padding:4px 10px;border-radius:999px;background:#e4f4ec;
 color:#0a6350;font-size:12px;font-weight:700;letter-spacing:.04em}
.ms-title{margin:12px 0 8px;font-size:26px;font-weight:750;line-height:1.3;color:#0f1f1b}
.ms-sub{margin:0 0 20px;color:#4c625a;font-size:14px;line-height:1.75}
.ms-loading{padding:6px 0 0;color:#3c524b;font-size:15px;font-weight:600;text-align:center}
.ms-preparing .ms-loading{font-size:17px}
.ms-preparing .ms-sub{margin:10px 0 0;text-align:center}
.ms-spinner{width:34px;height:34px;margin:2px auto 12px;border-radius:50%;
 border:3px solid #d6ebe1;border-top-color:#0f7c63;animation:ms-spin .8s linear infinite}
@keyframes ms-spin{to{transform:rotate(360deg)}}
.ms-field-label{display:block;margin:0 0 7px;color:#2f453e;font-size:13px;font-weight:700}
.ms-select-wrap{position:relative}
.ms-select-wrap::after{content:"";position:absolute;right:17px;top:50%;width:8px;height:8px;
 margin-top:-6px;border:solid #0f7c63;border-width:0 2px 2px 0;transform:rotate(45deg);pointer-events:none}
.ms-select{appearance:none;-webkit-appearance:none;box-sizing:border-box;width:100%;min-height:50px;
 padding:11px 42px 11px 15px;border:1.5px solid #b9d8cb;border-radius:13px;background:#fff;color:#13231f;
 font:inherit;font-size:15px;font-weight:600;line-height:1.5;cursor:pointer;text-overflow:ellipsis}
.ms-select:hover{border-color:#0f7c63}
.ms-select:focus-visible,.ms-primary:focus-visible,.ms-notify-toggle:focus-visible,.match-switch:focus-visible{
 outline:2px solid #0f7c63;outline-offset:2px}
.ms-status{display:flex;align-items:flex-start;gap:9px;margin:14px 0 16px;padding:11px 13px;
 border:1px solid #dfeae4;border-radius:12px;background:#f7fbf9;color:#425a52;font-size:13.5px;line-height:1.65}
.ms-dot{flex:0 0 8px;width:8px;height:8px;margin-top:6px;border-radius:50%;background:#8aa39a}
.ms-status.is-ready{border-color:#bce3cf;background:#eaf6f0;color:#0a6350}
.ms-status.is-ready .ms-dot{background:#0f7c63;box-shadow:0 0 0 3px rgba(15,124,99,.14)}
.ms-status.is-updating .ms-dot{background:#c68a1f;box-shadow:0 0 0 3px rgba(198,138,31,.14)}
.ms-status.is-waiting .ms-dot{background:#8095a8;box-shadow:0 0 0 3px rgba(128,149,168,.14)}
.ms-status-text{min-width:0;overflow-wrap:anywhere}
.ms-primary{appearance:none;display:flex;align-items:center;justify-content:center;box-sizing:border-box;
 width:100%;min-height:52px;padding:12px 20px;border:0;border-radius:14px;background:#0f7c63;color:#fff;
 font:inherit;font-size:16px;font-weight:700;line-height:1.4;text-decoration:none;cursor:pointer;
 box-shadow:0 8px 20px rgba(15,124,99,.20);transition:background .15s ease,transform .15s ease}
.ms-primary:hover:not(:disabled){background:#0c6a55}
.ms-primary:active:not(:disabled){transform:translateY(1px)}
.ms-primary:disabled{opacity:.6;cursor:wait}
.ms-primary.ms-reserve{background:#fff;color:#0a6350;border:1.5px solid #9ecab8;box-shadow:none}
.ms-primary.ms-reserve:hover:not(:disabled){background:#eef7f3;border-color:#0f7c63}
.ms-primary.ms-reserve.is-on{background:#e4f4ec;border-color:#0f7c63;color:#0a6350}
.ms-hint{margin:10px 0 0;color:#5c736b;font-size:13px;line-height:1.7;min-height:1em}
.ms-divider{height:1px;margin:22px 0 18px;background:#e1ede6}
.ms-notify-toggle{appearance:none;display:flex;align-items:center;gap:9px;box-sizing:border-box;width:100%;
 min-height:48px;padding:10px 14px;border:1.5px solid #cfe0d8;border-radius:13px;background:#fff;color:#33404f;
 font:inherit;font-size:14px;font-weight:650;line-height:1.5;text-align:left;cursor:pointer;transition:border-color .15s ease,background .15s ease}
.ms-notify-toggle:hover:not(:disabled){border-color:#0f7c63;background:#f7fbf9}
.ms-notify-toggle:disabled{opacity:.65;cursor:wait}
.ms-notify-toggle svg{flex:0 0 18px;width:18px;height:18px;fill:none;stroke:currentColor;stroke-width:1.8;
 stroke-linecap:round;stroke-linejoin:round;color:#6e827c}
.ms-notify-toggle.is-on{border-color:#0f7c63;background:#f1faf6;color:#0a6350}
.ms-notify-toggle.is-on svg{color:#0f7c63}
.ms-notify-label{flex:1;min-width:0}
.ms-notify-state{flex:none;padding:2px 9px;border-radius:999px;background:#eef3f0;color:#5c736b;
 font-size:11.5px;font-weight:700;line-height:1.6;white-space:nowrap}
.ms-notify-toggle.is-on .ms-notify-state{background:#d9f0e4;color:#0a6350}
.ms-notify-err{margin:8px 2px 0;color:#b23a32;font-size:12.5px;line-height:1.6}
.ms-footnote{margin:10px 2px 0;color:#7b9089;font-size:12.5px;line-height:1.65}
@media(max-width:640px){
 .match-start{margin:18px auto 40px}
 .match-start-card{padding:22px 18px 20px;border-radius:16px}
 .ms-title{font-size:22px}
 .ms-select,.ms-primary,.ms-notify-toggle{font-size:15px}
 .ms-notify-toggle{flex-wrap:wrap}
}
@media(prefers-reduced-motion:reduce){
 .ms-primary,.ms-notify-toggle{transition:none}
 .ms-spinner{animation:none}
}
.match-event-bar{display:flex;align-items:center;justify-content:space-between;gap:10px 14px;flex-wrap:wrap;
 margin:0 0 12px;padding:10px 14px;border:1px solid #dfeae4;border-radius:14px;background:#fff;
 box-shadow:0 2px 10px rgba(17,62,49,.03)}
.match-event-where{display:flex;align-items:center;gap:8px;flex-wrap:wrap;min-width:0}
.match-event-name{color:#13231f;font-size:14px;font-weight:700;line-height:1.5;overflow-wrap:anywhere}
.match-event-pill{display:inline-flex;align-items:center;padding:2px 9px;border-radius:999px;
 background:#f3f7f5;color:#5c736b;font-size:11.5px;font-weight:700;line-height:1.7;white-space:nowrap}
.match-event-pill.is-ready{background:#e4f4ec;color:#0a6350}
.match-switch{appearance:none;flex:none;min-height:36px;padding:6px 13px;border:1px solid #cfe3d9;
 border-radius:999px;background:#fff;color:#0a6350;font:inherit;font-size:12.5px;font-weight:650;
 line-height:1.4;cursor:pointer;white-space:nowrap}
.match-switch:hover{background:#eef7f3;border-color:#a9d2c2}

/* ── 完整报告详情页（2026-12-12 GPT 设计落地，全部作用域限定） ── */
body.detail-report{background:#e2eee9;color:#172f2b}
body.detail-report #mres{margin-top:0;max-width:none;padding:0}
body.detail-report.city-open{overflow:hidden}
.detail-page{--g:#07775e;--ink:#172f2b;--mut:#5f746f;--line:#e7efec;--light:#f3f7f5;
 max-width:430px;margin:0 auto;padding:0 0 96px;color:var(--ink);font-size:14px;line-height:1.6;
 -webkit-font-smoothing:antialiased}
.detail-page *{box-sizing:border-box}
.detail-page [hidden]{display:none !important}
.detail-page a{color:var(--g)}
.dhead{position:sticky;top:0;z-index:40;height:53px;display:flex;align-items:center;gap:10px;
 padding:0 14px;background:rgba(226,238,233,.94);backdrop-filter:blur(10px);border-bottom:1px solid rgba(7,119,94,.08)}
.dback{display:inline-flex;align-items:center;justify-content:center;width:36px;height:36px;margin-left:-6px;
 border-radius:12px;color:#172f2b;text-decoration:none}
.dback:hover{background:rgba(255,255,255,.55)}
.dback .chevron-left{width:10px;height:10px;border-left:2px solid #172f2b;border-bottom:2px solid #172f2b;transform:rotate(45deg)}
.dtitle{flex:1;min-width:0;font-size:15px;font-weight:700;letter-spacing:.01em;color:var(--ink);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.dpos{flex:none;font-size:12px;color:var(--mut);font-variant-numeric:tabular-nums}
.dnav{position:sticky;top:53px;z-index:39;display:flex;gap:4px;padding:8px 12px;overflow-x:auto;
 background:rgba(226,238,233,.94);backdrop-filter:blur(10px);border-bottom:1px solid rgba(7,119,94,.08);scrollbar-width:none}
.dnav::-webkit-scrollbar{display:none}
.dnav a{flex:none;padding:6px 12px;border-radius:999px;color:#526862;font-size:12.5px;font-weight:650;
 text-decoration:none;white-space:nowrap;background:rgba(255,255,255,.45)}
.dnav a.is{background:var(--g);color:#fff}
.ddetails{display:block;padding:12px 12px 0}
.dcol-main,.dcol-side{min-width:0;display:flex;flex-direction:column;gap:12px}
.dcol-side{margin-top:12px}
.detail-page .paper,.detail-page .d-card{background:#fff;border-radius:17px;padding:16px;margin:0;
 box-shadow:0 2px 10px rgba(17,62,49,.04);border:1px solid rgba(7,119,94,.06);scroll-margin-top:110px}
.detail-page .card-head{display:flex;align-items:baseline;justify-content:space-between;gap:10px;margin:0 0 10px}
.detail-page .eyebrow{font-size:11.5px;font-weight:700;letter-spacing:.08em;color:var(--g);text-transform:uppercase}
.detail-page .fine{font-size:12px;color:var(--mut);line-height:1.65;margin:0}
.detail-page .pass{position:relative;overflow:hidden;border-radius:18px;padding:17px 17px 15px;color:#fff;
 background:linear-gradient(135deg,#0b8469 0%,#07624f 100%);box-shadow:0 10px 24px rgba(7,119,94,.20)}
.detail-page .pass::before,.detail-page .pass::after{content:"";position:absolute;top:50%;width:18px;height:18px;
 border-radius:50%;background:#e2eee9;transform:translateY(-50%)}
.detail-page .pass::before{left:-9px}
.detail-page .pass::after{right:-9px}
.detail-page .pass-top{display:flex;align-items:flex-start;justify-content:space-between;gap:12px}
.detail-page .pass-co{min-width:0}
.detail-page .pass-co h1{margin:0;font-size:20px;line-height:1.3;font-weight:750;letter-spacing:-.01em;overflow-wrap:anywhere}
.detail-page .pass-meta{margin:5px 0 0;font-size:11.5px;line-height:1.6;color:#d6efe5}
.detail-page .pass-right{flex:none;text-align:right}
.detail-page .pass-booth{font-size:11.5px;font-weight:650;color:#e5f6ee}
.detail-page .pass-score{display:inline-flex;align-items:baseline;gap:4px;margin-top:6px;padding:3px 9px;
 border-radius:999px;background:rgba(255,255,255,.16);color:#fff;text-decoration:none;font-size:11.5px}
.detail-page .pass-score b{font-size:19px;line-height:1;letter-spacing:-.02em}
.detail-page .pass-foot{display:flex;flex-wrap:wrap;gap:4px 12px;margin-top:13px;padding-top:10px;
 border-top:1px dashed rgba(255,255,255,.28);font-size:11.5px;color:#d6efe5}
.detail-page .pass-mark{position:absolute;right:-24px;bottom:12px;padding:2px 26px;background:rgba(255,255,255,.14);
 color:#eaf8f2;font-size:10.5px;font-weight:650;letter-spacing:.12em;transform:rotate(-28deg);pointer-events:none}
.detail-page .job-title{margin:0 0 4px;font-size:21px;line-height:1.3;font-weight:750;color:var(--ink);overflow-wrap:anywhere}
.detail-page .verdict-line{font-size:12.5px;color:#425a52;line-height:1.7;margin:0 0 11px}
.detail-page .job-salary{border-radius:14px;padding:12px 13px;background:linear-gradient(135deg,#f0f9f5,#e8f4ef);
 border:1px solid #d9ece4;margin:0 0 11px}
.detail-page .js-main{font-size:19px;line-height:1.35;font-weight:750;color:#075f4c;letter-spacing:-.01em;overflow-wrap:anywhere}
.detail-page .js-meta{display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;margin-top:5px;font-size:11.5px;color:var(--mut)}
.detail-page .js-meta a{font-size:11.5px;font-weight:650;text-decoration:none;border-bottom:1px solid currentColor}
.detail-page .js-note{margin-top:5px;font-size:11.5px;line-height:1.6;color:#8a5a16}
.detail-page .job-tags{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 11px}
.detail-page .tag{display:inline-flex;align-items:center;max-width:100%;padding:3px 9px;border-radius:999px;
 background:var(--light);border:1px solid var(--line);color:#3b544d;font-size:11.5px;line-height:1.55;overflow-wrap:anywhere}
.detail-page .city-block{padding:11px 12px;border-radius:13px;background:var(--light);margin:0 0 11px}
.detail-page .city-lbl{font-size:11.5px;font-weight:700;color:#436057;margin-bottom:7px}
.detail-page .places{display:flex;flex-wrap:wrap;gap:5px}
.detail-page .place{display:inline-flex;align-items:center;gap:3px;padding:2px 8px;border-radius:8px;
 background:#fff;border:1px solid #dce9e4;color:#334a44;font-size:12px;line-height:1.6}
.detail-page .place.wanted{background:#e2f5ec;border-color:#079632;color:#065f48;font-weight:700}
.detail-page .place em{font-style:normal;font-size:10px;font-weight:650;color:#07775e}
.detail-page .city-more{appearance:none;margin-top:7px;padding:4px 10px;border-radius:999px;border:1px solid #bfe0d4;
 background:#fff;color:#066652;font:inherit;font-size:11.5px;font-weight:650;cursor:pointer}
.detail-page .city-more:hover{background:#eef8f4}
.detail-page .city-note{margin-top:7px;font-size:11.5px;line-height:1.6;color:var(--mut)}
.detail-page .city-none{font-size:12.5px;color:#7a5b21}
.detail-page .hard-box{border:1px solid var(--line);border-radius:13px;overflow:hidden;margin:0 0 11px;background:#fbfdfc}
.detail-page .hard-row{display:flex;gap:10px;padding:8px 11px;border-top:1px solid var(--line);font-size:12px;line-height:1.65}
.detail-page .hard-row:first-child{border-top:0}
.detail-page .hard-row b{flex:none;min-width:62px;color:#3a554c;font-weight:650}
.detail-page .hard-row span{flex:1;min-width:0;color:#526862;overflow-wrap:anywhere}
.detail-page .notice-box{border-radius:13px;padding:10px 12px;margin:0 0 11px;font-size:12.5px;line-height:1.7}
.detail-page .notice-box{background:#fff7e6;border:1px solid #f1ddb3;color:#755218}
.detail-page .job-source{margin-top:5px;padding-top:10px;border-top:1px solid var(--line);font-size:11.5px;line-height:1.7;color:var(--mut);overflow-wrap:anywhere}
.detail-page .job-source b{color:#3a554c}
.detail-page .job-source a,.detail-page .src-link,.detail-page .more a{font-weight:650;text-decoration:none;border-bottom:1px solid currentColor}
.detail-page details.more{margin-top:10px}
.detail-page details.more>summary{cursor:pointer;list-style:none;font-size:12px;font-weight:650;color:#066652;
 padding:7px 10px;border-radius:10px;background:var(--light);border:1px solid var(--line)}
.detail-page details.more>summary::-webkit-details-marker{display:none}
.detail-page details.more>summary::after{content:"＋";float:right;font-weight:500;color:#789189}
.detail-page details.more[open]>summary::after{content:"－"}
.detail-page #sec-questions .qrow{display:flex;gap:10px;padding:11px 0;border-top:1px solid var(--line)}
.detail-page #sec-questions .qrow:first-of-type{border-top:0;padding-top:2px}
.detail-page .qnum{flex:none;width:26px;font-size:15px;font-style:italic;font-weight:750;color:var(--g);font-variant-numeric:tabular-nums;line-height:1.35}
.detail-page .qbody{flex:1;min-width:0}
.detail-page .qtopic{display:flex;align-items:center;flex-wrap:wrap;gap:5px;font-size:11.5px;font-weight:700;color:#436057}
.detail-page .q-sub{padding:1px 6px;border-radius:6px;background:#f5efe1;color:#775a1e;font-weight:600;font-size:10.5px}
.detail-page .qtext{margin:4px 0 0;font-size:13.5px;line-height:1.7;color:var(--ink);font-weight:500;overflow-wrap:anywhere}
.detail-page .q-src{margin-top:3px;font-size:11px}
.detail-page .q-more .qrow:first-of-type{margin-top:4px}
.detail-page .d-actions{padding:13px 14px}
.detail-page .act-row{display:flex;gap:8px;flex-wrap:wrap}
.detail-page .act-row .btn{flex:1;min-width:112px;min-height:42px;border-radius:12px;font-weight:700}
.detail-page .nearby-line{margin-top:9px;font-size:12px;color:var(--mut);line-height:1.65}
.detail-page .dneighbors{display:flex;justify-content:space-between;gap:10px;margin-top:10px;padding-top:10px;border-top:1px solid var(--line)}
.detail-page .dneighbors a{font-size:12.5px;font-weight:650;text-decoration:none}
.detail-page .core{margin:0;padding:0;background:transparent;border-radius:0;font-size:12.5px;color:#3c524b}
.detail-page .core-h{gap:8px}
.detail-page .pay-block{padding:10px 0;border-top:1px solid var(--line)}
.detail-page .pay-block:first-of-type,.detail-page .core>.core-h+.pay-block{border-top:0;padding-top:0}
.detail-page .pay-label{font-size:11.5px;font-weight:700;color:#436057;margin-bottom:4px}
.detail-page .pay-big{font-size:15px;font-weight:750;color:#075f4c;line-height:1.45;overflow-wrap:anywhere}
.detail-page .pay-note,.detail-page .pay-src,.detail-page .pay-q{margin-top:4px;font-size:11.5px;line-height:1.6;color:var(--mut)}
.detail-page .pay-src a{font-weight:650;text-decoration:none;border-bottom:1px solid currentColor}
.detail-page .pay-q{color:#755218}
.detail-page .pay-row{display:flex;flex-direction:column;gap:2px;padding:8px 9px;border-radius:10px;background:var(--light);margin-top:6px}
.detail-page .pay-row b{font-size:12px;color:#334a44}
.detail-page .pay-row span{font-size:12.5px;line-height:1.65;color:#425a52;overflow-wrap:anywhere}
.detail-page .pay-row a{font-size:11px;font-weight:650;text-decoration:none;border-bottom:1px solid currentColor}
.detail-page .sal-row{display:flex;flex-wrap:wrap;gap:3px 8px;padding:6px 0;border-top:1px dashed var(--line);font-size:12px;line-height:1.65}
.detail-page .sal-row:first-child{border-top:0}
.detail-page .sal-raw{color:var(--ink);font-weight:600}
.detail-page .sal-meta{color:var(--mut);font-size:11.5px}
.detail-page .tag-plat{padding:0 6px;border-radius:999px;background:#f5efe1;color:#775a1e;font-size:10.5px;font-weight:650}
.detail-page .goodbox{margin-top:12px;padding:0;border-radius:0;background:transparent;border:0}
.detail-page .gb-title{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:9px}
.detail-page .gb-title b{font-size:16px;font-weight:735;color:#13231f;letter-spacing:-.2px}
.detail-page .gb-a{color:#0f7c63;font-size:12.5px;font-weight:550;text-decoration:none;white-space:nowrap}
.detail-page .gb-h{display:flex;align-items:center;flex-wrap:wrap;gap:6px 8px;margin:0 0 10px}
.detail-page .gb-score-row{display:inline-flex;align-items:center;gap:8px}
.detail-page .gb-k{font-size:12px;color:#5f746f}
.detail-page .gb-score{color:#0f7c63;font-size:20px;font-weight:750;line-height:1;font-variant-numeric:tabular-nums}
.detail-page .gb-score small{font-size:12px;font-weight:500;color:#5f746f}
.detail-page .gb-bar{display:inline-block;width:78px;height:6px;border-radius:3px;background:#e3efe9;overflow:hidden}
.detail-page .gb-bar em{display:block;height:100%;border-radius:3px;background:linear-gradient(90deg,#0f7c63,#18a57e)}
.detail-page .gb-sample,.detail-page .gb-plat{font-size:12px;color:#5f746f}
.detail-page .gb-plat{margin-left:auto}
.detail-page .gb-sum{padding:11px 12px;border-radius:12px;background:#e8f4ee}
.detail-page .gb-sum b{display:block;font-size:12px;font-weight:650;color:#0f7c63;margin-bottom:3px}
.detail-page .gb-sum p{margin:0;font-size:13.5px;line-height:1.65;color:#13231f;overflow-wrap:anywhere}
.detail-page .gb-foot{display:flex;align-items:center;flex-wrap:wrap;gap:6px;margin-top:7px;font-size:11px;color:#667c75}
.detail-page .gb-note{margin:0;font-size:11px;line-height:1.55;color:#667c75}
.detail-page .hist-card{background:#fbf8f0;border-color:#eee2c8}
.detail-page .hist-card .eyebrow{color:#8a6420}
.detail-page .hist-card .job-req{font-size:12px;line-height:1.75;color:#4e493a;margin-top:3px}
.detail-page .facts{margin:0 0 4px}
.detail-page .facts dl{margin:0;display:grid;grid-template-columns:88px minmax(0,1fr);gap:0}
.detail-page .facts dt,.detail-page .facts dd{margin:0;padding:7px 0;border-top:1px solid var(--line);font-size:12px;line-height:1.65}
.detail-page .facts dt{color:var(--mut)}
.detail-page .facts dd{color:#334a44;overflow-wrap:anywhere}
.detail-page .facts dt:first-of-type,.detail-page .facts dd:first-of-type{border-top:0}
.detail-page .sub-block{margin-top:12px}
.detail-page .sub-h{font-size:11.5px;font-weight:700;color:#436057;margin-bottom:6px}
.detail-page .rank-hit{padding:8px 10px;border-radius:11px;background:var(--light);margin-top:6px;font-size:12px;line-height:1.65}
.detail-page .rh-main{display:flex;justify-content:space-between;gap:8px;font-weight:650;color:#2e473f}
.detail-page .rh-meta,.detail-page .rh-src{font-size:11px;color:var(--mut);margin-top:2px;overflow-wrap:anywhere}
.detail-page .ops-block{margin-top:10px}
.detail-page .ops-sum{padding:8px 10px;border:1px solid var(--line);border-radius:11px;font-size:12.5px;line-height:1.65;color:#2e473f;background:#fbfdfc}
.detail-page .ops-sum-risk{background:#fff8ed;border-color:#f0dfc0;color:#755218}
.detail-page .ops-sum-good{background:#eef8f4;border-color:#cfe7dc;color:#0a6350}
.detail-page .ops-sum-mix{background:#f6f7fb;border-color:#dce1ef;color:#3b4b6b}
.detail-page .ops-more{margin-top:6px}
.detail-page .ops-list{margin-top:6px}
.detail-page .ops-item{padding:8px 10px;border:1px solid var(--line);border-radius:11px;margin-top:6px;background:#fbfdfc}
.detail-page .ops-main{font-size:12px;color:#2e473f}
.detail-page .ops-main b{display:block;margin-bottom:2px;font-size:11.5px;font-weight:650;color:#436057}
.detail-page .ops-main span{display:block;font-weight:500;line-height:1.65;color:#425a52;overflow-wrap:anywhere}
.detail-page .ops-meta{font-size:11px;color:var(--mut);line-height:1.65;margin-top:2px}
.detail-page .src-links{display:flex;flex-wrap:wrap;gap:5px;margin-top:12px}
.detail-page .src-links .src-link{padding:3px 9px;border-radius:999px;background:var(--light);border:1px solid var(--line);
 font-size:11px;text-decoration:none;color:#065f4c}
.detail-page .radar-box{margin:10px 0 6px;padding:6px 4px;border-radius:14px;background:#fbfdfc;border:1px solid var(--line)}
.detail-page .radar-box svg{display:block;width:100%;height:auto;max-width:340px;margin:0 auto}
.detail-page .radar-note{font-size:11px;line-height:1.6;color:var(--mut);margin:2px 0 8px}
.detail-page .score-total{display:flex;flex-wrap:wrap;align-items:flex-end;justify-content:space-between;gap:8px;
 padding:11px 12px;border-radius:14px;background:linear-gradient(135deg,#f0f9f5,#e8f4ef);border:1px solid #d9ece4;margin-bottom:9px}
.detail-page .score-total>div{display:flex;align-items:baseline;gap:7px}
.detail-page .score-total span{font-size:12px;font-weight:700;color:#3d6559}
.detail-page .score-total b{font-size:30px;line-height:1;letter-spacing:-.03em;color:#075f4c;font-variant-numeric:tabular-nums}
.detail-page .score-total .fine{flex:1 1 100%}
.detail-page .score-note{padding:8px 10px;border-radius:11px;background:#fff9eb;border:1px solid #f1e3c3;
 color:#755218;font-size:11.5px;line-height:1.65;margin-bottom:8px}
.detail-page .score-rows{display:flex;flex-direction:column;gap:7px}
.detail-page .score-row{padding:9px 10px;border-radius:12px;border:1px solid var(--line);background:#fbfdfc}
.detail-page .score-row.zero{background:#f7f8f8;color:#71827c}
.detail-page .score-row.miss{background:#fffaf0;border-color:#f0e1c0}
.detail-page .sr-head{display:flex;justify-content:space-between;gap:8px;align-items:baseline}
.detail-page .sr-head b{font-size:12.5px;color:#2e473f}
.detail-page .sr-contrib{font-size:12px;font-weight:700;color:#075f4c;font-variant-numeric:tabular-nums}
.detail-page .score-row.zero .sr-contrib{color:#85938f}
.detail-page .score-row.miss .sr-contrib{color:#9a7423}
.detail-page .sr-calc{font-size:11.5px;color:#425a52;margin-top:3px;line-height:1.6}
.detail-page .sr-tag{display:inline-block;margin-left:4px;padding:0 5px;border-radius:6px;background:#eaf3ef;color:#3d6559;font-size:10px;font-weight:650}
.detail-page .score-row.zero .sr-tag{background:#edf0ef;color:#71827c}
.detail-page .score-row.miss .sr-tag{background:#f8e9c8;color:#7a5b21}
.detail-page .sr-basis{font-size:11px;color:var(--mut);line-height:1.6;margin-top:2px;overflow-wrap:anywhere}
.detail-page .calc-table{width:100%;border-collapse:collapse;margin:8px 0 6px;font-size:11.5px}
.detail-page .calc-table th,.detail-page .calc-table td{padding:6px 4px;border-bottom:1px solid var(--line);text-align:right}
.detail-page .calc-table th:first-child,.detail-page .calc-table td:first-child{text-align:left}
.detail-page .calc-table th{color:var(--mut);font-weight:650}
.detail-page .d-info>summary{font-size:11.5px}
.detail-page .d-info .note{font-size:11.5px !important}
.detail-page .dbar{position:fixed;left:50%;bottom:0;z-index:45;width:100%;max-width:430px;transform:translateX(-50%);
 display:flex;gap:8px;padding:9px 14px calc(9px + env(safe-area-inset-bottom,0px));
 background:rgba(255,255,255,.94);backdrop-filter:blur(12px);border-top:1px solid rgba(7,119,94,.10)}
.detail-page .dbar .mkbtn{flex:1;min-height:42px;border-radius:12px;font-weight:700}
.detail-page .is-done{opacity:.6}
.dshade{position:fixed;inset:0;z-index:60;background:rgba(12,35,29,.42)}
.dsheet{position:fixed;left:50%;bottom:0;z-index:61;width:100%;max-width:430px;max-height:72vh;overflow-y:auto;
 transform:translateX(-50%);padding:16px 16px calc(18px + env(safe-area-inset-bottom,0px));
 background:#fff;border-radius:20px 20px 0 0;box-shadow:0 -10px 30px rgba(12,35,29,.18)}
.dsheet-h{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:11px}
.dsheet-h h3{margin:0;font-size:15px;font-weight:750;color:#172f2b}
#matchbox .detail-page .dsheet-x{appearance:none;display:inline-flex;align-items:center;justify-content:center;flex:0 0 auto;width:34px;height:34px;padding:0;
 border:1px solid #e7efec;border-radius:10px;background:#f6faf8;color:#405b53;cursor:pointer;box-shadow:none}
#matchbox .detail-page .dsheet-x svg{display:block;flex:0 0 auto;width:18px;height:18px}
.dsheet .places{margin-bottom:9px}
.dsheet-src{margin-top:8px;font-size:12px;font-weight:650}
.dsheet-src a{text-decoration:none;border-bottom:1px solid currentColor}
body.detail-report .company-report-nav{max-width:430px;margin:0 auto 12px;padding:0 12px;display:flex;flex-wrap:wrap;
 align-items:center;gap:6px 10px}
body.detail-report #mres>.row{max-width:430px;margin:0 auto 12px;border-radius:17px}
body.detail-report #mres>.note{max-width:430px;margin-left:auto;margin-right:auto}
@media(min-width:900px){
 body.detail-report{padding:0 20px 40px}
 .detail-page{max-width:1080px;padding-bottom:32px}
 .dhead{max-width:1080px;margin:0 auto;border-radius:0 0 14px 14px}
 .dnav{max-width:1080px;margin:0 auto}
 .ddetails{display:grid;grid-template-columns:minmax(0,1.08fr) minmax(0,.92fr);gap:16px;align-items:start;padding:16px 6px 0}
 .dcol-side{margin-top:0}
 .detail-page .dbar{max-width:400px;left:auto;right:24px;transform:none;bottom:20px;border:1px solid rgba(7,119,94,.10);
 border-radius:16px;box-shadow:0 8px 24px rgba(12,35,29,.14)}
 .detail-page .d-card{padding:18px}
 .dsheet{max-width:460px;border-radius:20px;bottom:24px}
}
@media(prefers-reduced-motion:reduce){
 .detail-page *{scroll-behavior:auto !important}
}
/* 匹配过场：原版白底蓝紫卡片（附录 A） */
.matching-loading{padding:28px;background:#ffffff;border-radius:18px;box-shadow:0 4px 24px rgba(0,0,0,.04);margin-bottom:18px}
.matching-head{display:flex;align-items:center;gap:16px}
.matching-spinner{width:32px;height:32px;flex-shrink:0;border:3px solid #ebe8f6;border-top-color:#4966d8;border-radius:50%;animation:matching-spin .9s linear infinite}
@keyframes matching-spin{to{transform:rotate(360deg)}}
.matching-loading h3{margin:0 0 5px;font-size:16px;font-weight:650;color:#17233b}
.matching-loading p{margin:0;font-size:13px;color:#64748b;line-height:1.8}
.matching-track{position:relative;height:5px;margin-top:18px;border-radius:999px;background:#ebe8f6;overflow:hidden}
.matching-bar{position:absolute;width:35%;height:100%;border-radius:999px;background:#9b91da;animation:matching-progress 1.8s ease-in-out infinite}
@keyframes matching-progress{from{left:-35%}to{left:100%}}
.matching-tip{margin-top:12px !important;font-size:13px}
#matching-placeholder[hidden]{display:none !important}
@media (max-width:600px){.matching-loading{padding:20px}}
@media (prefers-reduced-motion:reduce){.matching-spinner,.matching-bar{animation:none}}

/* 企业详情三标签 + 底部相邻企业导航（附录 C/D） */
.detail-page{padding-bottom:calc(176px + env(safe-area-inset-bottom,0px))}
#matchbox #mres .company-detail-row > .company-tabs,
.detail-page > .company-tabs{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));margin:12px 14px 0;border-top:1px solid #e7efec;border-bottom:1px solid #e7efec;border-radius:14px;background:#fff;box-shadow:0 2px 10px rgba(17,62,49,.04);gap:0;overflow:hidden}
#matchbox #mres .company-detail-row > .company-tabs button,
.detail-page > .company-tabs button{appearance:none;display:block;min-width:0;margin:0;padding:15px 5px 12px;background:transparent;border:0;border-bottom:3px solid transparent;border-radius:0;box-shadow:none;color:#5f746f;font:inherit;font-size:15px;font-weight:500;line-height:1.5;cursor:pointer;text-align:center;white-space:normal;overflow-wrap:anywhere}
#matchbox #mres .company-detail-row > .company-tabs button[aria-selected="true"],
.detail-page > .company-tabs button[aria-selected="true"]{color:#07775e;border-bottom-color:#07775e;font-weight:650}
.detail-page [data-company-panel][hidden]{display:none!important}
.detail-page .dtab-panel{display:flex;flex-direction:column;gap:12px;min-width:0}
.detail-page .dpanel-grid{display:grid;grid-template-columns:minmax(0,1fr);gap:12px;align-items:start}
.detail-page .dpanel-grid>.dcol-main,.detail-page .dpanel-grid>.dcol-side{min-width:0;display:flex;flex-direction:column;gap:12px}
.detail-page .dpanel-grid>.dcol-side{margin-top:0}
.detail-page .d-actions .act-row .btn{flex:1}
.detail-page .pass-score{appearance:none;border:0;font-family:inherit;font-size:11.5px;line-height:1.6;cursor:pointer}
@media(max-width:520px){
 #matchbox #mres .company-detail-row > .company-tabs,
 .detail-page > .company-tabs{margin:10px 14px 0}
 #matchbox #mres .company-detail-row > .company-tabs button,
 .detail-page > .company-tabs button{font-size:13px;padding:12px 2px}
}
@media(max-width:360px){
 #matchbox #mres .company-detail-row > .company-tabs button,
 .detail-page > .company-tabs button{font-size:12.5px;letter-spacing:-.1px}
}
.detail-fixed-bottom{position:fixed;left:50%;bottom:0;z-index:45;width:100%;max-width:430px;transform:translateX(-50%);
 background:rgba(255,255,255,.96);backdrop-filter:blur(12px);border-top:1px solid rgba(7,119,94,.10);box-shadow:0 -4px 16px rgba(12,35,29,.06)}
.detail-fixed-bottom .dbar{position:static;left:auto;bottom:auto;transform:none;width:auto;max-width:none;display:flex;gap:8px;padding:8px 14px 0;background:transparent;backdrop-filter:none;border-top:0;border-radius:0}
.detail-fixed-bottom .dbar .mkbtn{flex:1;min-height:42px;border-radius:12px;font-weight:700}
.company-bottom-nav{display:flex;align-items:stretch;justify-content:space-between;gap:8px;padding:8px 12px calc(9px + env(safe-area-inset-bottom,0px));background:#fff;border-top:1px solid #e7efec}
.company-bottom-nav .company-nav-btn{appearance:none;display:inline-flex;align-items:center;justify-content:center;gap:4px;flex:0 0 auto;min-width:88px;min-height:44px;padding:8px 12px;border:1px solid #cfe7dc;border-radius:12px;background:#e8f4ee;color:#0a6350;font:inherit;font-size:13px;font-weight:700;line-height:1.2;text-decoration:none;cursor:pointer;white-space:nowrap}
.company-bottom-nav .company-nav-btn:hover{background:#dcefe5}
.company-bottom-nav .company-nav-btn[aria-disabled="true"]{background:#f5faf8;border-color:#e3eeea;color:#9aaba6;cursor:default;opacity:.72}
.company-bottom-nav .company-nav-btn svg{width:18px;height:18px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round;flex:none}
.company-bottom-nav .company-position{flex:1;display:flex;align-items:center;justify-content:center;min-width:52px;font-size:13px;font-weight:600;color:#5f746f;font-variant-numeric:tabular-nums;white-space:nowrap}
.company-bottom-nav .company-position strong{color:#07775e;font-weight:750}
@media(min-width:900px){
 .detail-page{padding-bottom:160px}
 .ddetails{display:block;padding:16px 6px 0}
 .detail-page .dpanel-grid{grid-template-columns:minmax(0,1.08fr) minmax(0,.92fr);gap:16px}
 .detail-page > .company-tabs{margin:16px 6px 0}
 .detail-fixed-bottom{left:auto;right:24px;bottom:20px;transform:none;max-width:400px;border:1px solid rgba(7,119,94,.10);border-radius:16px;overflow:hidden;box-shadow:0 8px 24px rgba(12,35,29,.14)}
 .dsheet{bottom:24px}
}


/* ── 双选会修订：排行榜前三奖牌（金/银/铜）与岗位行、详情页新版组件 ── */
#matchbox #mres .rank-list > a.row .rank-jobs{display:block;margin-top:4px;font-size:13px;color:#3f6257;line-height:1.55;overflow-wrap:anywhere}
#matchbox #mres .rank-list > a.row .rank-meta-text{min-width:0;overflow-wrap:anywhere}
#matchbox #mres .rank-list > a.row.medal{min-height:112px;padding:16px 20px;border-radius:18px}
#matchbox #mres .rank-list > a.row.medal.m1{min-height:135px;background:linear-gradient(112deg,#fff4d7,#fffefa);border-color:#ecd8a0;box-shadow:0 6px 22px rgba(180,130,30,.14)}
#matchbox #mres .rank-list > a.row.medal.m2{background:linear-gradient(112deg,#edf4f7,#fff);border-color:#d0dfe3;box-shadow:0 4px 16px rgba(70,90,110,.07)}
#matchbox #mres .rank-list > a.row.medal.m3{background:linear-gradient(112deg,#fbefe6,#fff);border-color:#f0dcca;box-shadow:0 4px 16px rgba(140,90,50,.07)}
#matchbox #mres .rank-list > a.row.medal::before{content:none}
#matchbox #mres .rank-list > a.row.medal .rank-label{flex:0 0 42px;width:42px;height:47px;border-radius:0;clip-path:polygon(50% 0,95% 25%,95% 75%,50% 100%,5% 75%,5% 25%);color:#fff;font-size:22px;font-weight:750;line-height:47px;text-shadow:0 1px 3px #593c1d77}
#matchbox #mres .rank-list > a.row.medal .rank-label::before{content:"";position:absolute;inset:2px;width:auto;height:auto;clip-path:inherit;background:linear-gradient(140deg,#fff7,transparent 60%);-webkit-mask:none;mask:none;pointer-events:none}
#matchbox #mres .rank-list > a.row.medal.m1 .rank-label{flex-basis:42px;width:42px;height:47px;font-size:22px;line-height:47px;background:linear-gradient(135deg,#f6cc73,#ce861b)}
#matchbox #mres .rank-list > a.row.medal.m2 .rank-label{background:linear-gradient(135deg,#d9dde8,#9299ac)}
#matchbox #mres .rank-list > a.row.medal.m3 .rank-label{background:linear-gradient(135deg,#e7bfa5,#b77b5c)}
#matchbox #mres .rank-list > a.row.medal .nm > b{font-size:18px}
#matchbox #mres .rank-list > a.row.medal.m1 .nm > b{font-size:24px}
#matchbox #mres .rank-list > a.row.medal .sc{font-size:34px;color:#0f7c63}
#matchbox #mres .rank-list > a.row.medal.m1 .sc{font-size:48px;color:#0a6350}
@media(max-width:640px){
 #matchbox #mres .rank-list > a.row.medal{min-height:106px;padding:14px 12px}
 #matchbox #mres .rank-list > a.row.medal.m1{min-height:122px}
 #matchbox #mres .rank-list > a.row.medal .rank-label{flex-basis:30px;width:30px;height:35px;font-size:17px;line-height:35px}
 #matchbox #mres .rank-list > a.row.medal.m1 .rank-label{flex-basis:38px;width:38px;height:43px;font-size:20px;line-height:43px}
 #matchbox #mres .rank-list > a.row.medal .nm > b{font-size:16px}
 #matchbox #mres .rank-list > a.row.medal.m1 .nm > b{font-size:18px}
 #matchbox #mres .rank-list > a.row.medal .sc{font-size:28px}
 #matchbox #mres .rank-list > a.row.medal.m1 .sc{font-size:32px}
}

/* 详情页：头部岗位行与职Q评分 */
.detail-page .pass-jobs{margin:6px 0 0;font-size:12px;line-height:1.6;color:#eaf8f1;overflow-wrap:anywhere}
.detail-page .pass-zq{display:inline-flex;align-items:center;gap:4px;margin-top:5px;font-size:11.5px;line-height:1.5;color:#d6efe5}
.detail-page .pass-zq span{color:#ffe297}
.detail-page .pass-zq b{color:#fff;font-size:12.5px;font-weight:750}

/* 详情页：匹配岗位列表 */
.detail-page .mj-item{padding:11px 12px;border:1px solid var(--line);border-radius:13px;background:#fbfdfc;margin-top:8px}
.detail-page .mj-item.is-main{background:#f1f9f5;border-color:#cfe7dc}
.detail-page .mj-item:first-of-type{margin-top:0}
.detail-page .mj-title{display:flex;align-items:center;flex-wrap:wrap;gap:6px}
.detail-page .mj-title b{font-size:15px;font-weight:750;color:var(--ink);line-height:1.45;overflow-wrap:anywhere}
.detail-page .mj-tag{display:inline-flex;align-items:center;padding:1px 7px;border-radius:999px;background:#07775e;color:#fff;font-size:10.5px;font-weight:650;line-height:1.6}
.detail-page .mj-row{display:flex;align-items:center;flex-wrap:wrap;gap:5px 6px;margin-top:4px;font-size:12.5px;color:#2e473f}
.detail-page .mj-row b{font-weight:650;overflow-wrap:anywhere}
.detail-page .mj-src{margin-top:4px;font-size:11px;line-height:1.65;color:var(--mut);overflow-wrap:anywhere}
.detail-page .mj-src a{font-weight:650;text-decoration:none;border-bottom:1px solid currentColor}

/* 详情页：问题高亮 */
.detail-page .qtext mark, mark{color:#006143;background:linear-gradient(transparent 56%,#d6f4e2 56%);font-weight:700;padding:0}

/* 详情页：拍照记录 2:1 按钮 + 缩略图条 */
.detail-page .photo-actions{display:flex;gap:10px;margin:16px 0 10px}
.detail-page .pa-btn{appearance:none;display:inline-flex;align-items:center;justify-content:center;gap:6px;height:48px;border:0;border-radius:13px;font:inherit;font-size:14px;font-weight:650;cursor:pointer;white-space:nowrap}
.detail-page .pa-btn svg{width:20px;height:20px;flex:none}
.detail-page .pa-cam{flex:2;background:#07775e;color:#fff}
.detail-page .pa-cam:hover{background:#066a53}
.detail-page .pa-alb{flex:1;background:#e2f4eb;color:#07775e}
.detail-page .pa-alb:hover{background:#d6eee2}
.detail-page .photo-strip{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:0 0 10px}
.detail-page .ph-item{position:relative;display:inline-flex;flex-direction:column;align-items:center;gap:2px;font-size:10.5px;line-height:1.4;color:#5f746f}
.detail-page .ph-item img{width:62px;height:62px;object-fit:cover;border-radius:10px;border:1px solid var(--line);display:block}
.detail-page .ph-item.is-fail img{outline:2px solid #e0a23c;outline-offset:1px}
.detail-page .ph-item button{appearance:none;border:1px solid #cfe7dc;background:#fff;color:#07775e;border-radius:999px;font-size:10.5px;padding:1px 8px;cursor:pointer}
.detail-page .ph-count{font-size:11.5px;color:var(--mut);margin-left:2px}
.site-capture{display:none !important}

/* 详情页：员工口碑 */
.detail-page .review-card .review-sum{background:#f1f8f4;border-radius:15px;padding:12px 13px}
.detail-page .review-card .review-sum p{margin:0;font-size:13px;line-height:1.75;color:#223b34;overflow-wrap:anywhere}
.detail-page .review-card .review-sum p.fine{font-size:12px;color:var(--mut)}
.detail-page .review-mentions{margin-top:9px;font-size:12.5px;line-height:1.65;color:#3f6257;overflow-wrap:anywhere}
.detail-page .rv-line{margin-top:5px;font-size:11.5px;line-height:1.65;color:var(--mut);overflow-wrap:anywhere}

/* 详情页：雷达图例、权重表、差异 */
.detail-page .radar-box svg{max-width:360px}
.detail-page .radar-legend{display:flex;justify-content:center;flex-wrap:wrap;gap:6px 18px;font-size:12.5px;color:#426459;margin:0 0 14px}
.detail-page .radar-legend span::before{content:"";display:inline-block;width:19px;border-top:3px solid #007657;vertical-align:middle;margin-right:6px}
.detail-page .radar-legend span+span::before{border-top:2px dashed #9b681f}
.detail-page .tbl{width:100%;font-size:13px;border-collapse:collapse;text-align:right;margin:0 0 14px}
.detail-page .tbl td,.detail-page .tbl th{padding:7px 4px;border-bottom:1px solid #e3ede9}
.detail-page .tbl th{color:#426459;font-weight:650}
.detail-page .tbl td:first-child,.detail-page .tbl th:first-child{text-align:left}
.detail-page .tbl td:last-child{color:var(--g);font-weight:700}
.detail-page .match-diff{display:flex;flex-direction:column;gap:8px;margin:4px 0 0}
.detail-page .md-block{padding:10px 12px;border-radius:13px;border:1px solid var(--line);background:#fbfdfc}
.detail-page .md-adv{background:#f1f9f5;border-color:#cfe7dc}
.detail-page .md-gap{background:#fff8ed;border-color:#f0dfc0}
.detail-page .md-miss{background:#f6f7f8;border-color:#e1e8e6}
.detail-page .md-h{font-size:11.5px;font-weight:700;color:#436057;margin-bottom:4px}
.detail-page .md-line{display:flex;justify-content:space-between;gap:10px;font-size:12.5px;line-height:1.7;color:#2e473f}
.detail-page .md-line b{font-weight:650;flex:none}
.detail-page .md-line span{min-width:0;text-align:right;color:#526862;overflow-wrap:anywhere}

/* 详情页：主营业务框 */
.detail-page .seg-box{margin:0 0 12px;padding:10px 12px;border-radius:13px;background:var(--light);border:1px solid var(--line)}
.detail-page .seg-box p{margin:0;font-size:12.5px;line-height:1.7;color:#2e473f;overflow-wrap:anywhere}
.detail-page .seg-box .mj-src{margin-top:4px}

/* 详情页：画像 facts（div 分组） */
.detail-page dl.facts{display:grid;grid-template-columns:88px minmax(0,1fr);gap:0;margin:0 0 8px}
.detail-page dl.facts>div{display:contents}
.detail-page dl.facts dt,.detail-page dl.facts dd{margin:0;padding:7px 0;border-top:1px solid var(--line);font-size:12px;line-height:1.65}
.detail-page dl.facts dt{color:var(--mut)}
.detail-page dl.facts dd{color:#334a44;overflow-wrap:anywhere}
.detail-page dl.facts>div:first-child dt,.detail-page dl.facts>div:first-child dd{border-top:0}
.detail-page .kv-lines{margin:4px 0 0}
.detail-page .kv-line{display:flex;gap:10px;padding:7px 0;border-top:1px solid var(--line);font-size:12px;line-height:1.65}
.detail-page .kv-line b{flex:none;min-width:62px;color:var(--mut);font-weight:650}
.detail-page .kv-line span{flex:1;min-width:0;color:#334a44;overflow-wrap:anywhere}

/* ── 2026-12-18 交付前显示层修订：紧凑榜单、筛选搜索、详情顺序与固定栏 ── */
#matchbox #mres .rank-heading{display:flex;flex-direction:column;align-items:stretch;justify-content:flex-start;gap:7px;margin:0 0 9px;padding:0 2px;border-bottom:0;flex-wrap:nowrap}
#matchbox #mres .rank-head-top{display:flex;align-items:center;justify-content:space-between;gap:8px;min-width:0}
#matchbox #mres .rank-heading .rank-title{margin:0;font-size:21px;line-height:1.25}
#matchbox #mres .rank-toolbar{display:flex;align-items:center;gap:8px;min-width:0;flex-wrap:nowrap}
#matchbox #mres .rank-sorts{display:flex;align-items:center;gap:4px;flex:0 0 auto;padding:0;border:0;border-radius:0;background:transparent;min-width:0}
#matchbox #mres .rank-sorts button{padding:7px 8px 9px;font-size:14px;font-weight:650;line-height:1.3;min-height:34px;border-bottom:3px solid transparent;border-radius:0;background:transparent;white-space:nowrap}
#matchbox #mres .rank-sorts button[aria-pressed="true"]{color:#0f7c63;border-bottom-color:#0f7c63;background:transparent}
#matchbox #mres .rank-filter{position:relative;flex:none}
#matchbox #mres .rank-filter>summary{list-style:none;display:inline-flex;align-items:center;gap:5px;box-sizing:border-box;min-height:32px;padding:5px 11px;border:1px solid #cfe3d9;border-radius:999px;background:#fff;color:#0a6350;font-size:12.5px;font-weight:650;line-height:1.4;white-space:nowrap;cursor:pointer}
#matchbox #mres .rank-filter>summary::-webkit-details-marker{display:none}
#matchbox #mres .rank-filter>summary::after{content:"▾";font-size:10px;color:#6e827c;line-height:1}
#matchbox #mres .rank-filter[open]>summary::after{content:"▴"}
#matchbox #mres .rank-filter>summary[data-count]::before{content:attr(data-count);display:inline-flex;align-items:center;justify-content:center;min-width:17px;height:17px;padding:0 4px;border-radius:999px;background:#0f7c63;color:#fff;font-size:10.5px;font-weight:700;line-height:1}
#matchbox #mres .rank-filter-panel{position:absolute;right:0;top:calc(100% + 6px);z-index:30;display:flex;flex-direction:column;gap:6px;width:190px;padding:8px;border:1px solid #dfeae4;border-radius:14px;background:#fff;box-shadow:0 10px 28px rgba(17,62,49,.16)}
#matchbox #mres .rank-filter-panel .btn{display:flex;align-items:center;justify-content:center;width:100%;min-height:34px;padding:6px 10px;border-radius:10px;font-size:12.5px;text-align:center}
#matchbox #mres .rank-search{position:relative;display:flex;align-items:center;flex:1 1 120px;max-width:220px;min-width:0;margin-left:auto}
#matchbox #mres #rank-search{appearance:none;-webkit-appearance:none;box-sizing:border-box;width:100%;height:34px;margin:0;padding:0 28px 0 12px;border:1px solid #cfe3d9;border-radius:999px;background:#fff;color:#13231f;font:inherit;font-size:12.5px;line-height:1.4;outline:none}
#matchbox #mres #rank-search::placeholder{color:#8aa39a}
#matchbox #mres #rank-search:focus{border-color:#0f7c63;box-shadow:0 0 0 3px rgba(15,124,99,.12)}
#matchbox #mres #rank-search::-webkit-search-cancel-button{-webkit-appearance:none;display:none}
#matchbox #mres .rank-search-clear{position:absolute;right:4px;top:50%;display:block;width:24px;height:24px;padding:0;border:0;border-radius:50%;background:#eef7f3;color:#45655c;font:inherit;font-size:15px;line-height:22px;cursor:pointer;text-align:center;transform:translateY(-50%)}
#matchbox #mres .rank-search-clear[hidden]{display:none}
#matchbox #mres .rank-hidden{margin:0 0 8px;font-size:12.5px}
#matchbox #mres .rank-hidden button{min-height:32px}
#matchbox #mres .match-event-bar{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:nowrap;min-width:0;margin:0 0 9px;padding:7px 10px 7px 12px;border-radius:12px}
#matchbox #mres .match-event-where{display:flex;align-items:center;gap:6px;flex-wrap:nowrap;flex:1 1 auto;min-width:0}
#matchbox #mres .match-event-name{min-width:0;flex:0 1 auto;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;overflow-wrap:normal;font-size:13px;line-height:1.4}
#matchbox #mres .match-event-pill{flex:none;padding:1px 7px;font-size:10.5px;line-height:1.6}
#matchbox #mres .match-switch{flex:none;min-height:30px;padding:4px 10px;font-size:12px;line-height:1.3}
#matchbox #mres .rank-list > a.row .question{display:none !important}

/* 详情页头部与资料区 */
.detail-page .pass-score{margin-top:0}
.detail-page .pass-zq{margin-top:7px}
.detail-page .job-booth{display:inline-flex;align-items:center;padding:2px 9px;border-radius:999px;background:#eaf6f0;border:1px solid #cfe7dc;color:#0a6350;font-size:11.5px;font-weight:700;line-height:1.6;white-space:nowrap}
.detail-page .job-src-line{display:flex;gap:8px;padding:5px 0;border-top:1px dashed var(--line);font-size:11.5px;line-height:1.65}
.detail-page .job-src-line:first-of-type{border-top:0}
.detail-page .job-src-line b{flex:none;min-width:56px;color:#3a554c;font-weight:650}
.detail-page .job-src-line span{flex:1;min-width:0;overflow-wrap:anywhere}
.detail-page #sec-more-questions .qrow{display:flex;gap:10px;padding:11px 0;border-top:1px solid var(--line)}
.detail-page #sec-more-questions .qrow:first-of-type{border-top:0;padding-top:2px}
.detail-page #sec-more-questions details.more{margin-top:0}
.detail-page .md-stats{margin-top:7px}
.detail-page .md-stats>summary{font-size:11px;padding:5px 8px;border-radius:8px}
.detail-page .md-stats .fine{padding:6px 2px 0}
.detail-page #sec-job .card-head{align-items:center}

/* 岗位摘要仅展示本岗事实；详情、其余匹配岗位按需展开。 */
body.detail-report #mres .company-report-nav{max-width:1080px;justify-content:space-between;align-items:center;margin-bottom:10px}
.detail-page #sec-job .card-head{margin-bottom:5px}
.detail-page #sec-job .mj-item.is-main{margin:0;padding:0;border:none;background:transparent}
.detail-page #sec-job .mj-title{display:block}
.detail-page #sec-job .mj-tag{margin-inline-start:6px;vertical-align:middle;white-space:nowrap}
.detail-page #sec-job .job-tags{align-items:center;gap:5px;margin:6px 0 0}
.detail-page #sec-job .city-more{font:inherit;font-size:12px;line-height:1.5;margin:0;padding:3px 9px}
.detail-page .job-folds{display:flex;flex-wrap:wrap;gap:0 12px;border-top:1px solid var(--line);margin-top:10px}
.detail-page .job-folds details{flex:0 1 auto;min-width:0;max-width:100%;margin:0;padding:0;border:0}
.detail-page .job-folds details[open]{flex-basis:100%;padding-bottom:10px}
#matchbox #mres .detail-page .job-folds summary::before{content:none;display:none}
#matchbox #mres .detail-page .job-folds details{margin:0}
#matchbox #mres .detail-page .job-folds details>summary{margin:0;padding:0}
.detail-page .job-folds summary{display:flex;align-items:center;gap:5px;min-height:36px;font-size:12.5px;line-height:1.5;font-weight:650;cursor:pointer;list-style:none;color:var(--g)}
.detail-page .job-folds summary::-webkit-details-marker{display:none}
.detail-page .job-folds summary::after{content:'';width:5px;height:5px;border:solid currentColor;border-width:0 1.5px 1.5px 0;transform:translateY(-1px) rotate(45deg)}
.detail-page .job-folds details[open]>summary::after{transform:translateY(2px) rotate(225deg)}
.detail-page #sec-job{padding-bottom:4px}
.detail-page #sec-job .job-src-line{font-size:13px;line-height:1.7}
@media(max-width:899px){
 body.detail-report #mres .company-report-nav{max-width:430px;margin-bottom:8px}
 .detail-page .pass{padding:11px 16px}
 .detail-page .pass-co h1{font-size:18px}
 .detail-page .pass-meta,.detail-page .pass-zq{margin-top:3px}
 #matchbox #mres .company-detail-row > .company-tabs{grid-template-columns:minmax(108px,1.35fr) 1fr 1fr;margin:9px 0 0}
 #matchbox #mres .company-detail-row > .company-tabs button{min-height:43px;padding:9px 2px 7px;font-size:14px}
 .detail-page .ddetails{padding:9px 0 0}
 .detail-page .dpanel-grid>.dcol-main{gap:9px}
 .detail-page #sec-job{padding:11px 14px 2px}
 .detail-page .job-folds{margin-top:7px}
 .detail-page #sec-questions{padding:12px 14px}
 .detail-page #sec-questions .qrow{padding:6px 0}
 .detail-page #sec-questions .photo-actions{margin:8px 0 2px}
 .detail-page #sec-questions .qtext{margin-top:0}
 .detail-page #sec-job .city-more{padding:3px 2px}
 .detail-page #sec-job .job-tags .tag{padding-inline:7px}
 .detail-page #sec-questions .card-head{margin-bottom:5px}
}
@media(max-width:350px){
 .detail-page .pass{padding:10px 13px}
 .detail-page #sec-job,.detail-page #sec-questions{padding-inline:12px}
}
/* 底部操作栏：手机保持固定并预留安全区；桌面进入正文流，不再压住内容 */
.detail-page{padding-bottom:calc(16px + env(safe-area-inset-bottom,0px))}
@media(max-width:640px){
 #matchbox #mres .rank-heading{gap:6px;margin-bottom:8px}
 #matchbox #mres .rank-heading .rank-title{font-size:20px}
 #matchbox #mres .rank-sorts{gap:2px}
 #matchbox #mres .rank-sorts button{padding:6px 7px 8px;font-size:13.5px;min-height:32px}
 #matchbox #mres .rank-search{flex:1 1 86px;max-width:none}
 #matchbox #mres #rank-search{height:32px;padding:0 26px 0 10px;font-size:12px}
 #matchbox #mres .rank-search-clear{right:3px;width:22px;height:22px;font-size:14px;line-height:20px}
 #matchbox #mres .rank-list{gap:9px}
 #matchbox #mres .rank-list > a.row{padding:11px 12px;border-radius:15px}
 #matchbox #mres .rank-list > a.row.medal,
 #matchbox #mres .rank-list > a.row.medal.m1{min-height:0;padding:11px 12px;border-radius:15px}
 #matchbox #mres .rank-list > a.row .rowhead{gap:9px}
 #matchbox #mres .rank-list > a.row .nm{gap:4px}
 #matchbox #mres .rank-list > a.row .nm > b{font-size:15.5px;line-height:1.4}
 #matchbox #mres .rank-list > a.row.medal .nm > b{font-size:15.5px;line-height:1.4}
 #matchbox #mres .rank-list > a.row.medal.m1 .nm > b{font-size:17.5px;line-height:1.35}
 #matchbox #mres .rank-list > a.row .rank-meta{gap:3px 6px;font-size:12px;line-height:1.45}
 #matchbox #mres .rank-list > a.row .rank-jobs{margin-top:1px;font-size:12.5px;line-height:1.4}
 #matchbox #mres .rank-list > a.row .mkbtns{margin-top:2px;gap:4px}
 #matchbox #mres .rank-list > a.row .rank-chevron{margin-right:1px}
 #matchbox #mres .rank-pager{margin-top:12px}
}
@media(max-width:340px){
 #matchbox #mres .rank-toolbar{flex-wrap:wrap}
 #matchbox #mres .rank-sorts{flex:1 1 100%}
 #matchbox #mres .rank-search{flex:1 1 100%;max-width:none;margin-left:0}
}
@media(min-width:900px){
 .detail-page{padding-bottom:24px}
 .detail-fixed-bottom{position:static;left:auto;right:auto;bottom:auto;width:auto;max-width:none;margin:16px 6px 0;border:1px solid rgba(7,119,94,.10);border-radius:16px;overflow:hidden;background:#fff;box-shadow:0 4px 16px rgba(12,35,29,.06);backdrop-filter:none;transform:none}
 .detail-page .detail-fixed-bottom .dbar{position:static;left:auto;right:auto;bottom:auto;width:auto;max-width:none;display:flex;gap:8px;padding:12px 14px 0;border:0;border-radius:0;background:transparent;box-shadow:none;backdrop-filter:none;transform:none}
 .detail-fixed-bottom .company-bottom-nav{padding-bottom:10px;background:transparent;border-top:1px solid #e7efec}
}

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
    return '<div class="jobbox job-empty">未查到岗位'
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
        ? "上传名单文件、贴网址或直接粘贴"
        : "上传名单文件、贴网址或直接粘贴") + '</p>'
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

  function rosterBusySignal(busy, eventId){
    if (!rosterOnly) return;
    try {
      wrap.dispatchEvent(new CustomEvent("roster-busy", {
        bubbles: true, detail: { busy: !!busy, eventId: eventId || "" }
      }));
    } catch (e) {}
  }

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

    let targetEvent = "";
    if (rosterOnly) {
      targetEvent = (typeof fairEventId === "function" ? fairEventId() : "") || "";
      if (!targetEvent) { stat.textContent = "请先选择场次，再导入名单。"; return; }
      const rawLines = raw && !urlImport ? raw.split(/\r?\n/).filter(x => x.trim()).length : 0;
      if (typeof window.__rosterConfirm === "function") {
        let confirmed = false;
        try {
          confirmed = await window.__rosterConfirm({
            eventId: targetEvent, names: all.slice(), count: all.length, rawLines: rawLines
          });
        } catch (e) { confirmed = false; }
        if (!confirmed) { stat.textContent = "已取消，未搜索也未写入名单。"; return; }
      }
      if (((typeof fairEventId === "function" ? fairEventId() : "") || "") !== targetEvent) {
        stat.textContent = "场次已切换，已取消本次搜索。";
        return;
      }
      rosterBusySignal(true, targetEvent);
    }

    try {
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
      if (rosterOnly && (((typeof fairEventId === "function" ? fairEventId() : "") || "") !== targetEvent)) {
        report.failed = true;
        report.error = "场次已切换，已停止本次搜索";
        report.finished = true;
        updateSearchReport(report);
        stat.textContent = "场次已切换，已停止本次搜索；未写入任何名单。";
        btn.disabled = false; btn.textContent = "搜索";
        return;
      }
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
    let saved = 0, rebuilding = false, saveError = "";
    if (rosterOnly && (((typeof fairEventId === "function" ? fairEventId() : "") || "") !== targetEvent)) {
      saveError = "场次已切换，未写入本场名单";
    } else {
      try {
        const rr = await fetch("/api/fair/roster", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            names: all,
            /* rosterOnly 使用确认时冻结的场次；其他入口沿用当前场次。 */
            fair_id: (typeof fairEventId === 'function' && !rosterOnly ? fairEventId() : (rosterOnly ? targetEvent : "")),
            missing: (report.missed || []).map(m => ({ name: m.name, note: m.note || "" }))
          })
        });
        let rj = null;
        try { rj = await rr.json(); } catch (e) {}
        const okBody = rj && rj.ok !== false && (rj.ok === true || typeof rj.count === "number");
        if (!rr.ok || !okBody) {
          throw new Error((rj && rj.error) || ("写入失败（HTTP " + rr.status + "）"));
        }
        saved = Number(rj.count || 0);
        if (!saved) throw new Error("服务未返回写入企业数量");
        rebuilding = !!(rj.rebuilding || rj.busy);
      } catch (e) {
        saveError = (e && e.message) || "名单写入失败";
      }
    }
    stat.innerHTML = "搜索完成：名单 <b>" + all.length + "</b> 家 · 补到岗位 <b>"
      + gotTotal + "</b> 家 · 没抓到 <b>" + missTotal + "</b> 家（仍保留，按企业资料参与匹配）· 耗时 "
      + secs + " 秒<br>现在匹配池里共 <b>" + POOL.length + "</b> 家企业。"
      + (saveError
          ? '<br><b>⚠ 名单写入失败：' + esc2(saveError) + '。</b> 本场名单未确认保存，请重试。'
          : "<br>名单已落库（<b>" + saved + "</b> 家），榜单将只排这些企业"
            + (rebuilding ? "；排行正在后台按名单重排，约半分钟，稍后刷新即见。" : "。"))
      + (rosterOnly && !saveError
          ? '<br>名单已就绪，<a href="/match.html"><b>去匹配端看排行 →</b></a>'
          : "");
    stat.classList.toggle("ok", !saveError);
    stat.classList.toggle("warn", !!saveError);
    if (rosterOnly && !saveError) {
      try {
        wrap.dispatchEvent(new CustomEvent("roster-saved", {
          bubbles: true, detail: { eventId: targetEvent, count: saved }
        }));
      } catch (e) {}
    }
    btn.textContent = "重新搜索";
    btn.disabled = false;
    } finally {
      if (rosterOnly) rosterBusySignal(false, targetEvent);
    }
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
