"""Flask dashboard for ZERO — Young Master 3D Studio.

Local-only by default (binds 127.0.0.1). The dashboard is a thin client over
:class:`zero.app.ZeroStudio`: projects, assets, workflows, approvals, events,
providers and studios. Artifact serving is restricted to files inside the
configured data directory.
"""
from __future__ import annotations

import hmac
import html as _html
import json
import os
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from flask import Flask, Response, abort, jsonify, request, send_file

from .. import BRAND_LINE, PRODUCT_NAME, VERSION
from ..errors import NotFound, ValidationError, ZeroError

# --------------------------------------------------------------------------
# REST boundary allowlists (Phase 2.0.1). Values outside these sets are
# rejected with 400 at the HTTP layer before they can reach the studios.
# --------------------------------------------------------------------------
PROJECT_KINDS = ("general", "short", "education", "music", "architecture", "character")
PLAN_KINDS = ("short", "education", "music", "architecture", "character", "custom")
MEDIA_EXTENSIONS = {
    ".mp4", ".mov", ".mkv", ".webm", ".mp3", ".wav", ".m4a", ".ogg",
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".srt", ".ass", ".json",
}
AUDIO_EXTENSIONS = {".wav", ".mp3", ".m4a", ".ogg", ".mp4", ".mov", ".mkv", ".webm"}
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
MAX_PROJECT_NAME = 120
MAX_DESCRIPTION_CHARS = 1000
MAX_REQUEST_CHARS = 4000
MAX_SPEAK_CHARS = 5000
MAX_BODY_BYTES = 1_048_576


def _is_loopback(host: str) -> bool:
    return (host or "").strip().lower() in LOOPBACK_HOSTS

DASHBOARD_CSS = """:root{
--bg:#0b0a12;--panel:#15131f;--panel-2:#1a1828;--inset:#0d0c16;
--border:#27243a;--border-strong:#3a3554;
--text:#f0eef7;--muted:#9d98b3;--faint:#6f6a87;
--accent:#e5346b;--accent-2:#8b5cf6;--accent-soft:rgba(229,52,107,.14);
--good:#34d399;--good-bg:rgba(52,211,153,.13);
--warn:#fbbf24;--warn-bg:rgba(251,191,36,.13);
--bad:#f87171;--bad-bg:rgba(248,113,113,.13);
--info:#7dd3fc;--info-bg:rgba(125,211,252,.12);
--radius:16px;--shadow:0 10px 30px rgba(0,0,0,.35),0 2px 8px rgba(0,0,0,.25);
--focus:0 0 0 3px rgba(229,52,107,.35)}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{font-family:"Segoe UI",system-ui,-apple-system,"Helvetica Neue",sans-serif;font-size:15px;line-height:1.55;color:var(--text);margin:0;min-height:100vh;
background:
 radial-gradient(900px 480px at 12% -8%,rgba(229,52,107,.16),transparent 60%),
 radial-gradient(900px 520px at 92% -10%,rgba(139,92,246,.15),transparent 60%),
 radial-gradient(700px 500px at 50% 115%,rgba(56,189,248,.07),transparent 60%),
 var(--bg)}
::selection{background:rgba(229,52,107,.45)}
header{position:sticky;top:0;z-index:20;padding:14px 28px;display:flex;justify-content:space-between;align-items:center;gap:16px;
background:rgba(13,12,22,.78);backdrop-filter:blur(14px);-webkit-backdrop-filter:blur(14px);border-bottom:1px solid var(--border)}
.brand-wrap{display:flex;align-items:center;gap:14px;min-width:0}
.brand-mark{width:44px;height:44px;flex:0 0 auto;display:grid;place-items:center;border-radius:12px;font-size:22px;font-weight:800;color:#fff;
background:linear-gradient(135deg,var(--accent),var(--accent-2));box-shadow:0 6px 18px rgba(229,52,107,.45),inset 0 1px 0 rgba(255,255,255,.35)}
h1{margin:0;font-size:20px;font-weight:700;letter-spacing:.2px;white-space:nowrap}
.brand{color:var(--muted);font-size:12.5px;margin-top:2px;letter-spacing:.04em}
.live{display:inline-flex;align-items:center;gap:7px;font-size:12px;color:var(--muted);border:1px solid var(--border);border-radius:999px;padding:6px 12px;background:rgba(21,19,31,.7)}
.live .dot{width:8px;height:8px;border-radius:50%;background:var(--good);box-shadow:0 0 0 0 rgba(52,211,153,.5);animation:pulse 2s infinite}
.live .dot.off{background:#5b5673;animation:none;box-shadow:none}
@keyframes pulse{0%{box-shadow:0 0 0 0 rgba(52,211,153,.45)}70%{box-shadow:0 0 0 7px rgba(52,211,153,0)}100%{box-shadow:0 0 0 0 rgba(52,211,153,0)}}
main{padding:26px 28px 10px;max-width:1440px;margin:0 auto;display:grid;grid-template-columns:repeat(auto-fit,minmax(330px,1fr));gap:18px;align-items:start}
.hero{grid-column:1/-1;padding:26px 30px;border-radius:var(--radius);border:1px solid var(--border);position:relative;overflow:hidden;
background:linear-gradient(120deg,rgba(229,52,107,.16),rgba(139,92,246,.10) 55%,rgba(21,19,31,.4)),var(--panel);box-shadow:var(--shadow)}
.hero::after{content:"";position:absolute;inset:auto -60px -90px auto;width:280px;height:280px;border-radius:50%;background:radial-gradient(circle,rgba(229,52,107,.28),transparent 65%)}
.hero .eyebrow{font-size:11px;font-weight:700;letter-spacing:.22em;color:#f9a8c0;text-transform:uppercase}
.hero .tagline{margin:8px 0 0;font-size:19px;line-height:1.45;max-width:760px;color:var(--text);position:relative;z-index:1}
.hero .tagline .grad{background:linear-gradient(90deg,#fb7185,#a78bfa);-webkit-background-clip:text;background-clip:text;color:transparent;font-weight:700}
.card{background:linear-gradient(180deg,var(--panel-2),var(--panel));border:1px solid var(--border);border-radius:var(--radius);padding:18px 20px;box-shadow:var(--shadow);transition:border-color .18s ease,transform .18s ease;scroll-margin-top:96px}
.head-actions{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.quick-actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:14px;position:relative;z-index:1}
.qa{display:inline-flex;align-items:center;gap:6px;font-size:12.5px;font-weight:600;color:var(--text);text-decoration:none;
background:rgba(255,255,255,.06);border:1px solid var(--border-strong);border-radius:999px;padding:6px 13px;transition:background .15s ease,transform .15s ease,border-color .15s ease}
.qa:hover{text-decoration:none;color:#fff;background:rgba(229,52,107,.28);border-color:rgba(229,52,107,.55);transform:translateY(-1px)}
.hint{font-size:11.5px;color:var(--faint);line-height:1.5;margin:2px 0 10px}
.empty{display:block;text-align:center;color:var(--muted);font-size:13px;line-height:1.6;
border:1.5px dashed var(--border-strong);border-radius:12px;padding:16px 14px;margin:6px 0;background:var(--inset)}
:root[data-theme="light"]{
--bg:#f4f1fa;--panel:#ffffff;--panel-2:#faf8ff;--inset:#f1edfa;
--border:#ddd5ef;--border-strong:#c2b4e6;
--text:#262040;--muted:#60597f;--faint:#8d86ab;
--shadow:0 10px 26px rgba(80,60,140,.10),0 2px 6px rgba(80,60,140,.08);
--focus:0 0 0 3px rgba(229,52,107,.28)}
:root[data-theme="light"] body{background:
 radial-gradient(900px 480px at 12% -8%,rgba(229,52,107,.10),transparent 60%),
 radial-gradient(900px 520px at 92% -10%,rgba(139,92,246,.10),transparent 60%),
 radial-gradient(700px 500px at 50% 115%,rgba(56,189,248,.08),transparent 60%),var(--bg)}
:root[data-theme="light"] header{background:rgba(255,255,255,.82)}
:root[data-theme="light"] .live{background:rgba(255,255,255,.75)}
:root[data-theme="light"] pre{color:#3d3658}
:root[data-theme="light"] .pill{background:rgba(96,89,127,.10);color:#4c4570}
:root[data-theme="light"] .qa{background:rgba(255,255,255,.65)}
:root[data-theme="light"] .qa:hover{color:#fff}
:root[data-theme="light"] .hero{background:linear-gradient(120deg,rgba(229,52,107,.13),rgba(139,92,246,.09) 55%,rgba(255,255,255,.5)),var(--panel)}
:root[data-theme="light"] button.secondary:hover{background:#efeafc}
.card:hover{border-color:var(--border-strong)}
.card h2{margin:0;font-size:15px;font-weight:650;letter-spacing:.01em}
.card.full{grid-column:1/-1}
.card-head{display:flex;align-items:center;gap:10px;margin:0 0 12px;padding-bottom:12px;border-bottom:1px solid var(--border)}
.card-ic{width:30px;height:30px;flex:0 0 auto;display:grid;place-items:center;border-radius:9px;font-size:14px;color:#fda4af;background:var(--accent-soft);border:1px solid rgba(229,52,107,.35)}
.badge{margin-left:auto;min-width:24px;text-align:center;font-size:11.5px;font-weight:700;color:#fff;background:linear-gradient(135deg,var(--accent),var(--accent-2));border-radius:999px;padding:2px 9px}
.badge:empty{display:none}
button{background:linear-gradient(135deg,var(--accent),#c2184f);color:#fff;border:0;border-radius:9px;padding:9px 16px;font-size:13.5px;font-weight:600;cursor:pointer;
box-shadow:0 4px 14px rgba(229,52,107,.35),inset 0 1px 0 rgba(255,255,255,.25);transition:transform .15s ease,box-shadow .15s ease,filter .15s ease}
button:hover{transform:translateY(-1px);filter:brightness(1.08);box-shadow:0 8px 20px rgba(229,52,107,.4),inset 0 1px 0 rgba(255,255,255,.25)}
button:active{transform:translateY(0) scale(.98)}
button:focus-visible,a:focus-visible,input:focus-visible,select:focus-visible,textarea:focus-visible{outline:none;box-shadow:var(--focus)}
button.secondary{background:var(--panel-2);border:1px solid var(--border-strong);color:var(--text);box-shadow:none}
button.secondary:hover{background:#221f36;border-color:#4c4570}
button.small{padding:5px 12px;font-size:12px;border-radius:8px}
button.danger{background:rgba(248,113,113,.14);color:#fca5a5;border:1px solid rgba(248,113,113,.45);box-shadow:none}
button.danger:hover{background:rgba(248,113,113,.24)}
label{display:block;font-size:12px;font-weight:600;letter-spacing:.03em;color:var(--muted);margin-top:12px}
label:first-child{margin-top:0}
input,select,textarea{background:var(--inset);color:var(--text);border:1px solid var(--border);border-radius:9px;padding:9px 11px;width:100%;margin:5px 0 4px;font:inherit;font-size:13.5px;transition:border-color .15s ease,box-shadow .15s ease}
input:hover,select:hover,textarea:hover{border-color:var(--border-strong)}
input:focus,select:focus,textarea:focus{border-color:var(--accent);box-shadow:var(--focus);outline:none}
input::placeholder,textarea::placeholder{color:var(--faint)}
pre{white-space:pre-wrap;font-family:Consolas,"Cascadia Mono",ui-monospace,monospace;font-size:12px;line-height:1.55;max-height:340px;overflow:auto;background:var(--inset);border:1px solid var(--border);padding:12px 14px;border-radius:11px;color:#cfc9e3}
pre::-webkit-scrollbar,.card::-webkit-scrollbar{width:8px;height:8px}
pre::-webkit-scrollbar-thumb{background:#332e4d;border-radius:4px}
.pill{display:inline-flex;align-items:center;gap:6px;background:rgba(157,152,179,.13);color:#c9c4dd;border:1px solid var(--border);border-radius:999px;padding:2.5px 11px;font-size:11.5px;font-weight:600;letter-spacing:.02em;white-space:nowrap}
.pill::before{content:"";width:6px;height:6px;border-radius:50%;background:currentColor;opacity:.85}
.pill.ready,.pill.done,.pill.ok{background:var(--good-bg);color:var(--good);border-color:rgba(52,211,153,.4)}
.pill.waiting{background:var(--warn-bg);color:var(--warn);border-color:rgba(251,191,36,.4)}
.pill.failed{background:var(--bad-bg);color:var(--bad);border-color:rgba(248,113,113,.4)}
.row{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:9px 10px;border-bottom:1px solid rgba(39,36,58,.75);border-radius:8px;transition:background .15s ease}
.row:hover{background:rgba(229,52,107,.045)}
.row:last-child{border-bottom:0}
.row b{font-weight:650}
.muted{color:var(--muted);font-size:12px;line-height:1.5}
.task{display:flex;gap:12px;align-items:flex-start;padding:10px;border-bottom:1px solid rgba(39,36,58,.75);border-radius:8px}
.task:last-child{border-bottom:0}
.task:hover{background:rgba(229,52,107,.045)}
.bar{height:7px;background:var(--inset);border:1px solid var(--border);border-radius:99px;overflow:hidden;margin-top:6px}
.bar>div{height:100%;border-radius:99px;background:linear-gradient(90deg,var(--accent),var(--accent-2));transition:width .6s ease}
a{color:#fb8fb4;text-decoration:none;font-weight:600}
a:hover{color:#fbc2d4;text-decoration:underline}
.hidden{display:none!important}
.mt8{margin-top:10px}
.mt10{display:block;margin-top:12px}
.grow{flex:1;min-width:0}
h3.art-head{margin:16px 0 6px;font-size:11px;font-weight:700;letter-spacing:.14em;text-transform:uppercase;color:var(--faint)}
.foot{max-width:1440px;margin:0 auto;padding:14px 28px 30px;text-align:center;color:var(--faint);font-size:12px;letter-spacing:.05em}
@media (max-width:680px){
 header{flex-direction:column;align-items:flex-start;padding:14px 18px}
 h1{font-size:17px;white-space:normal}
 main{padding:16px 12px 4px;grid-template-columns:minmax(0,1fr)}
 .hero{padding:20px}
 .hero .tagline{font-size:16px}}
@media (prefers-reduced-motion:reduce){
 *,*::before,*::after{animation:none!important;transition:none!important;scroll-behavior:auto!important}}"""

