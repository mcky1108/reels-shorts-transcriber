"""릴스 전사: 영상을 올리거나 인스타 릴스·유튜브 쇼츠 링크를 붙여넣으면 말을 받아 적는다. 받아쓰기는 이 PC 안에서만 한다.
링크는 yt-dlp로 로그인 없이 받는다(공개 영상만).
소리는 큰 엔진(model_large)으로 받아 적고, 화면에 자막이 있으면 captions.py가 맞춰 보고 고친다.
설치는 install.bat, 실행은 run.bat
--no-browser 를 붙이면 화면을 열지 않는다."""
import os, sys, json, re, time, threading, queue, subprocess, tempfile, traceback, uuid, webbrowser, shutil
import urllib.request
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import parse_qs, unquote, urlsplit
import imageio_ffmpeg
import captions

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = 47831
URL = f'http://127.0.0.1:{PORT}/'
MODEL = os.path.join(HERE, 'model_large')
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
OUT = os.path.join(HERE, '전사결과')
SR = 16000
MAX_BYTES = 4 * 1024 ** 3
TUBE_MAX = 10 * 60
IDLE_EXIT = 15 * 60          # 화면을 닫고 이만큼 지나면 스스로 꺼져 메모리를 비운다
LANGS = {'ko', 'en', 'ja', 'zh', 'es', 'fr', 'de', 'it', 'pt', 'vi', 'ar', 'nl', 'pl', 'el'}

engine = {'ready': False, 'error': None}
jobs, todo = {}, queue.Queue()
last_seen = time.time()


# ---------- 인스타그램·유튜브 링크 ----------
POST = re.compile(r'^/(?:[\w.]+/)?(reels?|p|tv)/([\w-]{5,})/?$')


def youtube(url):
    """유튜브 쇼츠·영상 주소를 깔끔한 주소로 바꾼다. 아니면 None."""
    u = urlsplit(url.strip())
    host = u.netloc.lower()
    if u.scheme not in ('http', 'https'):
        return None
    if host == 'youtu.be':
        m = re.match(r'^/([\w-]{11})/?$', u.path)
        return f'https://www.youtube.com/watch?v={m[1]}' if m else None
    if host not in ('youtube.com', 'www.youtube.com', 'm.youtube.com'):
        return None
    if m := re.match(r'^/shorts/([\w-]{11})/?$', u.path):
        return f'https://www.youtube.com/shorts/{m[1]}'
    v = parse_qs(u.query).get('v', [''])[0]
    return f'https://www.youtube.com/watch?v={v}' if u.path == '/watch' and re.fullmatch(r'[\w-]{11}', v) else None


def insta(url):
    """인스타그램 게시물 주소만 받아 깔끔한 주소로 바꾼다. 공유용 짧은 주소는 그대로 둔다. 아니면 None."""
    u = urlsplit(url.strip())
    if u.scheme not in ('http', 'https') or u.netloc.lower() not in ('instagram.com', 'www.instagram.com', 'm.instagram.com'):
        return None
    if re.match(r'^/share/(?:\w+/)?[\w-]+/?$', u.path):
        return 'https://www.instagram.com' + u.path
    m = POST.match(u.path)
    return f'https://www.instagram.com/{"p" if m[1] == "p" else "reel"}/{m[2]}/' if m else None


