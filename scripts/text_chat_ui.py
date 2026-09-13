from __future__ import annotations

import json
import os
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

UPSTREAM = os.environ["QWENHARNESS_CHAT_UPSTREAM"].rstrip("/")
MODEL = os.environ["QWENHARNESS_CHAT_MODEL"]
PORT = int(os.environ.get("QWENHARNESS_CHAT_PORT", "1918"))

HTML = r"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>QwenHarness Chat</title><style>body{font:16px system-ui;background:#111827;color:#e5e7eb;max-width:900px;margin:auto;padding:20px}#chat{min-height:65vh;white-space:pre-wrap}.m{padding:12px;margin:10px 0;border-radius:10px;background:#1f2937}.u{background:#1e3a5f}textarea{width:100%;box-sizing:border-box;background:#0f172a;color:white;padding:12px;border:1px solid #475569;border-radius:8px}button{margin-top:8px;padding:10px 18px}</style></head><body><h2>QwenHarness · __MODEL__</h2><div id="chat"></div><textarea id="q" rows="4" placeholder="输入消息，Ctrl+Enter 发送"></textarea><button onclick="send()">发送</button><script>const history=[];const c=document.querySelector('#chat'),q=document.querySelector('#q');function add(t,k){const d=document.createElement('div');d.className='m '+k;d.textContent=t;c.appendChild(d);scrollTo(0,document.body.scrollHeight)}async function send(){const t=q.value.trim();if(!t)return;q.value='';add(t,'u');history.push({role:'user',content:t});add('生成中…','a');const box=c.lastChild;try{const r=await fetch('/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({messages:history})});const x=await r.json();if(!r.ok)throw Error(x.error||r.statusText);box.textContent=x.content;history.push({role:'assistant',content:x.content})}catch(e){box.textContent='错误：'+e}}q.addEventListener('keydown',e=>{if(e.key==='Enter'&&e.ctrlKey)send()});</script></body></html>""".replace("__MODEL__", MODEL)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/health":
            self.reply(200, b'{"status":"ok"}', "application/json")
        elif self.path == "/":
            self.reply(200, HTML.encode("utf-8"), "text/html; charset=utf-8")
        else:
            self.reply(404, b"not found", "text/plain")

    def do_POST(self):
        if self.path != "/chat":
            return self.reply(404, b"not found", "text/plain")
        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length))
            body = json.dumps({
                "model": MODEL, "messages": payload["messages"], "stream": False,
                "max_tokens": 4096, "temperature": 0.3,
            }).encode("utf-8")
            request = urllib.request.Request(
                UPSTREAM + "/v1/chat/completions", body,
                {"Content-Type": "application/json"}, method="POST",
            )
            with urllib.request.urlopen(request, timeout=1800) as response:
                result = json.load(response)
            content = result["choices"][0]["message"]["content"]
            self.reply(200, json.dumps({"content": content}, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
        except Exception as error:
            self.reply(500, json.dumps({"error": str(error)}, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def reply(self, status: int, body: bytes, content_type: str):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
