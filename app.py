"""Arcaea b50 分析器 · 本地网页版

  python app.py          # 打开 http://127.0.0.1:8765 ，拖一张 b50 图进去

只在本机跑，不联网、不上传任何东西。OCR 用 vendor 里的 RapidOCR。
"""
import html as htmlmod
import json
import os
import re
import sys
import tempfile
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE = os.path.dirname(os.path.abspath(sys.executable)) if getattr(sys, 'frozen', False) else os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault('ARCAEA_HOME', BASE)   # 冻结后脚本模块靠它找 data/
sys.path.insert(0, os.path.join(BASE, 'vendor'))
sys.path.insert(0, os.path.join(BASE, 'scripts'))
sys.path.insert(0, os.path.join(BASE, 'lib'))

from parse_b50_poster import parse_image  # noqa: E402
import paths  # noqa: E402
import history
import ark  # noqa: E402
import recommend2  # noqa: E402

USER = paths.user_dir()          # 个人数据：历史 / 上传原图 / 上次结果 / 日志
paths.migrate()                  # 老版本放在程序目录 data/ 里的数据搬过来

LOG = os.path.join(USER, 'app.log')
os.makedirs(os.path.join(BASE, 'data'), exist_ok=True)
if getattr(sys, 'frozen', False):
    # 无控制台：所有输出进 data/app.log，出问题看这个文件
    try:
        _lf = open(LOG, 'a', encoding='utf-8', buffering=1)
        sys.stdout = sys.stderr = _lf
        print('\n=== start', time.strftime('%Y-%m-%d %H:%M:%S'), '===')
    except Exception:
        pass

PORT = int(os.environ.get('PORT', 8765))


def _build_id():
    """构建号写在 data/build_id.txt；同号才算「同一个实例」，可以复用端口。"""
    try:
        with open(os.path.join(BASE, 'data', 'build_id.txt'), encoding='utf-8') as fh:
            return fh.read().strip() or 'dev'
    except Exception:
        return 'dev'


BUILD_ID = os.environ.get('ARCAEA_BUILD') or _build_id()
INDEX = '''<!doctype html><html lang="zh"><meta charset="utf-8"><title>Arcaea b50 分析器</title>
<style>
body{margin:0;background:#0e0f14;color:#e6e8f0;font:14px/1.6 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif;
display:flex;min-height:100vh;align-items:center;justify-content:center}
.box{width:620px;background:#171923;border:1px solid #262a38;border-radius:16px;padding:28px}
h1{font-size:20px;margin:0 0 6px}.sub{color:#8b90a3;font-size:13px;margin-bottom:18px}
.drop{border:2px dashed #333a4f;border-radius:12px;padding:34px;text-align:center;color:#8b90a3;transition:.15s}
.drop.hot{border-color:#7c5cff;color:#e6e8f0}
input[type=file]{display:none}
button{margin-top:16px;width:100%;padding:11px;border:0;border-radius:10px;background:#7c5cff;color:#fff;font-size:15px;cursor:pointer}
button:disabled{opacity:.5;cursor:default}
#log{margin-top:12px;color:#8b90a3;font-size:13px;white-space:pre-wrap}
</style>
<div class="box">
  <h1>Arcaea b50 分析器</h1>
  <div class="sub">拖一张 RankHub / 游戏内 b50 截图进来，输出「练什么、推什么」</div>
  <div class="drop" id="drop">点这里选图，或把图片拖进来</div>
  <input type="file" id="f" accept="image/*">
  <input id="packs" placeholder="已购曲包（可选，逗号分隔，如 Luminous Sky, Black Fate）" style="width:100%;margin-top:12px;padding:10px;border-radius:10px;border:1px solid #333a4f;background:#11131b;color:#e6e8f0;font-size:13px;box-sizing:border-box">
  <button id="go" disabled>开始分析</button>
  <div id="log"></div>
</div>
<script>
const drop=document.getElementById('drop'),f=document.getElementById('f'),go=document.getElementById('go'),log=document.getElementById('log');
let file=null;
drop.onclick=()=>f.click();
drop.ondragover=e=>{e.preventDefault();drop.classList.add('hot')};
drop.ondragleave=()=>drop.classList.remove('hot');
drop.ondrop=e=>{e.preventDefault();drop.classList.remove('hot');if(e.dataTransfer.files[0])set(e.dataTransfer.files[0])};
f.onchange=()=>f.files[0]&&set(f.files[0]);
function set(x){file=x;drop.textContent=x.name;go.disabled=false}
go.onclick=async()=>{
  if(!file)return; go.disabled=true; log.textContent='解析中…（OCR 约 30 秒）';
  const fd=new FormData(); fd.append('image',file);
  const pk=document.getElementById('packs').value.trim(); if(pk)fd.append('packs',pk);
  try{const r=await fetch('/analyze',{method:'POST',body:fd});
    if(!r.ok){log.textContent='失败：'+await r.text();go.disabled=false;return}
    document.open();document.write(await r.text());document.close();
  }catch(e){log.textContent='失败：'+e;go.disabled=false}
};
</script></html>'''