def fetch(job):
    """영상을 임시 폴더에 받고 (파일, 이름)을 돌려준다. 화면 자막을 읽어야 해서 그림도 받는다."""
    import yt_dlp
    url = job['url']
    tube = 'youtube.com/' in url
    site = '유튜브' if tube else '인스타그램'
    if '/share/' in url:
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=15) as r:
                url = insta(r.geturl())
        except OSError:
            url = None
        if not url or '/share/' in url:
            raise ValueError('공유용 짧은 링크를 풀지 못했습니다. 브라우저에서 연 뒤 주소창의 주소를 붙여넣어 주세요.')
    wide = 720 if tube else 1080
    opts = {'format': f'bv*[width<={wide}]+ba/b/bv*+ba/ba', 'merge_output_format': 'mp4', 'outtmpl': os.path.join(job['path'], '%(id)s.%(ext)s'), 'playlist_items': '1', 'noplaylist': True,
            'ffmpeg_location': FFMPEG, 'quiet': True, 'no_warnings': True, 'noprogress': True,
            'socket_timeout': 15, 'retries': 2, 'max_filesize': MAX_BYTES}
    try:
        with yt_dlp.YoutubeDL(opts) as y:
            info = y.extract_info(url, download=not tube)
            if tube:                 # 긴 영상은 받기 전에 거른다
                if info.get('is_live') or info.get('live_status') == 'is_upcoming':
                    raise ValueError('실시간 방송은 전사할 수 없습니다. 방송이 끝난 뒤에 해 주세요.')
                if (info.get('duration') or 0) > TUBE_MAX:
                    raise ValueError(f'유튜브 영상은 {TUBE_MAX // 60}분까지만 전사합니다. 긴 영상은 필요한 부분만 파일로 넣어 주세요.')
                info = y.process_ie_result(info, download=True)
    except yt_dlp.utils.DownloadError as e:
        print(e)                 # 자세한 까닭은 기록.log에
        s = str(e).lower()
        if any(k in s for k in ('getaddrinfo', 'timed out', 'connection', 'unable to connect')):
            raise ValueError(f'{site}에 연결하지 못했습니다. 인터넷을 확인하고 다시 해 주세요.')
        if 'no video' in s:
            raise ValueError('이 게시물에는 영상이 없습니다.')
        raise ValueError(f'이 링크의 영상을 받지 못했습니다. 비공개이거나 지워졌거나, {site}에서 잠시 막은 것일 수 있습니다. '
                         '영상을 저장해 파일로 넣으면 됩니다.')
    if info.get('entries') is not None:
        info = next(iter(info['entries']), None) or {}
    files = [os.path.join(job['path'], f) for f in os.listdir(job['path'])]
    if not files:
        raise ValueError('이 게시물에는 영상이 없습니다.')
    who = info.get('channel') or info.get('uploader') or site
    return max(files, key=os.path.getsize), f"{who}_{re.split('[/=]', url.rstrip('/'))[-1]}"


# ---------- 받아쓰기 ----------
def load_engine():
    try:
        os.environ['HF_HUB_OFFLINE'] = '1'
        import torch
        from transformers import AutoProcessor
        import light
        torch.set_num_threads(6)
        engine['proc'] = AutoProcessor.from_pretrained(MODEL)
        engine['model'] = light.load(MODEL)
        engine['ready'] = True
    except Exception as e:
        traceback.print_exc()
        engine['error'] = f'받아쓰기 엔진을 열지 못했습니다: {e}'