DASHBOARD_JS = """let eventSource=null;
const TOKEN=((document.querySelector('meta[name="api-token"]')||{}).content)||'';
async function j(url,opts){opts=opts||{};if(TOKEN){opts.headers=Object.assign({},opts.headers||{},{'X-Zero-Token':TOKEN});}const r=await fetch(url,opts);const t=await r.text();try{return JSON.parse(t);}catch(e){return {error:t};}}
function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
function pill(status){const s=String(status||'');let cls='';if(/waiting/i.test(s))cls='waiting';else if(/fail/i.test(s))cls='failed';else if(/complete|done/i.test(s))cls='done';else if(/ready/i.test(s))cls='ready';return '<span class="pill '+cls+'">'+esc(s)+'</span>';}
function fmtBytes(n){n=+n||0;if(n<1024)return n+' B';const u=['KB','MB','GB','TB'];let i=-1;do{n/=1024;i++;}while(n>=1024&&i<u.length-1);return n.toFixed(1)+' '+u[i];}
function setBadge(id,n){const el=document.getElementById(id);if(el)el.textContent=n?String(n):'';}
function applyTheme(t){document.documentElement.dataset.theme=t;try{localStorage.setItem('zero-theme',t);}catch(e){}const b=document.getElementById('theme-toggle');if(b)b.textContent=(t==='light'?'☾ Dark':'☀ Light');}
function toggleTheme(){applyTheme(document.documentElement.dataset.theme==='light'?'dark':'light');}
function initTheme(){let t='';try{t=localStorage.getItem('zero-theme')||'';}catch(e){}if(!t)t=(window.matchMedia&&window.matchMedia('(prefers-color-scheme: light)').matches)?'light':'dark';applyTheme(t);}
function greet(){const el=document.getElementById('greeting');if(!el)return;const h=new Date().getHours();el.textContent=(h<12?'Good morning':h<18?'Good afternoon':'Good evening')+', Young Master';}
async function loadHealth(){const d=await j('/api/health');document.getElementById('health').innerHTML='<span class="pill">v'+esc(d.version)+'</span>'+pill(d.ready?'ready':'degraded')+' <div class="muted">'+esc(d.credit||'')+'</div>';}
async function loadProjects(){const d=await j('/api/projects');const list=d.projects||d;document.getElementById('projects').innerHTML=list.map(p=>'<div class="row"><div>'+esc(p.name)+' <small class="muted">'+esc(p.id)+'</small></div></div>').join('')||'<div class="empty">🌱 No projects yet — name your first one below and press “Create project”.</div>';document.getElementById('wf-project').innerHTML=list.map(p=>'<option value="'+esc(p.id)+'">'+esc(p.name)+'</option>').join('');document.getElementById('tl-project').innerHTML=list.map(p=>'<option value="'+esc(p.id)+'">'+esc(p.name)+'</option>').join('');document.getElementById('ci-project').innerHTML=list.map(p=>'<option value="'+esc(p.id)+'">'+esc(p.name)+'</option>').join('');setBadge('projects-count',list.length);const tlBox=document.getElementById('timeline');if(tlBox&&tlBox.dataset.loaded!=='1'&&document.getElementById('tl-project').value)loadTimeline();const ciBox=document.getElementById('character-intelligence');if(ciBox&&ciBox.dataset.loaded!=='1'&&document.getElementById('ci-project').value)loadCharacterIntelligence();}
async function createProject(){const name=document.getElementById('pname').value;if(!name)return;await j('/api/projects',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name})});document.getElementById('pname').value='';loadProjects();}
async function submitWorkflow(){const body={project_id:document.getElementById('wf-project').value,kind:document.getElementById('wf-kind').value,request:document.getElementById('wf-request').value};const out=document.getElementById('wf-out');out.classList.remove('hidden');out.textContent='submitting…';const d=await j('/api/workflows',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});out.textContent=JSON.stringify(d,null,2);loadWorkflows();loadApprovals();}
async function loadWorkflows(){const d=await j('/api/workflows');const list=d.workflows||d;setBadge('workflows-count',list.length);document.getElementById('workflows').innerHTML=list.map(w=>'<div class="row"><div><a href="#" data-wf="'+esc(w.id)+'">'+esc(w.name)+'</a> <small class="muted">'+esc(w.id)+'</small><div class="muted">'+esc(w.request||'')+'</div></div>'+pill(w.status)+'</div>').join('')||'<div class="empty">🎬 No workflows yet — describe your first piece in “New workflow” above.</div>';}
async function showWorkflow(id){const card=document.getElementById('wf-detail-card');card.classList.remove('hidden');const box=document.getElementById('wf-detail');box.textContent='loading…';const d=await j('/api/workflows/'+encodeURIComponent(id));const wf=d.workflow||{};const tasks=d.tasks||[];let h='<div class="row"><div><b>'+esc(wf.name||id)+'</b> <small class="muted">'+esc(id)+'</small><div class="muted">'+esc(wf.request||'')+'</div></div>'+pill(wf.status)+'</div>';h+=tasks.map(t=>'<div class="task"><div class="grow"><div>'+esc(t.name)+' <small class="muted">'+esc(t.agent)+' · '+esc(t.key)+'</small></div><div class="bar"><div class="bar-fill" data-progress="'+Math.round((t.progress||0)*100)+'"></div></div><div class="muted">'+esc(t.summary||'')+(t.error?' · '+esc(t.error):'')+'</div></div>'+pill(t.status)+'</div>').join('')||'<div class="muted">no tasks</div>';if(d.artifacts&&d.artifacts.length){h+='<h3 class="art-head">Artifacts</h3>'+d.artifacts.map(a=>'<div class="muted">'+esc(a.kind||'')+' · '+esc(a.label||'')+' · '+esc(a.path||'')+'</div>').join('');}if(d.errors&&d.errors.length){h+='<h3 class="art-head">Errors</h3><pre>'+esc(JSON.stringify(d.errors,null,2))+'</pre>';}box.innerHTML=h;box.querySelectorAll('.bar-fill').forEach(el=>{el.style.width=el.getAttribute('data-progress')+'%';});card.scrollIntoView({behavior:'smooth'});}
async function loadApprovals(){const d=await j('/api/pending-approvals');const list=d.pending||d||[];const box=document.getElementById('approvals');setBadge('approvals-count',0);if(!list.length){box.innerHTML='<div class="empty">🎉 All clear — no tasks waiting for approval.</div>';return;}box.innerHTML=list.map(p=>'<div class="row"><div><b>'+esc(p.task_name||p.name||'Task')+'</b> <small class="muted">'+esc(p.task_id||p.id||'')+'</small><div class="muted">'+esc(p.workflow_name||'')+' · '+esc(p.agent||'')+'</div></div><div><button class="small" data-task="'+esc(p.task_id||p.id)+'" data-act="approve">Approve</button> <button class="small danger" data-task="'+esc(p.task_id||p.id)+'" data-act="reject">Reject</button></div></div>').join('');setBadge('approvals-count',list.length);}
async function decide(taskId,action){const note=prompt((action==='approve'?'Approve':'Reject')+' note (optional):','')||'';await j('/api/tasks/'+encodeURIComponent(taskId)+'/'+action,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({note})});loadApprovals();loadWorkflows();}
async function speakVoice(){const out=document.getElementById('voice-out');out.classList.remove('hidden');out.textContent='speaking…';const d=await j('/api/voice/speak',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({project_id:document.getElementById('wf-project').value,text:document.getElementById('voice-text').value})});out.textContent=JSON.stringify(d,null,2);}\nasync function transcribeVoice(){const out=document.getElementById('voice-out');out.classList.remove('hidden');out.textContent='transcribing locally…';const d=await j('/api/voice/transcribe',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({project_id:document.getElementById('wf-project').value,path:document.getElementById('voice-audio').value})});out.textContent=JSON.stringify(d,null,2);}\nasync function loadStudios(){const d=await j('/api/studios');const list=d.studios||d;document.getElementById('studios').innerHTML=list.map(s=>'<div class="row"><div>'+esc(s.title)+' <small class="muted">'+esc(s.id)+'</small><div class="muted">tools: '+esc((s.tools||[]).join(', '))+'</div></div>'+pill(s.available===false?'unavailable':(s.status||'ready'))+'</div>').join('')||'<div class="empty">No studios reported.</div>';}
async function loadProviders(){const d=await j('/api/providers');const box=document.getElementById('providers');const list=d.providers||[];let h=list.map(p=>'<div class="row"><div class="grow"><b>'+esc(p.label||p.id)+'</b> <small class="muted">'+esc(p.id)+(p.model?' · '+esc(p.model):'')+'</small><div class="muted">'+esc(p.detail||'')+'</div></div>'+pill(p.available?'available':'unavailable')+'</div>').join('')||'<div class="empty">No providers reported.</div>';const defs=Object.entries(d.defaults||{}).filter(x=>x[1]);if(defs.length)h+='<div class="muted mt8">routes: '+defs.map(x=>esc(x[0])+' → '+esc(x[1])).join(' · ')+'</div>';box.innerHTML=h;}
async function loadDoctor(){const d=await j('/api/doctor');const box=document.getElementById('doctor');let h=(d.checks||[]).map(c=>'<div class="row"><div class="grow"><b>'+esc(c.check)+'</b><div class="muted">'+esc(c.detail||'')+'</div></div>'+pill(c.ok?'ok':'failed')+'</div>').join('')||'<div class="empty">No checks reported.</div>';const s=d.storage;if(s){h+='<div class="row"><span>Storage</span><b>'+esc(fmtBytes(s.bytes))+' · '+esc(s.files)+' files</b></div>';const lp=(s.largest_projects||[])[0];if(lp)h+='<div class="row"><span>Largest project</span><b>'+esc(lp.name)+' · '+esc(fmtBytes(lp.bytes))+'</b></div>';}box.innerHTML=h;loadHealth();}
async function loadCommandCenter(){const d=await j('/api/command-center?limit=20');const box=document.getElementById('command-center');if(d.error){box.innerHTML='<span class="muted">'+esc(d.error)+'</span>';return;}const attn=(d.attention||[]).map(a=>'<div class="row"><span>'+esc(a)+'</span></div>').join('');box.innerHTML='<div class="row"><span>Ready</span>'+pill(d.ready?'ready':'degraded')+'</div><div class="row"><span>Projects / workflows</span><b>'+esc((d.projects||{}).total||0)+' / '+esc(Object.keys((d.workflows||{}).status_counts||{}).length)+'</b></div><div class="row"><span>Pending approvals</span><b>'+esc(((d.pending_approvals||[]).length)||0)+'</b></div>'+(attn||'<div class="muted">Nothing needs attention.</div>');}
async function loadReleaseCheck(){const d=await j('/api/release-check');const box=document.getElementById('release-check');if(d.error){box.innerHTML='<span class="muted">'+esc(d.error)+'</span>';return;}let h='<div class="row"><span>Ready to release (v'+esc(d.version||'')+')</span>'+pill(d.ready_to_release?'ready':'blocked')+'</div>';h+=(d.checks||[]).map(c=>'<div class="row"><div><b>'+esc(c.check)+'</b>'+(c.required?'':' <small class="muted">(optional)</small>')+'<div class="muted">'+esc(c.detail||'')+'</div></div>'+pill(c.ok?'ok':'failed')+'</div>').join('')||'<div class="muted">No checks reported.</div>';const req=(d.required_failures||[]);if(req.length)h+='<div class="muted">Required failures: '+esc(req.join(', '))+'</div>';box.innerHTML=h;}
async function loadPerformance(){const d=await j('/api/performance?repeats=1');const box=document.getElementById('performance');if(d.error){box.innerHTML='<span class="muted">'+esc(d.error)+'</span>';return;}let h='<div class="row"><span>Within budgets</span>'+pill(d.within_budgets?'ready':'failed')+'</div><div class="row"><span>Slowest / total median</span><b>'+esc(d.slowest||'none')+' · '+esc(d.total_median_ms||0)+'ms</b></div>';h+=(d.operations||[]).map(o=>'<div class="row"><div>'+esc(o.operation)+' <small class="muted">min '+esc(o.min_ms)+'ms</small></div><div><b>'+esc(o.median_ms)+'ms</b> <small class="muted">/ '+esc(o.budget_ms)+'ms</small> '+pill(o.ok?'ok':'failed')+'</div></div>').join('')||'<div class="muted">No operations measured.</div>';box.innerHTML=h;}
async function loadCharacterIntelligence(){const box=document.getElementById('character-intelligence');const pid=(document.getElementById('ci-project')||{}).value;if(!pid){box.innerHTML='<span class="muted">No project selected.</span>';return;}box.dataset.loaded='1';const roles=((document.getElementById('ci-roles')||{}).value||'').split(',').map(s=>s.trim()).filter(Boolean);const url='/api/projects/'+encodeURIComponent(pid)+'/character-intelligence'+(roles.length?'?roles='+encodeURIComponent(roles.join(',')):'');const d=await j(url);if(d.error){box.innerHTML='<span class="muted">'+esc(d.error)+'</span>';return;}const spec=d.spec||{};const pl=d.placement||{};const rg=pl.region||{};const mo=d.motion||{};let h='<div class="row"><div><b>'+esc(spec.name||'Young Master')+'</b> <small class="muted">'+esc(pid)+' · preset: '+esc((d.quality||{}).preset||'custom')+' · '+esc(d.triangles||0)+' triangles · '+esc((d.sprite||{}).frames||0)+' frames</small></div>'+pill(d.ready?'ready':'problems')+'</div>';h+='<div class="row"><span>Project character defined</span>'+pill(d.defined?'defined':'default')+'</div>';const cols=Object.entries(spec.colors||{});if(cols.length)h+='<div class="row"><div class="grow">'+cols.map(c=>'<span class="pill">'+esc(c[0])+' '+esc(c[1])+'</span>').join('')+'</div></div>';h+='<div class="row"><span>Placement</span><b>'+esc((pl.frame||[]).join('x'))+' · region '+esc(rg.x||0)+','+esc(rg.y||0)+' '+esc(rg.width||0)+'x'+esc(rg.height||0)+'</b></div><div class="row"><span>Fits frame / caption-safe</span><div>'+pill(pl.fits?'fits':'no-fit')+' '+pill(pl.caption_safe?'caption-safe':'caption-risk')+'</div></div>';h+='<div class="row"><span>Motion</span><b>stride '+esc(mo.stride_class||'n/a')+' ('+esc(spec.stride||0)+') · bob '+esc(mo.bob_class||'n/a')+' ('+esc(spec.bob||0)+')</b></div>';const plan=d.pose_plan||[];if(plan.length)h+='<h3 class="art-head">Pose plan</h3>'+plan.map(p=>'<div class="row"><div><b>'+esc(p.role)+'</b> <small class="muted">phase '+esc(p.phase)+'</small><div class="muted">'+esc(p.suggestion||'')+'</div></div></div>').join('');const sugs=d.suggestions||[];if(sugs.length)h+='<h3 class="art-head">Suggestions</h3>'+sugs.map(s=>'<div class="row"><div><b>'+esc(s.area)+'</b> <small class="muted">'+esc(s.level)+'</small><div class="muted">'+esc(s.message)+'</div></div></div>').join('');const probs=d.problems||[];if(probs.length)h+='<h3 class="art-head">Problems</h3>'+probs.map(p=>'<div class="muted">'+esc(p)+'</div>').join('');box.innerHTML=h;}
async function loadTimeline(){const box=document.getElementById('timeline');const pid=(document.getElementById('tl-project')||{}).value;if(!pid){box.innerHTML='<span class="muted">No project selected.</span>';return;}box.dataset.loaded='1';const wf=((document.getElementById('tl-workflow')||{}).value||'').trim();const url='/api/projects/'+encodeURIComponent(pid)+'/shared-timeline'+(wf?'?workflow_id='+encodeURIComponent(wf):'');const d=await j(url);if(d.error){box.innerHTML='<span class="muted">'+esc(d.error)+'</span>';return;}const s=d.summary||{};const ed=d.edit||{};const tracks=ed.tracks||[];const maxd=Math.max(1,...tracks.map(t=>t.duration||0));const valid=!!((d.validation||{}).ok);let h='<div class="row"><div><b>'+esc(d.project_name||pid)+'</b> <small class="muted">'+esc(pid)+' · source: '+esc(d.source||'none')+(d.workflow_id?' · '+esc(d.workflow_id):'')+'</small></div>'+pill(valid?'valid':'problems')+'</div>';h+='<div class="row"><span>Duration / clips / tracks / markers</span><b>'+esc(ed.duration||0)+'s / '+esc(s.clip_count||0)+' / '+esc(s.track_count||0)+' / '+esc(s.marker_count||0)+'</b></div>';h+=tracks.map(t=>'<div class="row"><div class="grow"><div>'+esc(t.kind||'track')+' <small class="muted">'+esc(t.id||'')+' · '+esc(t.clips||0)+' clip(s) · '+esc(t.duration||0)+'s</small></div><div class="bar"><div class="bar-fill" data-progress="'+Math.round(100*((t.duration||0)/maxd))+'"></div></div></div></div>').join('')||'<div class="muted">No edit tracks yet.</div>';const stages=d.stages||[];h+=stages.map(st=>'<div class="row"><div><b>'+esc(st.name||st.key||'stage')+'</b> <small class="muted">'+esc(st.agent||'')+' · '+esc(st.studio||'')+(st.requires_approval?' · approval gate':'')+'</small><div class="muted">depends on: '+esc((st.depends_on||[]).join(', ')||'none')+'</div></div>'+pill(st.status)+'</div>').join('')||'<div class="muted">No production stages yet (save a brief first).</div>';const probs=((d.validation||{}).problems||[]);if(probs.length)h+='<h3 class="art-head">Validation problems</h3>'+probs.map(p=>'<div class="muted">'+esc(p)+'</div>').join('');const blk=((d.brief||{}).blockers||[]);if(blk.length)h+='<h3 class="art-head">Brief blockers</h3>'+blk.map(p=>'<div class="muted">'+esc(p)+'</div>').join('');box.innerHTML=h;box.querySelectorAll('.bar-fill').forEach(el=>{el.style.width=el.getAttribute('data-progress')+'%';});}
async function saveTimeline(){const box=document.getElementById('timeline');const pid=(document.getElementById('tl-project')||{}).value;if(!pid){box.innerHTML='<span class="muted">No project selected.</span>';return;}const wf=((document.getElementById('tl-workflow')||{}).value||'').trim();const d=await j('/api/projects/'+encodeURIComponent(pid)+'/shared-timeline',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(wf?{workflow_id:wf}:{})});if(d.error){box.innerHTML='<span class="muted">'+esc(d.error)+'</span>';return;}loadTimeline();}
function pushEvent(ev){const box=document.getElementById('events');const line='['+ev.ts+'] '+ev.kind+' '+(ev.workflow_id||'')+' '+(ev.task_id||'')+' '+JSON.stringify(ev.payload||{});box.textContent=(line+'\\n'+box.textContent).split('\\n').slice(0,120).join('\\n');}
function connectEvents(){try{if(eventSource)eventSource.close();}catch(e){}eventSource=new EventSource('/api/events/stream'+(TOKEN?'?token='+encodeURIComponent(TOKEN):''));const dot=document.getElementById('live-dot');const txt=document.getElementById('live-text');eventSource.onopen=()=>{dot.classList.remove('off');txt.textContent='live updates connected';};eventSource.onmessage=(m)=>{try{const ev=JSON.parse(m.data);pushEvent(ev);if(['workflow.created','workflow.finished','task.completed','task.failed','task.awaiting_approval','task.approved','task.rejected'].includes(ev.kind)){loadWorkflows();loadApprovals();}}catch(e){}};eventSource.onerror=()=>{dot.classList.add('off');txt.textContent='live updates reconnecting…';setTimeout(connectEvents,3000);};}
document.addEventListener('click',e=>{const t=e.target;if(!t||typeof t.closest!=='function')return;const a=t.closest('[data-wf]');if(a){e.preventDefault();showWorkflow(a.getAttribute('data-wf'));return;}const b=t.closest('[data-task]');if(b){decide(b.getAttribute('data-task'),b.getAttribute('data-act'));return;}const act=t.closest('[data-action]');if(act){const fn=window[act.getAttribute('data-action')];if(typeof fn==='function')fn();}});
initTheme();greet();loadHealth();loadProjects();loadWorkflows();loadApprovals();loadStudios();loadProviders();loadDoctor();loadCommandCenter();loadReleaseCheck();loadPerformance();connectEvents();"""