def field_value(body, ctype, name):
    m = re.search(r'boundary=([^;]+)', ctype or '')
    if not m:
        return ''
    sep = b'--' + m.group(1).strip('"').encode()
    for part in body.split(sep):
        head, _, val = part.partition(b'\r\n\r\n')
        if b'name="%s"' % name.encode() in head:
            return val.rstrip(b'\r\n-').decode('utf-8', 'ignore').strip()
    return ''


def parse_multipart(body, ctype):
    """极简 multipart/form-data 解析，只取第一个文件。"""
    boundary = ctype.split('boundary=')[-1].strip().strip('"').encode()
    parts = body.split(b'--' + boundary)
    for part in parts:
        if b'filename=' not in part:
            continue
        head, _, data = part.partition(b'\r\n\r\n')
        fname = head.split(b'filename="')[1].split(b'"')[0].decode('utf-8', 'replace')
        return fname, data.rstrip(b'\r\n')
    return None, None


LAST_JSON = os.path.join(USER, 'last.json')
LAST_PAGE = os.path.join(USER, 'last_report.html')
ARK_JSON = os.path.join(USER, 'ark_scores.json')   # 方舟包补录的分数


def read_last():
    try:
        return json.load(open(LAST_JSON, encoding='utf-8'))
    except Exception:
        return None


QUIT_PAGE = """<!doctype html><html lang="zh"><meta charset="utf-8"><title>已退出</title>
<style>body{background:#0e0f14;color:#e6e8f0;font:15px/1.7 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif;
display:flex;align-items:center;justify-content:center;height:100vh;margin:0}.b{text-align:center}p{color:#8b90a3}</style>
<div class="b"><h2 style="margin:0 0 8px">程序已退出</h2><p>这个页面可以关掉了。再双击程序就会重新启动。</p></div></html>"""


def _digits(s):
    return re.sub(r'\D', '', str(s or ''))


def same_person(a, b):
    """海报上的 ID 是打码的（形如 198******80），OCR 常漏位、串位。
    只比"看得见的那几位"：前面 3 位 + 后面 2 位。
    位数对不上也照样比，因为 OCR 丢一个数字很常见。"""
    if not a or not b:
        return False
    if a == b:
        return True
    da, db = _digits(a), _digits(b)
    if not da or not db:
        return False
    if len(da) >= 5 and len(db) >= 5:
        return da[:3] == db[:3] and da[-2:] == db[-2:]
    n = min(len(da), len(db), 3)
    return da[:n] == db[:n]


def ark_extras():
    """方舟包补录的条目（没填就是空）。"""
    try:
        return ark.to_entries(ark.load_scores(ARK_JSON))
    except Exception:
        return []


def apply_ark(b50):
    """把补录条目并进 best，返回 (新 b50, 条目)。"""
    ex = ark_extras()
    if not ex:
        return b50, []
    b = dict(b50)
    b['best'] = list(b50.get('best') or []) + ex
    return b, ex


def ark_rows(rep, ex):
    """从 analyse 结果里挑出补录的那些（按 song_id 认）。"""
    ids = {e.get('song_id') for e in ex}
    return [e for e in (rep.get('entries') or []) if (e.get('p') or {}).get('song_id') in ids]