def read_audio(path):
    import numpy as np
    r = subprocess.run([FFMPEG, '-v', 'error', '-i', path, '-vn', '-ac', '1', '-ar', str(SR), '-f', 'f32le', '-'],
                       capture_output=True, stdin=subprocess.DEVNULL, creationflags=0x08000000)
    x = np.frombuffer(r.stdout[:len(r.stdout) // 4 * 4], np.float32).copy()
    if len(x) < SR * .2:
        msg = r.stderr.decode('utf-8', 'replace')
        if 'does not contain any stream' in msg or not msg.strip():
            raise ValueError('이 영상에는 소리가 없습니다.')
        raise ValueError('영상을 읽지 못했습니다. 파일이 깨졌거나 영상·음성 파일이 아닙니다.')
    return x


def split_points(x):
    """18~30초 사이에서 가장 조용한 곳마다 자른다. 34초 이하로 남으면 그대로 둔다."""
    import numpy as np
    hop = SR // 50
    n = len(x) // hop
    power = np.convolve((x[:n * hop].reshape(n, hop) ** 2).mean(1), np.ones(15) / 15, 'same')
    cuts, at = [0], 0
    while len(x) - at > 34 * SR:
        a, b = (at + 18 * SR) // hop, (at + 30 * SR) // hop
        at = (a + int(power[a:b].argmin())) * hop
        cuts.append(at)
    return cuts + [len(x)]


def transcribe(x, lang):
    """한 토막 → (글, [(낱말, 시작, 끝)])"""
    import torch
    proc, model = engine['proc'], engine['model']
    inp = proc.apply_transcription_request(x, language=lang).to(model.device, dtype=model.dtype)
    idx = inp.get('audio_chunk_index')
    with torch.inference_mode():
        g = model.generate(**inp, return_alignment_logits=True)
    text = proc.decode(g.sequences, skip_special_tokens=True, audio_chunk_index=idx)
    text = (text if isinstance(text, str) else ' '.join(text)).strip()
    words = []
    if text:
        try:
            al = proc.align_word_timestamps(text, g.alignment_logits, inp['attention_mask'],
                                            language=lang or guess(text), audio_chunk_index=idx)
            al = al[0] if isinstance(al, list) else al
            words = [(c['text'], *c['timestamp']) for c in al['chunks']]
        except Exception:
            traceback.print_exc()   # 시각을 못 맞춰도 글은 살린다
    return text, words


def guess(text):
    for lang, pat in (('ko', '[가-힣]'), ('ja', '[ぁ-ヿ]'), ('zh', '[一-鿿]'), ('ar', '[\u0600-\u06ff]'), ('el', '[α-ω]')):
        if len(re.findall(pat, text)) >= max(2, len(text) * .15):
            return lang
    return 'en'


def to_lines(text, words, offset, total):
    """문장이 끝나거나 0.9초 넘게 쉬면 줄을 바꾼다. 글은 원문에서 그대로 잘라 빠지는 말이 없게 한다."""
    marks, p = [], 0
    for w, s, e in words:
        i = text.find(w, p)
        if i >= 0:
            marks.append((i, i + len(w), s, e))
            p = i + len(w)
    if not marks:
        return [{'s': offset, 'e': offset + total, 't': text}]
    lines, start, t0 = [], 0, marks[0][2]
    for k, (i, j, s, e) in enumerate(marks):
        nxt = marks[k + 1] if k + 1 < len(marks) else None
        end = nxt[0] if nxt else len(text)
        if nxt is None or re.search(r'[.?!。？！…]["\'”’)]*\s*$', text[start:end]) or nxt[2] - e > .9:
            if text[start:end].strip():
                lines.append({'s': round(offset + t0, 2), 'e': round(offset + e, 2), 't': text[start:end].strip()})
            start, t0 = end, nxt[2] if nxt else 0
    return lines


def with_captions(parts, rows):
    """토막들을 이어 화면 자막과 맞춰 본다 → (줄 목록, 쓰인 자막 수)"""
    words = []
    for text, ws, at, long in parts:
        cut, p = [], 0             # 낱말을 원문의 띄어쓰기 단위로 맞춘다(문장 부호 포함)
        for t in text.split():
            i = text.index(t, p)
            cut.append([t, i, i + len(t), None, None])
            p = i + len(t)
        p = 0
        for w, s, e in ws:
            i = text.find(w, p)
            if i < 0:
                continue
            p = i + len(w)
            for c in cut:
                if c[1] < p and i < c[2]:
                    c[3], c[4] = s if c[3] is None else c[3], e
        last = 0
        for t, _, _, s, e in cut:
            s = last if s is None else s
            last = e = s + .1 if e is None else e
            words.append((t, at + s, at + e))
    words, used = captions.fix(words, rows)
    end = parts[-1][2] + parts[-1][3]
    return to_lines(' '.join(w[0] for w in words), words, 0, end) if used else [], used


def srt(lines):
    def f(t):
        ms = int(round(t * 1000))
        return f'{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}'
    return '\n'.join(f"{i}\n{f(l['s'])} --> {f(max(l['e'], l['s'] + .1))}\n{l['t']}\n" for i, l in enumerate(lines, 1))


def save(name, lines):
    base = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).strip(' .')[:100] or '릴스'
    stem, n = base, 2
    while os.path.exists(os.path.join(OUT, stem + '.txt')) or os.path.exists(os.path.join(OUT, stem + '.srt')):
        stem, n = f'{base} ({n})', n + 1
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, stem + '.txt'), 'w', encoding='utf-8-sig') as f:
        f.write('\n'.join(l['t'] for l in lines) + '\n')
    with open(os.path.join(OUT, stem + '.srt'), 'w', encoding='utf-8-sig') as f:
        f.write(srt(lines))
    return stem


# ---------- 지난 전사 ----------
def history():
    """저장 폴더의 전사 목록, 새것부터."""
    items = {}
    for f in os.scandir(OUT) if os.path.isdir(OUT) else ():
        stem, ext = os.path.splitext(f.name)
        if f.is_file() and ext in ('.txt', '.srt'):
            items[stem] = max(items.get(stem, 0), f.stat().st_mtime)
    return [{'name': n, 'time': t, 'lines': read_saved(n)} for n, t in sorted(items.items(), key=lambda x: -x[1])]