DASHBOARD_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__PRODUCT__</title>
<meta name="api-token" content="__API_TOKEN_ATTR__">
<link rel="stylesheet" href="/dashboard.css">
</head><body>
<header>
 <div class="brand-wrap"><div class="brand-mark" aria-hidden="true">Z</div><div><h1>__PRODUCT__</h1><div class="brand">__BRAND__</div></div></div>
 <div class="head-actions">
  <button id="theme-toggle" class="secondary small" type="button" data-action="toggleTheme">☀ Light</button>
  <div class="live"><span id="live-dot" class="dot off"></span><span id="live-text">live updates off</span></div>
 </div>
</header>
<main>
 <div class="hero"><div class="eyebrow">Studio Console · Local-First · <span id="greeting">Welcome</span></div>
  <p class="tagline">Plan, render, verify and approve vertical video — every export pixel-checked, <span class="grad">nothing publishes without you</span>.</p>
  <nav class="quick-actions" aria-label="Quick links">
   <a class="qa" href="#projects-card">▦ Projects</a>
   <a class="qa" href="#workflow-card">✎ New workflow</a>
   <a class="qa" href="#approvals-card">✓ Approvals</a>
   <a class="qa" href="#workflows-card">⇄ Workflows</a>
   <a class="qa" href="#voice-card">♪ Voice</a>
   <a class="qa" href="#timeline-card">☰ Timeline</a>
   <a class="qa" href="#character-card">◆ Character</a>
  </nav></div>
 <section class="card"><div class="card-head"><span class="card-ic" aria-hidden="true">◉</span><h2>System</h2></div><div id="health">loading…</div>
  <div class="mt10"><button class="secondary" data-action="loadHealth">Refresh</button></div></section>
 <section class="card" id="projects-card"><div class="card-head"><span class="card-ic" aria-hidden="true">▦</span><h2>Projects</h2><span class="badge" id="projects-count"></span></div><div id="projects">loading…</div>
  <input id="pname" placeholder="New project name">
  <div class="hint">A project keeps its scripts, renders and approvals together in one place.</div>
  <button data-action="createProject">Create project</button></section>
 <section class="card" id="workflow-card"><div class="card-head"><span class="card-ic" aria-hidden="true">✎</span><h2>New workflow</h2></div>
  <label>Project <select id="wf-project"></select></label>
  <label>Kind <select id="wf-kind"><option>short</option><option>education</option><option>music</option><option>architecture</option><option>character</option></select></label>
  <label>Request <textarea id="wf-request" rows="3" placeholder="Describe the piece…"></textarea></label>
  <div class="hint">One or two sentences is plenty. ZERO plans the steps, renders locally, and always asks before publishing.</div>
  <button data-action="submitWorkflow">Plan &amp; run</button>
  <pre id="wf-out" class="hidden"></pre></section>
 <section class="card" id="approvals-card"><div class="card-head"><span class="card-ic" aria-hidden="true">✓</span><h2>Approvals inbox</h2><span class="badge" id="approvals-count"></span></div><div id="approvals">loading…</div>
  <div class="muted mt8">Tasks waiting for your decision appear here. Nothing publishes without approval.</div></section>
 <section class="card" id="workflows-card"><div class="card-head"><span class="card-ic" aria-hidden="true">⇄</span><h2>Workflows</h2><span class="badge" id="workflows-count"></span></div><div id="workflows">loading…</div></section>
 <section class="card full hidden" id="wf-detail-card"><div class="card-head"><span class="card-ic" aria-hidden="true">≡</span><h2>Workflow detail</h2></div>
  <div id="wf-detail">Select a workflow to see its tasks.</div></section>
 <section class="card" id="voice-card"><div class="card-head"><span class="card-ic" aria-hidden="true">♪</span><h2>Voice (offline)</h2></div>
  <label>Text to speak <textarea id="voice-text" rows="2" placeholder="Narration text…"></textarea></label>
  <button data-action="speakVoice">Speak into project</button>
  <label class="mt10">Audio path (inside studio_data) <input id="voice-audio" placeholder="projects/…/narration.wav"></label>
  <button class="secondary" data-action="transcribeVoice">Transcribe to captions</button>
  <pre id="voice-out" class="hidden"></pre>
  <div class="muted mt8">System TTS voices + local faster-whisper. Nothing leaves this machine; pick the project in “New workflow”.</div></section>
 <section class="card"><div class="card-head"><span class="card-ic" aria-hidden="true">▤</span><h2>Studios (13)</h2></div><div id="studios">loading…</div></section>
 <section class="card"><div class="card-head"><span class="card-ic" aria-hidden="true">⇌</span><h2>Providers</h2></div><div id="providers">loading…</div></section>
 <section class="card"><div class="card-head"><span class="card-ic" aria-hidden="true">✚</span><h2>Doctor</h2></div><div id="doctor">loading…</div>
  <div class="mt10"><button class="secondary" data-action="loadDoctor">Re-check</button></div></section>
 <section class="card"><div class="card-head"><span class="card-ic" aria-hidden="true">◎</span><h2>Command Center</h2></div><div id="command-center">loading…</div>
   <div class="mt10"><button class="secondary" data-action="loadCommandCenter">Refresh snapshot</button></div></section>
  <section class="card"><div class="card-head"><span class="card-ic" aria-hidden="true">★</span><h2>Release Check</h2></div><div id="release-check">loading...</div>
   <div class="mt10"><button class="secondary" data-action="loadReleaseCheck">Re-run gate</button></div></section>
 <section class="card"><div class="card-head"><span class="card-ic" aria-hidden="true">⚡</span><h2>Performance</h2></div><div id="performance">loading...</div>
   <div class="mt10"><button class="secondary" data-action="loadPerformance">Measure again</button></div></section>
   <section class="card full" id="timeline-card"><div class="card-head"><span class="card-ic" aria-hidden="true">☰</span><h2>Production Timeline</h2></div>
  <label>Project <select id="tl-project"></select></label>
  <label>Workflow ID (optional; blank uses the saved brief) <input id="tl-workflow" placeholder="wfl_..."></label>
  <button class="secondary" data-action="loadTimeline">Load timeline</button>
  <button class="secondary" data-action="saveTimeline">Save snapshot</button>
  <div id="timeline" class="mt10"><span class="muted">Loading...</span></div>
  <div class="muted mt8">Shared read-only view: edit tracks, validation, and production stages with live states. Save snapshot persists production_timeline.json in the project folder.</div></section>
   <section class="card full" id="character-card"><div class="card-head"><span class="card-ic" aria-hidden="true">◆</span><h2>Character Intelligence</h2></div>
  <label>Project <select id="ci-project"></select></label>
  <label>Pose roles (optional, comma-separated) <input id="ci-roles" placeholder="hook, body, cta"></label>
  <button class="secondary" data-action="loadCharacterIntelligence">Analyse character</button>
  <div id="character-intelligence" class="mt10"><span class="muted">Loading...</span></div>
  <div class="muted mt8">Read-only Young Master analysis for the selected project: palette, placement fit, motion classes and pose suggestions. Nothing is rendered or changed.</div></section>
   <section class="card full"><div class="card-head"><span class="card-ic" aria-hidden="true">≫</span><h2>Event log</h2></div><pre id="events">connecting…</pre></section>
