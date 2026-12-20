"""Tiny web UI (stdlib only): ask "why?", browse decisions, resolve flags."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import qa

PAGE = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Decision Memory</title>
<style>
:root{--bg:#fafaf9;--fg:#1c1917;--mut:#78716c;--card:#fff;--bd:#e7e5e4;--acc:#4f46e5;--warn:#b45309;--ok:#047857}
@media(prefers-color-scheme:dark){:root{--bg:#1c1917;--fg:#fafaf9;--mut:#a8a29e;--card:#292524;--bd:#44403c;--acc:#818cf8;--warn:#fbbf24;--ok:#34d399}}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif}
main{max-width:820px;margin:0 auto;padding:24px 16px}
h1{font-size:22px;margin:0 0 4px}p.sub{color:var(--mut);margin:0 0 20px}
nav{display:flex;gap:8px;margin-bottom:16px}
nav button,form button,.act button{border:1px solid var(--bd);background:var(--card);color:var(--fg);padding:7px 14px;border-radius:8px;cursor:pointer;font:inherit}
nav button.on,form button{background:var(--acc);color:#fff;border-color:var(--acc)}
form{display:flex;gap:8px;margin-bottom:16px}input[type=text]{flex:1;padding:9px 12px;border:1px solid var(--bd);border-radius:8px;background:var(--card);color:var(--fg);font:inherit}
.card{background:var(--card);border:1px solid var(--bd);border-radius:10px;padding:14px 16px;margin-bottom:12px}
.mut{color:var(--mut);font-size:13px}.tag{font-size:12px;padding:1px 8px;border-radius:99px;border:1px solid var(--bd)}
.flagged,.open{color:var(--warn)}.active{color:var(--ok)}.retired{color:var(--mut)}
dl{display:grid;grid-template-columns:70px 1fr;gap:2px 10px;margin:8px 0 0}dt{color:var(--mut)}dd{margin:0}
blockquote{margin:6px 0 0;padding-left:10px;border-left:3px solid var(--bd);color:var(--mut);font-size:13px}
.act{margin-top:8px;display:flex;gap:6px;flex-wrap:wrap}
</style>
<main><h1>Decision Memory</h1><p class=sub>The AI that remembers why we decided what we decided.</p>
<nav><button id=t-ask class=on>Ask why</button><button id=t-dec>Decisions</button><button id=t-flag>Flags</button></nav>
<section id=ask><form id=f><input type=text id=q placeholder="Why do we deploy only on Tuesdays and Thursdays?" autofocus><button>Ask</button></form><div id=ans></div></section>
<section id=dec hidden></section><section id=flag hidden></section></main>
<script>
const $=s=>document.querySelector(s),esc=s=>String(s??'').replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
const api=(p,o)=>fetch(p,o).then(r=>r.json());
function tab(n){for(const k of['ask','dec','flag']){$('#'+k).hidden=k!=n;$('#t-'+k).classList.toggle('on',k==n)}
 if(n=='dec')loadDec();if(n=='flag')loadFlags()}
$('#t-ask').onclick=()=>tab('ask');$('#t-dec').onclick=()=>tab('dec');$('#t-flag').onclick=()=>tab('flag');
const dcard=d=>`<div class=card><b>D${d.id} · ${esc(d.title)}</b> <span class="tag ${d.status}">${d.status}</span>
<dl><dt>who</dt><dd>${d.people.map(p=>esc(p.name)+' <span class=mut>('+p.role+')</span>').join(', ')||esc(d.owner)}</dd>
<dt>when</dt><dd>${esc(d.decided_at)}</dd><dt>why</dt><dd>${esc(d.reasoning)||'<span class=mut>not recorded</span>'}</dd>
<dt>outcome</dt><dd>${d.outcomes.map(o=>esc(o.description)).join('; ')||'<span class=mut>none recorded</span>'}</dd></dl></div>`;
$('#f').onsubmit=async e=>{e.preventDefault();$('#ans').innerHTML='<p class=mut>Thinking…</p>';
 const a=await api('/api/ask?q='+encodeURIComponent($('#q').value));
 $('#ans').innerHTML=`<div class=card>${esc(a.answer)}<div class=mut style="margin-top:6px">confidence: ${a.confidence}</div></div>`+a.decisions.map(dcard).join('')+
 (a.sources.length?'<h3>Sources</h3>'+a.sources.map(s=>`<div class=card><span class=mut>D${s.decision_id} · ${esc(s.kind)} · ${esc(s.ref)} · ${esc(s.author)} · ${esc(s.date)}</span>${s.quote?'<blockquote>'+esc(s.quote)+'</blockquote>':''}</div>`).join(''):'')};
async function loadDec(){$('#dec').innerHTML=(await api('/api/decisions')).map(dcard).join('')||'<p class=mut>No decisions yet.</p>'}
async function loadFlags(){const fl=await api('/api/flags');$('#flag').innerHTML=fl.map(f=>`<div class=card><b class=open>#${f.id} ${esc(f.kind)}</b> → ${esc(f.owner)}
 <div>${esc(f.explanation)}</div><div class=mut>D${f.decision_id}${f.new_decision_id?' vs D'+f.new_decision_id:''}</div>
 <div class=act><button onclick="res(${f.id},'retire')">Retire decision</button><button onclick="res(${f.id},'keep')">Keep as is</button><button onclick="upd(${f.id})">Update…</button></div></div>`).join('')||'<p class=mut>No open flags 🎉</p>'}
async function res(id,action,text){const r=await api('/api/flags/'+id+'/resolve',{method:'POST',body:JSON.stringify({action,text})});if(r.error)alert(r.error);loadFlags()}
function upd(id){const t=prompt('New text for the decision:');if(t)res(id,'update',t)}
</script>"""


def serve(mem, llm, port=8000):
    class H(BaseHTTPRequestHandler):
        def _send(self, obj, code=200, ctype="application/json"):
            body = obj.encode() if isinstance(obj, str) else json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("content-type", ctype + "; charset=utf-8")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            u = urlparse(self.path)
            with mem.lock:
                if u.path == "/":
                    return self._send(PAGE, ctype="text/html")
                if u.path == "/api/ask":
                    q = parse_qs(u.query).get("q", [""])[0].strip()
                    if not q:
                        return self._send({"error": "missing q"}, 400)
                    try:
                        return self._send(qa.ask(mem, llm, q))
                    except Exception as e:
                        return self._send({"error": str(e)}, 500)
                if u.path == "/api/decisions":
                    return self._send(mem.list_decisions())
                if u.path == "/api/flags":
                    return self._send(mem.list_flags("open"))
            self._send({"error": "not found"}, 404)

        def do_POST(self):
            parts = urlparse(self.path).path.strip("/").split("/")
            if len(parts) == 4 and parts[:2] == ["api", "flags"] and parts[3] == "resolve":
                try:
                    body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
                    with mem.lock:
                        return self._send(mem.resolve_flag(int(parts[2]), body.get("action"), body.get("text")))
                except (KeyError, ValueError) as e:
                    return self._send({"error": str(e)}, 400)
            self._send({"error": "not found"}, 404)

        def log_message(self, *a):
            pass

    print(f"Decision Memory UI → http://localhost:{port}   (llm: {llm.name})")
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()