def read_saved(name):
    try:
        with open(os.path.join(OUT, name + '.srt'), encoding='utf-8-sig') as f:
            blocks = re.findall(r'(\d+):(\d+):(\d+),(\d+) --> [^\n]*\n(.*?)(?:\n\n|\Z)', f.read(), re.S)
        if blocks:
            return [{'s': int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000, 't': t.strip()} for h, m, s, ms, t in blocks]
    except (OSError, UnicodeError):
        pass
    try:
        with open(os.path.join(OUT, name + '.txt'), encoding='utf-8-sig') as f:
            return [{'s': None, 't': t} for t in f.read().splitlines() if t.strip()]
    except (OSError, UnicodeError):
        return []


def trash(names):
    """고른 전사의 txt·srt를 휴지통으로 보낸다. 저장 폴더 목록에 있는 이름만 받는다."""
    import ctypes
    from ctypes import wintypes as w

    class Op(ctypes.Structure):
        _fields_ = [('hwnd', w.HWND), ('func', w.UINT), ('src', w.LPCWSTR), ('dst', w.LPCWSTR), ('flags', ctypes.c_ushort),
                    ('aborted', w.BOOL), ('map', w.LPVOID), ('title', w.LPCWSTR)]
    known = {os.path.splitext(f)[0] for f in os.listdir(OUT)}
    files = [p for n in dict.fromkeys(names) if n in known for e in ('.txt', '.srt')
             if os.path.isfile(p := os.path.join(OUT, n + e))]
    if files:
        src = ctypes.create_unicode_buffer('\0'.join(files) + '\0')
        # 3=지우기, 0x40 휴지통으로 | 0x10 묻지 않음 | 0x4 창 없음 | 0x400 오류 창 없음
        op = Op(None, 3, ctypes.cast(src, w.LPCWSTR), None, 0x454, False, None, None)
        ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    return [n for n in names if not any(os.path.exists(os.path.join(OUT, n + e)) for e in ('.txt', '.srt')) and n in known]


def worker():
    load_engine()
    while True:
        job = todo.get()
        t0 = time.time()
        try:
            if engine['error']:
                raise ValueError(engine['error'])
            path = job['path']
            if job.get('url'):
                job['state'] = 'fetching'
                path, job['name'] = fetch(job)
            job['state'] = 'working'
            x = read_audio(path)
            job['seconds'] = round(len(x) / SR, 1)
            rows, stop = [], threading.Event()   # 화면 글자는 소리와 함께 읽는다. 한국어일 때만 쓴다
            eyes = threading.Thread(target=lambda: rows.extend(captions.read_screen(path, FFMPEG, stop)), daemon=True)
            eyes.start()
            cuts, parts = split_points(x), []
            for a, b in zip(cuts, cuts[1:]):
                text, words = transcribe(x[a:b], job['lang'])
                if text:
                    parts.append((text, words, a / SR, (b - a) / SR))
                    job['lines'] = job['lines'] + to_lines(*parts[-1])
                    if not captions.korean(' '.join(p[0] for p in parts)):
                        stop.set()
                job['progress'] = b / len(x) * .95
            job['state'] = 'reading'
            eyes.join()
            if parts and rows:
                try:
                    lines, job['captions'] = with_captions(parts, rows)
                    job['lines'] = lines if job['captions'] else job['lines']
                except Exception:
                    traceback.print_exc()     # 자막 대조가 안 돼도 받아쓴 글은 살린다
            if not job['lines']:
                raise ValueError('말소리를 찾지 못했습니다. 음악만 있는 영상일 수 있습니다.')
            job['saved'] = save(job['name'] if job.get('url') else os.path.splitext(job['name'])[0], job['lines'])
            job['took'] = round(time.time() - t0, 1)
            job['state'] = 'done'
        except Exception as e:
            if not isinstance(e, ValueError):
                traceback.print_exc()
            job['error'] = str(e) or type(e).__name__
            job['state'] = 'error'
        finally:
            if os.path.isdir(job['path']):
                shutil.rmtree(job['path'], ignore_errors=True)
            else:
                try:
                    os.remove(job['path'])
                except OSError:
                    pass


