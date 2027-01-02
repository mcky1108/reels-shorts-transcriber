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
EXTS = ('.txt', '.srt')
SR = 16000
MAX_BYTES = 4 * 1024 ** 3
TUBE_MAX = 10 * 60
IDLE_EXIT = 15 * 60          # 화면을 닫고 이만큼 지나면 스스로 꺼져 메모리를 비운다
LANGS = {'ko', 'en', 'ja', 'zh', 'es', 'fr', 'de', 'it', 'pt', 'vi', 'ar', 'nl', 'pl', 'el'}

engine = {'ready': False, 'error': None}
files_lock = threading.Lock()  # 저장·제목 바꾸기·휴지통이 서로 엇갈리지 않게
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


def clean(name):
    """파일 이름으로 쓸 수 있게 다듬는다. 남는 글자가 없으면 빈 글."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).strip(' .')[:100].strip(' .')
    return '_' + name if re.match(r'(?i)(con|prn|aux|nul|com\d|lpt\d)(\.|$)', name) else name


def taken(folder, name):
    return any(os.path.exists(os.path.join(folder, name + e)) for e in EXTS)


def free(folder, base):
    stem, n = base, 2
    while taken(folder, stem):
        stem, n = f'{base} ({n})', n + 1
    return stem


def save(name, lines):
    with files_lock:
        os.makedirs(OUT, exist_ok=True)
        stem = free(OUT, clean(name) or '릴스')
        with open(os.path.join(OUT, stem + '.txt'), 'w', encoding='utf-8-sig') as f:
            f.write('\n'.join(l['t'] for l in lines) + '\n')
        with open(os.path.join(OUT, stem + '.srt'), 'w', encoding='utf-8-sig') as f:
            f.write(srt(lines))
    return stem


# ---------- 지난 전사 ----------
def bin_dir():
    return os.path.join(OUT, '휴지통')


def history(folder):
    """폴더에 있는 전사 목록, 새것부터."""
    items = {}
    for f in os.scandir(folder) if os.path.isdir(folder) else ():
        stem, ext = os.path.splitext(f.name)
        if f.is_file() and ext in EXTS:
            items[stem] = max(items.get(stem, 0), f.stat().st_mtime)
    return [{'name': n, 'time': t, 'lines': read_saved(folder, n)} for n, t in sorted(items.items(), key=lambda x: -x[1])]


def read_saved(folder, name):
    try:
        with open(os.path.join(folder, name + '.srt'), encoding='utf-8-sig') as f:
            blocks = re.findall(r'(\d+):(\d+):(\d+),(\d+) --> [^\n]*\n(.*?)(?:\n\n|\Z)', f.read(), re.S)
        if blocks:
            return [{'s': int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000, 't': t.strip()} for h, m, s, ms, t in blocks]
    except (OSError, UnicodeError):
        pass
    try:
        with open(os.path.join(folder, name + '.txt'), encoding='utf-8-sig') as f:
            return [{'s': None, 't': t} for t in f.read().splitlines() if t.strip()]
    except (OSError, UnicodeError):
        return []


def known(folder, names):
    """폴더에 정말 있는 전사 이름만 남긴다(다른 폴더의 파일은 건드리지 못하게)."""
    have = {os.path.splitext(f)[0] for f in os.listdir(folder) if f.endswith(EXTS)} if os.path.isdir(folder) else set()
    return [n for n in dict.fromkeys(names) if n in have]


def move(src, name, dst, new):
    """txt와 srt를 함께 옮긴다. 하나라도 못 옮기면 모두 제자리로 돌리고 False."""
    done = []
    try:
        for e in EXTS:
            a, b = os.path.join(src, name + e), os.path.join(dst, new + e)
            if os.path.exists(a):
                os.rename(a, b)      # 윈도우에서는 같은 이름이 있으면 덮어쓰지 않고 실패한다
                done.append((a, b))
    except OSError as e:
        print(e)
        for a, b in reversed(done):
            os.rename(b, a)
        return False
    return True


def trash(names):
    """휴지통 폴더로 옮긴다."""
    with files_lock:
        os.makedirs(bin_dir(), exist_ok=True)
        return [n for n in known(OUT, names) if move(OUT, n, bin_dir(), free(bin_dir(), n))]


def restore(names):
    """휴지통에서 되돌린다. 그사이 같은 제목이 생겼으면 뒤에 (2)를 붙인다."""
    with files_lock:
        return [n for n in known(bin_dir(), names) if move(bin_dir(), n, OUT, free(OUT, n))]


def purge(names):
    """휴지통에 있는 것만 아주 지운다."""
    gone = []
    with files_lock:
        for n in known(bin_dir(), names):
            try:
                for e in EXTS:
                    if os.path.exists(p := os.path.join(bin_dir(), n + e)):
                        os.remove(p)
                gone.append(n)
            except OSError as e:
                print(e)
    return gone


def rename(name, to):
    """제목(파일 이름)을 바꾸고 새 제목을 돌려준다."""
    new = clean(to)
    if not new:
        raise ValueError('제목을 적어 주세요.')
    with files_lock:
        if not known(OUT, [name]):
            raise ValueError('이 전사를 찾지 못했습니다. 화면을 새로고침해 주세요.')
        if new != name:
            if new.lower() != name.lower() and taken(OUT, new):
                raise ValueError('같은 제목의 전사가 이미 있습니다. 다른 제목을 적어 주세요.')
            if not move(OUT, name, OUT, new):
                raise ValueError('제목을 바꾸지 못했습니다. 파일이 다른 프로그램에서 열려 있는지 확인해 주세요.')
    return new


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
with open(os.path.join(HERE, 'page.html'), 'rb') as f:
    PAGE = f.read()              # 켤 때 한 번만 읽어 화면과 프로그램의 판이 어긋나지 않게 한다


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
            return self.send(200, PAGE, 'text/html; charset=utf-8')
        if self.path == '/api/status':
            return self.send(200, {'app': 'reels', 'ready': engine['ready'], 'error': engine['error']})
        if self.path == '/api/history':
            return self.send(200, {'saved': history(OUT), 'bin': history(bin_dir())})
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
        if self.path not in ('/api/upload', '/api/link', '/api/delete', '/api/restore', '/api/purge', '/api/rename'):
            return self.send(404, {'error': '없음'})
        try:
            left = int(self.headers.get('Content-Length', 0))
        except ValueError:
            left = 0
        if not 0 < left <= MAX_BYTES:
            return self.send(400, {'error': '빈 파일이거나 4GB가 넘는 파일입니다.'})
        if self.path not in ('/api/upload', '/api/link'):
            try:
                names = json.loads(self.rfile.read(min(left, 1 << 20)))
                assert isinstance(names, list) and all(isinstance(n, str) for n in names)
                assert self.path != '/api/rename' or len(names) == 2
            except (ValueError, AssertionError):
                return self.send(400, {'error': '목록을 읽지 못했습니다.'})
            if self.path == '/api/rename':
                try:
                    return self.send(200, {'name': rename(*names)})
                except ValueError as e:
                    return self.send(400, {'error': str(e)})
            act = {'/api/delete': trash, '/api/restore': restore, '/api/purge': purge}[self.path]
            return self.send(200, {'done': act(names)})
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