</main>
<footer class="foot">__BRAND__</footer>
<script src="/dashboard.js"></script></body></html>"""


def create_app(
    studio: Any = None,
    *,
    api_token: str | None = None,
    rate_limit_per_minute: int | None = None,
    **_ignored: Any,
) -> Flask:
    """Build the Flask application around a ZeroStudio instance.

    Security (Phase 2.0.1): when ``ZERO_API_TOKEN`` is set (or ``api_token``
    is passed), every ``/api/`` (except health) and ``/artifacts/`` request
    needs the token via ``X-Zero-Token``/``Authorization: Bearer``/``?token=``
    (query form exists for the SSE stream, which cannot send headers).
    Mutating requests carrying a foreign ``Origin`` are rejected, API traffic
    is rate-limited per client IP, and every response gets hardening headers.
    With no token configured the loopback-only local workflow is unchanged.
    """
    if studio is None:
        from ..app import ZeroStudio

        studio = ZeroStudio.open()

    if api_token is None:
        api_token = os.environ.get("ZERO_API_TOKEN", "")
    api_token = (api_token or "").strip()
    if rate_limit_per_minute is None:
        try:
            rate_limit_per_minute = int(os.environ.get("ZERO_RATE_LIMIT_PER_MINUTE", "600"))
        except ValueError:
            rate_limit_per_minute = 600
    rate_limit = max(1, int(rate_limit_per_minute))

    app = Flask(__name__)
    app.config["ZERO_STUDIO"] = studio
    app.config["ZERO_API_TOKEN"] = api_token
    app.config["MAX_CONTENT_LENGTH"] = MAX_BODY_BYTES
    app.json.sort_keys = False

    _hits: dict[str, deque[float]] = {}
    _hits_lock = threading.Lock()

    def _rate_limited(ip: str) -> bool:
        now = time.time()
        with _hits_lock:
            bucket = _hits.setdefault(ip, deque())
            while bucket and bucket[0] <= now - 60:
                bucket.popleft()
            if len(bucket) >= rate_limit:
                return True
            bucket.append(now)
            return False

    @app.before_request
    def _guard() -> Any:
        path = request.path or ""
        if not (path.startswith("/api/") or path.startswith("/artifacts/")):
            return None
        if _rate_limited(request.remote_addr or "unknown"):
            return jsonify({"error": "rate limit exceeded"}), 429
        if api_token and path != "/api/health":
            provided = request.headers.get("X-Zero-Token", "")
            auth = request.headers.get("Authorization", "")
            if auth.lower().startswith("bearer "):
                provided = auth[7:].strip()
            if not provided:
                provided = request.args.get("token", "")
            if not hmac.compare_digest(provided, api_token):
                return jsonify({"error": "unauthorized"}), 401
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("Origin", "")
            if origin:
                netloc = urlparse(origin).netloc
                if netloc and netloc != request.host:
                    return jsonify({"error": "cross-origin request rejected"}), 403
        return None

    @app.after_request
    def _security_headers(resp: Response) -> Response:
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        resp.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; connect-src 'self'; base-uri 'self'; "
            "form-action 'self'; frame-ancestors 'none'",
        )
        if request.path.startswith(("/api/", "/artifacts/")):
            resp.headers.setdefault("Cache-Control", "no-store")
        return resp

    @app.errorhandler(404)
    def _not_found(exc: Any) -> Any:
        if request.path.startswith(("/api/", "/artifacts/")):
            return jsonify({"error": "not found"}), 404
        return exc.get_response()

    @app.errorhandler(405)
    def _method_not_allowed(exc: Any) -> Any:
        return jsonify({"error": "method not allowed"}), 405

    @app.errorhandler(413)
    def _too_large(exc: Any) -> Any:
        return jsonify({"error": "request body too large"}), 413

    def err(exc: Exception) -> tuple[Any, int]:
        if isinstance(exc, NotFound):
            return jsonify({"error": str(exc)}), 404
        if isinstance(exc, ValidationError):
            return jsonify({"error": str(exc)}), 400
        if isinstance(exc, ZeroError):
            return jsonify({"error": str(exc)}), 422
        # Unexpected errors: log server-side, never leak internals to clients.
        app.logger.exception("unhandled error in ZERO web API")
        return jsonify({"error": "internal error"}), 500

    # ------------------------------------------------------------------ pages
    @app.get("/")
    def index() -> str:
        # Brand strings are compile-time constants, escaped anyway (defence in
        # depth). The token travels in a <meta> attribute (html-escaped,
        # quote=True) that the external dashboard script reads — no inline
        # script, so the CSP needs no inline allowances (hardening slice).
        return (
            DASHBOARD_HTML.replace("__PRODUCT__", _html.escape(PRODUCT_NAME))
            .replace("__BRAND__", _html.escape(BRAND_LINE))
            .replace("__API_TOKEN_ATTR__", _html.escape(api_token, quote=True))
        )

    @app.get("/dashboard.css")
    def dashboard_css() -> Response:
        return Response(DASHBOARD_CSS, mimetype="text/css; charset=utf-8")

    @app.get("/dashboard.js")
    def dashboard_js() -> Response:
        return Response(DASHBOARD_JS, mimetype="application/javascript; charset=utf-8")

    # ------------------------------------------------------------------ api
    @app.get("/api/health")
    def health() -> Any:
        doctor = studio.doctor()
        return jsonify(
            {
                "ok": True,
                "product": PRODUCT_NAME,
                "version": VERSION,
                "ready": doctor.get("ready", False),
                "credit": BRAND_LINE,
            }
        )

    @app.get("/api/doctor")
    def doctor() -> Any:
        return jsonify(studio.doctor())

    @app.get("/api/database")
    def database_status() -> Any:
        """Live database health (Phase 3): integrity, FK, schema, table counts."""
        return jsonify(studio.database_status())

    @app.post("/api/database/backup")
    def database_backup() -> Any:
        """Verified database snapshot. Restore stays CLI-only by design."""
        try:
            return jsonify({"backup": studio.backup_database()}), 201
        except ZeroError as exc:
            return err(exc)

    @app.get("/api/projects")
    def list_projects() -> Any:
        return jsonify({"projects": studio.list_projects()})

    @app.post("/api/projects")
    def create_project() -> Any:
        body = request.get_json(silent=True) or {}
        name = str(body.get("name") or "").strip()
        if not name:
            return jsonify({"error": "project name is required"}), 400
        if len(name) > MAX_PROJECT_NAME or any(ord(c) < 32 for c in name):
            return jsonify({"error": f"project name must be 1-{MAX_PROJECT_NAME} characters"}), 400
        kind = str(body.get("kind") or "general")
        if kind not in PROJECT_KINDS:
            return jsonify({"error": f"unknown project kind {kind!r}; choose from {list(PROJECT_KINDS)}"}), 400
        description = str(body.get("description") or "")
        if len(description) > MAX_DESCRIPTION_CHARS:
            return jsonify({"error": f"description must be at most {MAX_DESCRIPTION_CHARS} characters"}), 400
        project = studio.create_project(name, kind=kind, description=description)
        return jsonify(project), 201

    @app.get("/api/projects/<project_id>")
    def project_detail(project_id: str) -> Any:
        try:
            return jsonify(studio.project_detail(project_id))
        except ZeroError as exc:
            return err(exc)

    @app.get("/api/projects/<project_id>/assets")
    def project_assets(project_id: str) -> Any:
        try:
            detail = studio.project_detail(project_id)
            return jsonify({"assets": detail["assets"]})
        except ZeroError as exc:
            return err(exc)

    @app.post("/api/projects/<project_id>/assets/import")
    def import_asset(project_id: str) -> Any:
        body = request.get_json(silent=True) or {}
        path = str(body.get("path") or "")
        if not path:
            return jsonify({"error": "path is required"}), 400
        source = Path(path)
        if not source.is_file():
            return jsonify({"error": "path does not exist or is not a file"}), 400
        if source.suffix.lower() not in MEDIA_EXTENSIONS:
            return jsonify({"error": f"unsupported media type {source.suffix!r}"}), 400
        try:
            record = studio.import_media(
                project_id,
                path,
                license=str(body.get("license") or ""),
                creator=str(body.get("creator") or ""),
                source_url=str(body.get("source_url") or ""),
                kind=body.get("kind"),
            )
            return jsonify(record), 201
        except ZeroError as exc:
            return err(exc)

    @app.get("/api/studios")
    def studios() -> Any:
        return jsonify({"studios": studio.studio_status()})

    @app.get("/api/agents")
    def agents() -> Any:
        return jsonify({"agents": [a.describe() for a in studio.agents.values()]})

    @app.get("/api/providers")
    def providers() -> Any:
        return jsonify(studio.provider_status())

    @app.get("/api/providers/registry")
    def provider_registry() -> Any:
        """Provider catalogue + routing + gaps (Phase 13). Read-only."""
        return jsonify(studio.provider_registry())

    @app.get("/api/providers/registry/<capability>")
    def provider_routing(capability: str) -> Any:
        """Routing view for one capability (Phase 13)."""
        try:
            return jsonify(studio.provider_routing(capability))
        except ZeroError as exc:
            return err(exc)

    @app.get("/api/render-backends")
    def render_backends() -> Any:
        """Native/C++/Vork render-backend readiness + styles. Read-only."""
        return jsonify(studio.render_backends())

    @app.get("/api/video-styles")
    def video_styles() -> Any:
        """cpp-3d-styles techniques ported as ZERO presets. Read-only."""
        return jsonify(studio.video_styles())

    @app.get("/api/command-center")
    def command_center() -> Any:
        """Unified operator snapshot (Phase 14). Read-only."""
        raw_limit = request.args.get("limit") or "20"
        try:
            limit = int(raw_limit)
        except (TypeError, ValueError):
            return err(ValidationError("limit must be an integer"))
        project_id = request.args.get("project_id") or None
        try:
            return jsonify(studio.command_center(limit=limit, project_id=project_id))
        except ZeroError as exc:
            return err(exc)

    @app.get("/api/performance")
    def performance() -> Any:
        """Timed operator surfaces vs budgets (Phase 15). Informational."""
        raw_repeats = request.args.get("repeats") or "3"
        try:
            repeats = int(raw_repeats)
        except (TypeError, ValueError):
            return err(ValidationError("repeats must be an integer"))
        try:
            return jsonify(studio.performance_report(repeats=repeats))
        except ZeroError as exc:
            return err(exc)

    @app.get("/api/release-check")
    def release_check() -> Any:
        """Release readiness gate (Phase 16). Read-only."""
        raw = (request.args.get("performance") or "").strip().lower()
        if raw in ("", "0", "false", "no"):
            include_performance = False
        elif raw in ("1", "true", "yes"):
            include_performance = True
        else:
            return err(ValidationError("performance must be 0/1, true/false or yes/no"))
        try:
            return jsonify(studio.release_check(
                include_performance=include_performance))
        except ZeroError as exc:
            return err(exc)

    @app.get("/api/workflows")
    def workflows() -> Any:
        project_id = request.args.get("project_id") or None
        return jsonify({"workflows": studio.workflows(project_id)})

    @app.post("/api/workflows")
    def submit_workflow() -> Any:
        body = request.get_json(silent=True) or {}
        project_id = str(body.get("project_id") or "")
        req = str(body.get("request") or "")
        kind = str(body.get("kind") or "short")
        options = body.get("options") or {}
        if not project_id:
            return jsonify({"error": "project_id is required"}), 400
        if kind not in PLAN_KINDS:
            return jsonify({"error": f"unknown kind {kind!r}; choose from {list(PLAN_KINDS)}"}), 400
        if not isinstance(options, dict):
            return jsonify({"error": "options must be a JSON object"}), 400
        if len(req) > MAX_REQUEST_CHARS:
            return jsonify({"error": f"request must be at most {MAX_REQUEST_CHARS} characters"}), 400
        use_model = body.get("use_model", False)
        if not isinstance(use_model, bool):
            return jsonify({"error": "use_model must be a boolean"}), 400
        try:
            workflow_id = studio.submit(
                project_id, req, kind=kind, options=options,
                use_model=use_model,
            )
            return jsonify({"workflow_id": workflow_id, "report": studio.workflow(workflow_id)}), 202
        except ZeroError as exc:
            return err(exc)

    @app.get("/api/workflows/<workflow_id>")
    def workflow_report(workflow_id: str) -> Any:
        try:
            return jsonify(studio.workflow(workflow_id))
        except ZeroError as exc:
            return err(exc)

    @app.get("/api/workflows/<workflow_id>/trace")
    def workflow_trace(workflow_id: str) -> Any:
        """Agent orchestration trace: declared vs observed handoff graph."""
        try:
            return jsonify(studio.orchestration_trace(workflow_id))
        except ZeroError as exc:
            return err(exc)

    @app.post("/api/production/brief")
    def production_brief() -> Any:
        """Production Director brief (Phase 6): phases + readiness + verdict.

        Read-only unless ``save`` is true, which also persists the brief as
        the project's ``production.json`` (201 in that case, else 200).
        """
        data = request.get_json(silent=True) or {}
        project_id = data.get("project_id")
        request_text = data.get("request")
        kind = data.get("kind", "short")
        options = data.get("options") or {}
        use_model = data.get("use_model", False)
        if not isinstance(project_id, str) or not project_id:
            return err(ValidationError("project_id is required"))
        if not isinstance(request_text, str) or not request_text.strip():
            return err(ValidationError("request is required"))
        if len(request_text) > 4000:
            return err(ValidationError("request must be at most 4000 characters"))
        if kind not in PLAN_KINDS:
            return err(ValidationError(f"kind must be one of {list(PLAN_KINDS)}"))
        if not isinstance(options, dict):
            return err(ValidationError("options must be an object"))
        if not isinstance(use_model, bool):
            return err(ValidationError("use_model must be a boolean"))
        try:
            if data.get("save"):
                saved = studio.save_production_brief(
                    project_id, request_text, kind=kind,
                    options=options, use_model=use_model)
                return jsonify(saved), 201
            return jsonify(studio.production_brief(
                project_id, request_text, kind=kind,
                options=options, use_model=use_model))
        except ZeroError as exc:
            return err(exc)

    @app.get("/api/projects/<project_id>/shared-timeline")
    def shared_timeline(project_id: str) -> Any:
        """Shared production timeline (Phase 7): edit + stages + live states.

        Query: ``workflow_id``, ``request``, ``kind``. Without a request the
        saved ``production.json`` brief (if any) supplies the stages.
        """
        kind = request.args.get("kind", "short")
        if kind not in PLAN_KINDS:
            return err(ValidationError(f"kind must be one of {list(PLAN_KINDS)}"))
        try:
            return jsonify(studio.shared_timeline(
                project_id,
                workflow_id=request.args.get("workflow_id") or None,
                request=request.args.get("request") or None,
                kind=kind))
        except ZeroError as exc:
            return err(exc)

    @app.post("/api/projects/<project_id>/shared-timeline")
    def save_shared_timeline(project_id: str) -> Any:
        """Build and persist a shared timeline snapshot (201 with path)."""
        data = request.get_json(silent=True) or {}
        kind = data.get("kind", "short")
        if kind not in PLAN_KINDS:
            return err(ValidationError(f"kind must be one of {list(PLAN_KINDS)}"))
        options = data.get("options") or {}
        if not isinstance(options, dict):
            return err(ValidationError("options must be an object"))
        try:
            return jsonify(studio.save_shared_timeline(
                project_id,
                workflow_id=data.get("workflow_id") or None,
                request=data.get("request") or None,
                kind=kind, options=options)), 201
        except ZeroError as exc:
            return err(exc)

    @app.get("/api/projects/<project_id>/character-intelligence")
    def character_intelligence(project_id: str) -> Any:
        """Young Master analysis (Phase 8): palette/motion/placement/poses.

        Query: ``roles`` (comma-separated), ``width``, ``height``.
        """
        def _int_arg(name: str, default: int) -> int | None:
            raw = request.args.get(name)
            if raw is None:
                return default
            try:
                value = int(raw)
            except ValueError:
                return None
            return value if 64 <= value <= 7680 else None

        width = _int_arg("width", 1080)
        height = _int_arg("height", 1920)
        if width is None or height is None:
            return err(ValidationError("width/height must be integers in [64, 7680]"))
        roles = [r.strip() for r in
                 (request.args.get("roles") or "").split(",") if r.strip()]
        try:
            return jsonify(studio.character_intelligence(
                project_id, roles=roles, width=width, height=height))
        except ZeroError as exc:
            return err(exc)

    @app.post("/api/projects/<project_id>/shorts/preflight")
    def shorts_preflight(project_id: str) -> Any:
        """Shorts pipeline preflight (Phase 9): checks + render spec + verdict."""
        data = request.get_json(silent=True) or {}
        request_text = data.get("request")
        options = data.get("options") or {}
        require_character = data.get("require_character", True)
        duration = data.get("duration")
        if not isinstance(request_text, str) or not request_text.strip():
            return err(ValidationError("request is required"))
        if len(request_text) > 4000:
            return err(ValidationError("request must be at most 4000 characters"))
        if not isinstance(options, dict):
            return err(ValidationError("options must be an object"))
        if not isinstance(require_character, bool):
            return err(ValidationError("require_character must be a boolean"))
        if duration is not None and (
                isinstance(duration, bool) or not isinstance(duration, (int, float))):
            return err(ValidationError("duration must be a number of seconds"))
        try:
            return jsonify(studio.shorts_preflight(
                project_id, request_text, options=options,
                require_character=require_character, duration=duration))
        except ZeroError as exc:
            return err(exc)

    @app.post("/api/music/plan")
    def music_plan() -> Any:
        """Music Studio plan (Phase 10): deterministic compose parameters."""
        data = request.get_json(silent=True) or {}
        request_text = data.get("request", "")
        if not isinstance(request_text, str) or len(request_text) > 2000:
            return err(ValidationError("request must be a string up to 2000 characters"))
        style = data.get("style") or None
        if style is not None and style not in ("cinematic", "lofi", "driving"):
            return err(ValidationError("style must be cinematic, lofi or driving"))
        bpm = data.get("bpm")
        bars = data.get("bars")
        target = data.get("target_seconds")
        if bpm is not None and (isinstance(bpm, bool) or not isinstance(bpm, int)):
            return err(ValidationError("bpm must be an integer"))
        if bars is not None and (isinstance(bars, bool) or not isinstance(bars, int)):
            return err(ValidationError("bars must be an integer"))
        if target is not None and (isinstance(target, bool)
                                   or not isinstance(target, (int, float))):
            return err(ValidationError("target_seconds must be a number"))
        key = data.get("key", "A")
        mode = data.get("mode", "minor")
        seed = data.get("seed", 7)
        if not isinstance(key, str) or not isinstance(mode, str) \
                or isinstance(seed, bool) or not isinstance(seed, int):
            return err(ValidationError("key/mode must be strings and seed an integer"))
        try:
            return jsonify(studio.music_plan(
                request_text, target_seconds=target, style=style,
                bpm=bpm, bars=bars, key=key, mode=mode, seed=seed))
        except ZeroError as exc:
            return err(exc)

    @app.get("/api/music/track")
    def music_track() -> Any:
        """Analyse a WAV under the data dir (Phase 10): measurement + provenance."""
        raw = request.args.get("path") or ""
        if not raw:
            return err(ValidationError("path query parameter is required"))
        target = Path(raw)
        try:
            target.resolve().relative_to(Path(studio.config.data_dir).resolve())
        except ValueError:
            return err(ValidationError("path must be inside the studio data directory"))
        try:
            return jsonify(studio.music_track(target))
        except ZeroError as exc:
            return err(exc)

    @app.get("/api/projects/<project_id>/music/report")
    def music_project_report(project_id: str) -> Any:
        """Project audio inventory with verification states (Phase 10)."""
        try:
            return jsonify(studio.music_project_report(project_id))
        except ZeroError as exc:
            return err(exc)

    @app.get("/api/projects/<project_id>/learning")
    def learning_analysis(project_id: str) -> Any:
        """Saved-lesson coverage analysis (Phase 11). Read-only."""
        try:
            return jsonify(studio.learning_analysis(project_id))
        except ZeroError as exc:
            return err(exc)

    @app.post("/api/learning/preview")
    def learning_preview() -> Any:
        """Lesson preview + coverage analysis (Phase 11). Writes nothing."""
        data = request.get_json(silent=True) or {}
        topic = data.get("topic")
        points = data.get("points")
        sources = data.get("sources")
        quiz = data.get("quiz")
        scene_seconds = data.get("scene_seconds", 8.0)
        if not isinstance(topic, str) or not topic.strip():
            return err(ValidationError("topic is required"))
        if len(topic) > 500:
            return err(ValidationError("topic must be at most 500 characters"))
        if points is not None and (
                not isinstance(points, list)
                or any(not isinstance(p, str) for p in points)):
            return err(ValidationError("points must be a list of strings"))
        if sources is not None and (
                not isinstance(sources, list)
                or any(not isinstance(s, str) for s in sources)):
            return err(ValidationError("sources must be a list of strings"))
        if quiz is not None and not isinstance(quiz, list):
            return err(ValidationError("quiz must be a list"))
        if isinstance(scene_seconds, bool) or not isinstance(scene_seconds, (int, float)):
            return err(ValidationError("scene_seconds must be a number"))
        try:
            return jsonify(studio.learning_preview(
                topic, points=points, sources=sources, quiz=quiz,
                scene_seconds=scene_seconds))
        except ZeroError as exc:
            return err(exc)

    @app.post("/api/architecture/plan")
    def architecture_plan() -> Any:
        """3D scene validation + render plan (Phase 12). Renders nothing."""
        data = request.get_json(silent=True) or {}
        spec = data.get("spec")
        if spec is not None and not isinstance(spec, dict):
            return err(ValidationError("spec must be an object"))
        numbers = {}
        for name, default in (("frames", 48), ("width", 640),
                              ("height", 360), ("fps", 24)):
            value = data.get(name, default)
            if isinstance(value, bool) or not isinstance(value, int):
                return err(ValidationError(f"{name} must be an integer"))
            numbers[name] = value
        try:
            return jsonify(studio.architecture_render_plan(spec, **numbers))
        except ZeroError as exc:
            return err(exc)

    @app.get("/api/projects/<project_id>/architecture")
    def architecture_analysis(project_id: str) -> Any:
        """Saved architecture audit (Phase 12)."""
        try:
            return jsonify(studio.architecture_analysis(project_id))
        except ZeroError as exc:
            return err(exc)

    @app.post("/api/workflows/<workflow_id>/<action>")
    def workflow_action(workflow_id: str, action: str) -> Any:
        engine = studio.engine
        try:
            if action == "pause":
                engine.pause(workflow_id)
            elif action == "resume":
                engine.resume(workflow_id)
            elif action == "cancel":
                engine.cancel(workflow_id)
            else:
                abort(404)
            return jsonify(studio.workflow(workflow_id))
        except ZeroError as exc:
            return err(exc)

    @app.post("/api/tasks/<task_id>/<action>")
    def task_action(task_id: str, action: str) -> Any:
        engine = studio.engine
        body = request.get_json(silent=True) or {}
        note = str(body.get("note") or "")
        try:
            if action == "approve":
                record = engine.approve(task_id, note=note)
            elif action == "reject":
                record = engine.reject(task_id, note=note)
            else:
                abort(404)
            return jsonify(record.to_dict())
        except ZeroError as exc:
            return err(exc)

    @app.get("/api/workflows/<workflow_id>/approvals")
    def workflow_approvals(workflow_id: str) -> Any:
        try:
            return jsonify({"approvals": studio.approvals(workflow_id)})
        except ZeroError as exc:
            return err(exc)

    @app.get("/api/tasks/<task_id>")
    def task_detail(task_id: str) -> Any:
        try:
            record = studio.engine.task(task_id)
            return jsonify(record.to_dict())
        except ZeroError as exc:
            return err(exc)

    @app.get("/api/pending-approvals")
    def pending_approvals() -> Any:
        """Global approvals inbox: every task currently waiting for a human decision."""
        try:
            return jsonify({"pending": studio.pending_approvals()})
        except ZeroError as exc:
            return err(exc)

    @app.post("/api/voice/speak")
    def voice_speak() -> Any:
        """Synthesise narration into a project via the selected TTS provider."""
        body = request.get_json(silent=True) or {}
        text = str(body.get("text") or "")
        if not text.strip():
            return jsonify({"error": "text is required"}), 400
        if len(text) > MAX_SPEAK_CHARS:
            return jsonify({"error": f"text must be at most {MAX_SPEAK_CHARS} characters"}), 400
        rate = body.get("rate")
        if rate is not None and (
            isinstance(rate, bool) or not isinstance(rate, int) or not (-10 <= rate <= 10)
        ):
            return jsonify({"error": "rate must be an integer between -10 and 10"}), 400
        try:
            story = studio.studios.get("story")
            result = story.narrate(
                str(body.get("project_id") or ""),
                text,
                name=str(body.get("name") or "narration"),
                voice=str(body.get("voice") or ""),
                rate=rate,
            )
            return jsonify(result)
        except ZeroError as exc:
            return err(exc)

    @app.post("/api/voice/transcribe")
    def voice_transcribe() -> Any:
        """Transcribe a data-dir audio file into project captions (local STT)."""
        body = request.get_json(silent=True) or {}
        try:
            data_dir = Path(studio.config.data_dir).resolve()
            source = Path(str(body.get("path") or "")).resolve()
            # is_relative_to (not str.startswith): sibling dirs sharing the
            # data-dir prefix (e.g. studio_data_evil/) must not pass.
            if not source.is_relative_to(data_dir):
                abort(404)
            if source.suffix.lower() not in AUDIO_EXTENSIONS:
                return jsonify({"error": "path must be an audio/media file inside the studio data directory"}), 400
            subtitles = studio.studios.get("subtitle")
            result = subtitles.transcribe(
                str(body.get("project_id") or ""), source,
                name=str(body.get("name") or "transcript"),
            )
            return jsonify(result)
        except ZeroError as exc:
            return err(exc)

    def _since() -> int | Any:
        """Parse ?since= once for both event routes; 400 (JSON) on garbage."""
        try:
            return int(request.args.get("since") or 0)
        except (TypeError, ValueError):
            return jsonify({"error": "since must be an integer"}), 400

    @app.get("/api/events")
    def events() -> Any:
        since = _since()
        if not isinstance(since, int):
            return since
        return jsonify({"events": studio.db.events_since(since)})

    @app.get("/api/events/stream")
    def events_stream() -> Any:
        since = _since()
        if not isinstance(since, int):
            return since
        cursor_start = since

        def gen():
            cursor = cursor_start
            deadline = time.time() + 25
            while time.time() < deadline:
                batch = studio.db.events_since(cursor, limit=100)
                for event in batch:
                    cursor = int(event["id"])
                    yield f"data: {json.dumps(event, default=str)}\n\n"
                if not batch:
                    yield ": keep-alive\n\n"
                    time.sleep(0.5)

        return Response(gen(), mimetype="text/event-stream")

    # ---------------------------------------------------------------- artifacts
    @app.get("/artifacts/<path:relpath>")
    def artifact(relpath: str) -> Any:
        data_dir = Path(studio.config.data_dir).resolve()
        target = (data_dir / relpath).resolve()
        if not target.is_relative_to(data_dir):
            abort(404)
        if not target.is_file():
            abort(404)
        return send_file(target)

    return app


def main() -> None:
    from ..app import ZeroStudio

    studio = ZeroStudio.open()
    host = str(studio.config.get("host", "127.0.0.1"))
    port = int(studio.config.get("port", 8420))
    # Bind guard: loopback by default. A non-loopback bind requires an
    # explicit opt-in AND an API token — never expose the bridge bare.
    if not _is_loopback(host):
        if not os.environ.get("ZERO_WEB_ALLOW_NONLOCAL"):
            raise SystemExit(
                f"refusing to bind non-loopback host {host!r}; set "
                "ZERO_WEB_ALLOW_NONLOCAL=1 (and ZERO_API_TOKEN) to override")
        if not os.environ.get("ZERO_API_TOKEN"):
            raise SystemExit(
                "non-loopback bind requires ZERO_API_TOKEN to be set")
    app = create_app(studio)
    has_token = bool(app.config.get("ZERO_API_TOKEN"))
    print(f"{PRODUCT_NAME} dashboard on http://{host}:{port}"
          + (" (API token required)" if has_token else ""))
    print(BRAND_LINE)
    app.run(host=host, port=port, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