# ---------- 화면과 주고받기 ----------
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, kind='application/json; charset=utf-8'):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def mine(self):
        """다른 웹사이트가 이 프로그램을 부르지 못하게 막는다."""
        if self.headers.get('Host') not in (f'127.0.0.1:{PORT}', f'localhost:{PORT}'):
            self.close_connection = True
            self.send(403, {'error': 'forbidden'})
            return False
        return True

    def do_GET(self):
        global last_seen
        if not self.mine():
            return
        last_seen = time.time()
        if self.path == '/':
            with open(os.path.join(HERE, 'index.html'), 'rb') as f:
                return self.send(200, f.read(), 'text/html; charset=utf-8')
        if self.path == '/api/status':
            return self.send(200, {'app': 'reels', 'ready': engine['ready'], 'error': engine['error']})
        if self.path == '/api/history':
            return self.send(200, history())
        if self.path.startswith('/api/job/'):
            job = jobs.get(self.path[9:])
            if job:
                return self.send(200, {k: v for k, v in job.items() if k != 'path'})
        self.send(404, {'error': '없음'})

    def do_POST(self):
        global last_seen
        if not self.mine():
            return
        self.close_connection = True
        if self.headers.get('X-Reels') != '1':
            return self.send(403, {'error': 'forbidden'})
        last_seen = time.time()
        if self.path == '/api/folder':
            os.makedirs(OUT, exist_ok=True)
            os.startfile(OUT)
            return self.send(200, {'ok': True})
        if self.path not in ('/api/upload', '/api/link', '/api/delete'):
            return self.send(404, {'error': '없음'})
        try:
            left = int(self.headers.get('Content-Length', 0))
        except ValueError:
            left = 0
        if not 0 < left <= MAX_BYTES:
            return self.send(400, {'error': '빈 파일이거나 4GB가 넘는 파일입니다.'})
        if self.path == '/api/delete':
            try:
                names = json.loads(self.rfile.read(min(left, 1 << 20)))
                assert isinstance(names, list) and all(isinstance(n, str) for n in names)
            except (ValueError, AssertionError):
                return self.send(400, {'error': '지울 목록을 읽지 못했습니다.'})
            return self.send(200, {'deleted': trash(names)})
        lang = self.headers.get('X-Lang')
        lang = lang if lang in LANGS else None
        if self.path == '/api/link':
            url = self.rfile.read(min(left, 4096)).decode('utf-8', 'replace')
            url = insta(url) or youtube(url)
            if not url:
                return self.send(400, {'error': '인스타 릴스나 유튜브 쇼츠 링크가 아닙니다. instagram.com/reel/… 또는 youtube.com/shorts/… 모양의 주소를 넣어 주세요.'})
            return self.start(url, tempfile.mkdtemp(prefix='reels_'), lang, url=url)
        fd, path = tempfile.mkstemp(prefix='reels_')
        try:
            with os.fdopen(fd, 'wb') as f:
                while left:
                    b = self.rfile.read(min(left, 1 << 20))
                    if not b:
                        raise ConnectionError('업로드가 끊겼습니다.')
                    f.write(b)
                    left -= len(b)
                    last_seen = time.time()
        except Exception:
            os.remove(path)
            raise
        self.start(unquote(self.headers.get('X-Name', '릴스')), path, lang)

    def start(self, name, path, lang, **more):
        jid = uuid.uuid4().hex
        jobs[jid] = job = {'id': jid, 'name': name, 'path': path, 'lang': lang,
                           'state': 'waiting', 'progress': 0, 'lines': [], **more}
        todo.put(job)
        self.send(200, {'id': jid})


class Server(ThreadingHTTPServer):
    allow_reuse_address = False   # 윈도우에서 두 번 켜지는 것을 막는다
    daemon_threads = True


def idle_watch():
    while True:
        time.sleep(30)
        busy = any(j['state'] in ('waiting', 'fetching', 'working', 'reading') for j in list(jobs.values()))
        if not busy and time.time() - last_seen > IDLE_EXIT:
            os._exit(0)


def main():
    show = '--no-browser' not in sys.argv
    try:
        server = Server(('127.0.0.1', PORT), H)
    except OSError:                # 이미 켜져 있으면 화면만 연다
        with urllib.request.urlopen(URL + 'api/status', timeout=5) as r:
            assert json.load(r)['app'] == 'reels'
        if show:
            webbrowser.open(URL)
        return
    log = open(os.path.join(HERE, '기록.log'), 'w', encoding='utf-8', buffering=1)
    sys.stdout = sys.stderr = log  # pythonw에는 출력 창이 없다
    threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=idle_watch, daemon=True).start()
    if show:
        webbrowser.open(URL)
    server.serve_forever()


if __name__ == '__main__':
    main()