def topbar(pid, ts, prev, n):
    """顶部条：当前玩家 + 时间 + 上传新图按钮（粘在页面顶上）。"""
    when = str(ts).replace('T', ' ')[:16]
    extra = ''
    if prev and prev != pid:
        extra = (f' <span style="color:#ffb86b">已从 {htmlmod.escape(str(prev))} 切换过来</span>')
    return (
        '<div style="position:sticky;top:0;z-index:99;display:flex;align-items:center;gap:10px;'
        'padding:9px 20px;background:rgba(17,19,27,.92);border-bottom:1px solid #262a38;'
        'font-size:13px;color:#9aa0b5;backdrop-filter:blur(8px)">'
        f'<b style="color:#e6e8f0;font-size:14px">{htmlmod.escape(str(pid))}</b>'
        f'<span>{when} 的分析 · 识别 {n} 张</span>{extra}'
        '<a href="/ark" style="margin-left:auto;background:#2a2f45;color:#cfd4e6;text-decoration:none;'
        'padding:6px 14px;border-radius:8px">方舟补录</a>'
        '<a href="/upload" style="background:#7c5cff;color:#fff;text-decoration:none;'
        'padding:6px 14px;border-radius:8px">上传新图</a>'
        '<a href="/quit" style="color:#8b90a3;text-decoration:none;padding:6px 10px">退出</a></div>')


def inject(page, bar):
    if '<body>' in page:
        return page.replace('<body>', '<body>' + bar, 1)
    marker = '<div class="wrap">'
    if marker in page:
        return page.replace(marker, bar + marker, 1)
    return bar + page


class Server(ThreadingHTTPServer):
    # Windows 上 allow_reuse_address=True 会允许第二个进程抢占同一端口，
    # 导致「双击两次」时悄悄起两个服务。关掉它，端口被占就老老实实报错。
    allow_reuse_address = False
    daemon_threads = True


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, text, ctype='text/html; charset=utf-8'):
        raw = text.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _send_file(self, path_):
        with open(path_, 'rb') as fh:
            raw = fh.read()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path.split('?')[0] == '/__whoami':
            body = json.dumps({'app': 'arcaea-b50', 'build': BUILD_ID, 'pid': os.getpid()}).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path in ('/', '/index.html'):
            # 打开就先显示上一次的结果；没有才给上传页
            st = read_last()
            if st and os.path.exists(LAST_PAGE):
                self._send_file(LAST_PAGE)
            else:
                self._send(200, INDEX)
        elif self.path in ('/upload', '/upload.html'):
            self._send(200, INDEX)
        elif self.path.split('?')[0] == '/ark':
            try:
                songs = ark.load_charts(BASE)
                page = ark.form_page(songs, ark.load_scores(ARK_JSON))
            except Exception:
                page = '<pre>' + htmlmod.escape(traceback.format_exc()) + '</pre>'
            self._send(200, page)
        elif self.path == '/quit':
            self._send(200, QUIT_PAGE)
            threading.Thread(target=self.server.shutdown, daemon=True).start()
        else:
            self._send(404, 'not found')

    def do_POST(self):
        if self.path == '/ark':
            length = int(self.headers.get('Content-Length') or 0)
            body = self.rfile.read(length).decode('utf-8', 'replace')
            q = urllib.parse.parse_qs(body, keep_blank_values=True)
            scores = {}
            for k, vs in q.items():
                if not k.startswith('s__'):
                    continue
                _, sid, diff = k.split('__', 2)
                val = (vs[0] or '').replace(',', '').replace(' ', '').strip()
                if not val:
                    continue
                if not val.isdigit():
                    continue
                n = int(val)
                if not (0 < n <= 10_000_000):
                    continue
                clear = f'c__{sid}__{diff}' in q
                scores.setdefault(sid, {})[diff] = {'score': n, 'clear': clear}
            ark.save_scores(ARK_JSON, scores)
            try:
                rebuild_last()
            except Exception:
                pass
            self.send_response(303)
            self.send_header('Location', '/')
            self.end_headers()
            return
        if self.path != '/analyze':
            self._send(404, 'not found')
            return
        length = int(self.headers.get('Content-Length') or 0)
        body = self.rfile.read(length)
        fname, data = parse_multipart(body, self.headers.get('Content-Type', ''))
        if not data:
            self._send(400, '没有收到图片')
            return
        ext = os.path.splitext(fname or '')[1] or '.png'
        updir = os.path.join(USER, 'uploads')
        os.makedirs(updir, exist_ok=True)
        kept = os.path.join(updir, f'{time.strftime("%Y%m%d-%H%M%S")}{ext}')
        with open(kept, 'wb') as fh:
            fh.write(data)
        t0 = time.time()
        try:
            b50 = parse_image(kept)
            ctype = self.headers.get('Content-Type', '')
            extra = [x.strip() for x in re.split(r'[,，、\n]', field_value(body, ctype, 'packs')) if x.strip()]
            if not extra:
                cfgp = os.path.join(BASE, 'data', 'owned_packs.json')
                if os.path.exists(cfgp):
                    try:
                        extra = json.load(open(cfgp, encoding='utf-8'))
                    except Exception:
                        extra = []
            pv = field_value(body, ctype, 'ptt').strip()
            try:
                ptt_in = float(pv) if pv else None
            except ValueError:
                ptt_in = None
            if ptt_in and not (5.0 <= ptt_in <= 14.0):
                ptt_in = None
            b50, ark_ex = apply_ark(b50)
            rep = recommend2.analyse(b50, owned_extra=extra, ptt_override=ptt_in,
                                     prefer_b50=bool(ark_ex))
            pid = (b50.get('player') or {}).get('id') or 'unknown'
            prev = (read_last() or {}).get('pid')
            if prev and same_person(prev, pid):
                pid = prev           # 同一人：OCR 抖动的写法统一成上次那个，别触发切换
            ts = time.strftime('%Y-%m-%dT%H:%M:%S')
            hist = history.add(pid, history.make(pid, rep, fname))
            page = recommend2.html(rep, b50, fname, history=hist,
                                   extras_html=(ark.section(ark_rows(rep, ark_ex), rep) if ark_ex else ''),
                                   b50_table=(ark.final_table(rep) if ark_ex else ''))
            page = inject(page, topbar(pid, ts, prev, len(b50.get('audit') or [])))
            json.dump(b50, open(os.path.join(USER, 'b50.json'), 'w', encoding='utf-8'),
                      ensure_ascii=False, indent=1)
            open(os.path.join(USER, 'report.html'), 'w', encoding='utf-8').write(page)
            open(LAST_PAGE, 'w', encoding='utf-8').write(page)   # 下次打开直接显示这个
            json.dump({'pid': pid, 'ts': ts, 'src': os.path.basename(kept),
                       'n': len(b50.get('audit') or []), 'sec': round(time.time() - t0, 1)},
                      open(LAST_JSON, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
            self._send(200, page)
        except Exception:
            self._send(500, '<pre>' + htmlmod.escape(traceback.format_exc()) + '</pre>')


def _elevated():
    """当前进程是否提权运行。提权状态下拉起 Edge 会弹‘现有实例以提升的权限运行’。"""
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _can_open_browser():
    if os.environ.get('ARCAEA_NO_BROWSER', '') not in ('', '0'):
        return False
    return not _elevated()


EDGE_PATHS = [
    os.path.expandvars(r'%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe'),
    os.path.expandvars(r'%ProgramFiles%\Microsoft\Edge\Application\msedge.exe'),
    os.path.expandvars(r'%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe'),
]


def _open_app_window(url):
    """用 Edge 的 --app 模式开一个无地址栏的独立窗口（看起来就是个应用）；失败返回 False。"""
    import subprocess
    for exe in EDGE_PATHS:
        if not os.path.exists(exe):
            continue
        try:
            subprocess.Popen([exe, '--app=' + url, '--window-size=1280,900',
                              '--user-data-dir=' + os.path.join(USER, 'edge-profile')],
                             creationflags=0x00000008)   # DETACHED_PROCESS
            return True
        except Exception:
            continue
    return False


def _open_browser(url):
    """打开浏览器。提权也照开，不弹任何提示框。"""
    if os.environ.get('ARCAEA_NO_BROWSER', '') not in ('', '0'):
        print('请在浏览器打开：' + url, flush=True)
        return
    try:
        if os.environ.get('ARCAEA_WINDOW', '1') not in ('', '0') and _open_app_window(url):
            return
        import webbrowser
        webbrowser.open(url)
        return
    except Exception:
        pass
    try:
        import os as _os
        _os.startfile(url)       # 最后兜底：交给系统默认程序
    except Exception:
        print('请在浏览器打开：' + url, flush=True)


def rebuild_last():
    """用最新的历史记录把「上次结果」重画一遍，保证打开时曲线包含全部历史。"""
    try:
        lj = json.load(open(LAST_JSON, encoding='utf-8'))
    except Exception:
        return
    pid = lj.get('pid') or 'unknown'
    rows = history.load(pid)
    if not rows:
        return
    rec = max(rows, key=lambda r: str(r.get('ts') or ''))
    raw = rec.get('raw') or []
    if not raw:
        return
    b50 = {'player': {'name': pid, 'id': pid, 'ptt': rec.get('ptt')},
           'best': raw, 'recent': [], 'audit': [], 'unresolved': []}
    try:
        b50, ark_ex = apply_ark(b50)
        # 历史里的 ptt 不含方舟包；有补录时必须重算，不能拿旧 ptt 覆盖
        rep = recommend2.analyse(b50, ptt_override=(None if ark_ex else rec.get('ptt')),
                                 prefer_b50=bool(ark_ex))
        page = recommend2.html(rep, b50, None, history=rows,
                               extras_html=(ark.section(ark_rows(rep, ark_ex), rep) if ark_ex else ''),
                                   b50_table=(ark.final_table(rep) if ark_ex else ''))
        page = inject(page, topbar(pid, lj.get('ts') or '', None, len(raw)))
        open(LAST_PAGE, 'w', encoding='utf-8').write(page)
        print('已用最新历史重画上次结果，共 %d 次记录' % len(rows))
    except Exception:
        print('重画上次结果失败：' + traceback.format_exc())


def _kill_others():
    """结束其它 ArcaeaB50 进程（老版本占着端口时用）。只按镜像名杀，不动自己。"""
    try:
        import subprocess
        subprocess.run(['taskkill', '/F', '/FI', 'IMAGENAME eq ArcaeaB50.exe',
                        '/FI', 'PID ne %d' % os.getpid()],
                       capture_output=True, timeout=8)
        time.sleep(0.8)
        return True
    except Exception:
        return False


def _start_server():
    import urllib.request
    srv, port = None, None
    # 8765 起的一段端口常被 Windows 的 Hyper-V 动态端口保留（WinError 10013），
    # 所以失败时依次换 18080 段和 9001 段，不能只看「是不是已经开着一个」。
    cands = [PORT] + [PORT + i for i in range(1, 6)] + \
            [18080 + i for i in range(6)] + [9001 + i for i in range(6)]
    for cand in cands:
        try:
            srv = Server(('127.0.0.1', cand), Handler)
            port = cand
            break
        except (PermissionError, OSError) as e:
            if isinstance(e, PermissionError):
                continue        # 被系统保留的端口，直接换下一个
            # 端口被占：多半是已经开着一个，直接把它打开，不重复起服务
            try:
                raw = urllib.request.urlopen(f'http://127.0.0.1:{cand}/__whoami', timeout=1.5).read(200)
                info = json.loads(raw.decode('utf-8'))
            except Exception:
                continue
            if info.get('app') != 'arcaea-b50':
                continue                      # 端口上跑的是别的东西，换下一个
            if info.get('build') == BUILD_ID:
                print('已有实例在运行，直接打开浏览器', flush=True)
                _open_browser(f'http://127.0.0.1:{cand}')
                sys.exit(0)
            # 老版本实例占着端口：不要替它开浏览器，换端口起自己的
            print(f'端口 {cand} 上是老版本实例（{info.get("build")}），先结束它', flush=True)
            _kill_others()
            try:
                srv = Server(('127.0.0.1', cand), Handler)
                port = cand
                break
            except OSError:
                continue
    if not srv:
        print('端口 8765~8775 都被占用，起不来')
        sys.exit(1)

    rebuild_last()

    url = f'http://127.0.0.1:{port}'
    print(f'Arcaea b50 分析器已启动： {url}')
    threading.Timer(1.0, lambda: _open_browser(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    _start_server()
