# -*- coding: utf-8 -*-
"""
assistant.py — Оптимизированный терминальный ИИ на GGUF.
Функции: память сессии, скиллы, проекты, поиск в интернете, split-модели.
"""

import os
import sys
import json
import re
import html
import shutil
import threading
import time
import subprocess
import urllib.parse
import urllib.request
from html.parser import HTMLParser

# --- Пути ---
CACHE_DIR = r"D:\hf"
HUB_CACHE = os.path.join(CACHE_DIR, "hub")
GGUF_DIR = os.path.join(CACHE_DIR, "gguf")
PROJECTS_DIR = r"D:\ai_projects"
SKILLS_DIR = r"D:\ai_skills"
TOKEN_FILE = os.path.join(CACHE_DIR, "hf_token.txt")

os.environ.setdefault("HF_HOME", CACHE_DIR)
os.environ.setdefault("HF_HUB_CACHE", HUB_CACHE)
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("OMP_NUM_THREADS", str(max(1, (os.cpu_count() or 4) // 2)))

for d in [HUB_CACHE, GGUF_DIR, PROJECTS_DIR, SKILLS_DIR]:
    os.makedirs(d, exist_ok=True)

if os.path.exists(TOKEN_FILE):
    try:
        with open(TOKEN_FILE, "r", encoding="utf-8") as f:
            t = f.read().strip()
        if t: os.environ.setdefault("HF_TOKEN", t)
    except: pass

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept-Language": "ru,en;q=0.8",
}
REQUEST_TIMEOUT = 30

# --- Автоустановка ---
def run_pip(args):
    cmd = [sys.executable, "-m", "pip"] + args + ["--disable-pip-version-check"]
    return subprocess.call(cmd) == 0

def ensure_deps():
    missing = []
    for name in ("llama_cpp", "huggingface_hub"):
        try: __import__(name)
        except: missing.append(name)
    
    if not missing: return
    
    print("Устанавливаю:", ", ".join(missing))
    run_pip(["install", "--upgrade", "pip"])
    
    if "huggingface_hub" in missing:
        run_pip(["install", "huggingface_hub"])
    
    if "llama_cpp" in missing:
        if shutil.which("nvidia-smi"):
            for idx in ["cu126", "cu124", "cu123"]:
                if run_pip(["install", "llama-cpp-python", "--extra-index-url", f"https://abetlen.github.io/llama-cpp-python/whl/{idx}"]):
                    break
            else:
                run_pip(["install", "llama-cpp-python"])
        else:
            run_pip(["install", "llama-cpp-python"])

ensure_deps()

from llama_cpp import Llama
from huggingface_hub import hf_hub_download, list_repo_files

# --- GPU ---
def gpu_info():
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5)
        if r.returncode == 0 and r.stdout.strip():
            p = [x.strip() for x in r.stdout.splitlines()[0].split(",")]
            if len(p) >= 2: return True, p[0], float(p[1]) / 1024.0
    except: pass
    return False, "", 0.0

HAS_GPU, GPU_NAME, GPU_MEM_GB = gpu_info()
print(f"GPU: {GPU_NAME if HAS_GPU else 'Нет'} | VRAM: {GPU_MEM_GB:.1f} ГБ")

# --- Модели ---
MODELS = {
    "coder7": "Qwen/Qwen2.5-Coder-7B-Instruct-GGUF",
    "qwen7": "Qwen/Qwen2.5-7B-Instruct-GGUF",
    "coder3": "Qwen/Qwen2.5-Coder-3B-Instruct-GGUF",
    "qwen3": "Qwen/Qwen2.5-3B-Instruct-GGUF",
    "phi3": "microsoft/Phi-3-mini-4k-instruct-gguf",
}
DEFAULT_QUANT = "Q4_K_M"
SYSTEM = "Ты дружелюбный ИИ-ассистент. Отвечай по-русски, кратко. Если просят код — давай полный рабочий код в блоке ```python```."

SEARCH_TRIGGERS = re.compile(r"(новост|цена|курс|погод|верси|актуальн|сейчас|сегодня|вчера|последн|google|яндекс|duckduckgo|вики|wikipedia)", re.I)

HELP = """
Команды:
  /help              — помощь
  /exit              — выход
  /clear             — очистить диалог
  /models            — список встроенных моделей
  /model имя/номер   — выбрать модель
  /hf запрос         — найти GGUF модель на Hugging Face
  /files             — показать GGUF файлы текущей модели
  /quant Q4_K_M      — выбрать квант
  /tokens 400        — длина ответа
  /temp 0.7          — температура
  /ctx 4096          — размер контекста
  /layers -1         — слоёв на GPU (-1 = все, 0 = CPU)
  /memory on/off     — память сессии
  /memory show       — показать резюме
  /memory clear      — очистить память
  /create задача     — создать проект в D:\\ai_projects
  /projects          — список проектов
  /run номер         — запустить проект
  /skill add ссылка  — добавить скилл .md/.txt
  /skill use имя     — активировать скилл
  /skill list        — список скиллов
  /skill off         — выключить скилл
  /search запрос     — поиск в интернете
  /auto on/off       — автопоиск
  /save              — сохранить диалог
  /info              — настройки
  /cache             — скачанные модели
  /nuke              — удалить кэш GGUF
"""

# --- HF API ---
def hf_get(endpoint, params=None):
    url = "https://huggingface.co/api" + endpoint
    if params: url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:
        print("Ошибка HF:", e)
        return None

def search_hf(query, limit=10):
    data = hf_get("/models", {"filter": "gguf", "sort": "downloads", "direction": -1, "limit": limit * 2, "search": query})
    if not data: return []
    return [{"id": m["id"], "downloads": m.get("downloads", 0), "likes": m.get("likes", 0)} for m in data if m.get("id")][:limit]

def list_gguf_files(repo_id):
    try:
        return [f for f in list_repo_files(repo_id, repo_type="model") if f.lower().endswith(".gguf")]
    except Exception as e:
        print("Ошибка:", e)
        return []

# --- Split-модели ---
SPLIT_RE = re.compile(r"^(.*)-(\d{5})-of-(\d{5})\.gguf$", re.I)

def is_split(f): return bool(SPLIT_RE.match(f))
def split_prefix(f):
    m = SPLIT_RE.match(f)
    return m.group(1) if m else None

def get_split_group(files, filename):
    if not is_split(filename): return [filename]
    prefix = split_prefix(filename)
    if not prefix: return [filename]
    return sorted([f for f in files if f.lower().startswith(prefix.lower() + "-") and is_split(f)])

def quant_from_filename(f):
    m = re.search(r"-(i?q\d+[_a-z0-9]*)(?:-\d{5}-of-\d{5})?\.gguf$", f, re.I)
    return m.group(1).upper() if m else DEFAULT_QUANT

def pick_gguf(files, quant=DEFAULT_QUANT):
    if not files: return None
    q = quant.lower()
    
    # Однофайловые
    for f in files:
        if q in f.lower() and not is_split(f): return f
    for q2 in ("q4_k_m", "q5_k_m", "q6_k", "q8_0"):
        for f in files:
            if q2 in f.lower() and not is_split(f): return f
    
    # Split
    for f in sorted(files):
        if q in f.lower() and is_split(f) and "-00001-of-" in f.lower(): return f
    for q2 in ("q4_k_m", "q5_k_m", "q6_k"):
        for f in sorted(files):
            if q2 in f.lower() and is_split(f) and "-00001-of-" in f.lower(): return f
    
    return files[0]

# --- Скачивание ---
def download_gguf(repo_id, filename):
    target = os.path.join(GGUF_DIR, filename.replace("/", "_"))
    if os.path.exists(target) and os.path.getsize(target) > 0:
        print("Уже скачан:", target)
        return target
    
    print(f"Скачиваю {filename}...")
    try:
        path = hf_hub_download(repo_id=repo_id, filename=filename, repo_type="model", cache_dir=HUB_CACHE, local_dir=GGUF_DIR, local_dir_use_symlinks=False)
        if not os.path.exists(target) and path and os.path.exists(path):
            shutil.copy2(path, target)
        print("Скачано:", target)
        return target
    except Exception as e:
        print("Ошибка скачивания:", e)
        return None

# --- Кэш ---
def list_cached():
    raw = []
    try:
        for name in os.listdir(GGUF_DIR):
            if not name.lower().endswith(".gguf"): continue
            path = os.path.join(GGUF_DIR, name)
            if not os.path.isfile(path): continue
            size = os.path.getsize(path)
            if size < 1024 * 1024: continue
            raw.append({"filename": name, "path": path, "size": size, "split": is_split(name)})
    except: return []
    
    groups = {}
    for m in raw:
        key = split_prefix(m["filename"]) if m["split"] else m["filename"]
        groups.setdefault(key or m["filename"], []).append(m)
    
    result = []
    for key, files in groups.items():
        files.sort(key=lambda x: x["filename"].lower())
        first = files[0]
        result.append({
            "filename": first["filename"],
            "path": first["path"],
            "size": sum(f["size"] for f in files),
            "quant": quant_from_filename(first["filename"]),
            "split": len(files) > 1,
            "parts": len(files),
        })
    return sorted(result, key=lambda x: x["filename"].lower())

def human_size(num):
    if not num or num <= 0: return "неизвестно"
    size = float(num)
    for unit in ["Б", "КБ", "МБ", "ГБ", "ТБ"]:
        if size < 1024: return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} ПБ"

# --- Поиск в интернете ---
def clean_text(t):
    if not t: return ""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(t))).strip()

def clean_href(h):
    if h.startswith("//"): h = "https:" + h
    if "/l/?uddg=" in h:
        try:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(h).query)
            if "uddg" in qs: return qs["uddg"][0]
        except: pass
    return h

class DDGParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self.snippets = [], []
        self._in_link, self._link = False, None
        self._in_snippet, self._snippet = False, None
    
    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        cls = attrs.get("class", "")
        if tag == "a" and "result__a" in cls:
            self._in_link = True
            self._link = {"href": attrs.get("href", ""), "text": ""}
        if ("result__snippet" in cls or "result-snippet" in cls) and tag in ("a", "td", "div", "span", "p"):
            self._in_snippet = True
            self._snippet = ""
    
    def handle_data(self, data):
        if self._in_link and self._link: self._link["text"] += data
        if self._in_snippet: self._snippet = (self._snippet or "") + data
    
    def handle_endtag(self, tag):
        if tag == "a" and self._in_link:
            if self._link: self.links.append(self._link)
            self._in_link, self._link = False, None
        if self._in_snippet and tag in ("a", "td", "div", "span", "p"):
            if self._snippet is not None: self.snippets.append(self._snippet)
            self._in_snippet, self._snippet = False, None

def ddg_search(query, max_results=5):
    data = urllib.parse.urlencode({"q": query, "kl": "ru-ru"}).encode("utf-8")
    req = urllib.request.Request("https://html.duckduckgo.com/html/", data=data, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as r:
        page = r.read().decode("utf-8", "ignore")
    
    parser = DDGParser()
    parser.feed(page)
    
    results = []
    for i, link in enumerate(parser.links):
        url = clean_href(link.get("href", ""))
        if not url.startswith("http"): continue
        snippet = parser.snippets[i] if i < len(parser.snippets) else ""
        results.append({"title": clean_text(link.get("text", "")) or url, "url": url, "body": clean_text(snippet)})
        if len(results) >= max_results: break
    return results

def wiki_search(query, limit=5):
    params = {"action": "query", "list": "search", "srsearch": query, "format": "json", "srlimit": limit, "srprop": "snippet"}
    req = urllib.request.Request(f"https://ru.wikipedia.org/w/api.php?{urllib.parse.urlencode(params)}", headers=HEADERS)
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as r:
        data = json.loads(r.read().decode("utf-8"))
    
    results = []
    for item in data.get("query", {}).get("search", []):
        title = item.get("title", "")
        snippet = clean_text(item.get("snippet", ""))
        url = "https://ru.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_"))
        results.append({"title": title, "url": url, "body": snippet})
    return results[:limit]

def wiki_extract(title, chars=2500):
    params = {"action": "query", "prop": "extracts", "explaintext": "1", "exchars": str(chars), "exlimit": "1", "titles": title, "format": "json", "redirects": "1"}
    req = urllib.request.Request(f"https://ru.wikipedia.org/w/api.php?{urllib.parse.urlencode(params)}", headers=HEADERS)
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as r:
        data = json.loads(r.read().decode("utf-8"))
    
    for page in data.get("query", {}).get("pages", {}).values():
        if page.get("extract"): return clean_text(page["extract"])
    return ""

def search_web(query, max_results=5, deep=False):
    sources, seen = [], set()
    
    def add(items):
        for item in items:
            url = item.get("url", "").split("#")[0]
            if url and url not in seen:
                seen.add(url)
                sources.append(item)
    
    try: add(ddg_search(query, max_results * 2 if deep else max_results))
    except: pass
    
    try: add(wiki_search(query, max(2, max_results // 2)))
    except: pass
    
    # Обогатить Wikipedia
    for src in sources[:3]:
        if "ru.wikipedia.org/wiki/" in src.get("url", ""):
            try:
                title = urllib.parse.unquote(src["url"].rsplit("/", 1)[-1]).replace("_", " ")
                text = wiki_extract(title, 2500)
                if text and len(text) > len(src.get("body", "")):
                    src["body"] = text[:2500]
            except: pass
    
    return sources[:max_results * (2 if deep else 1)]

def build_context(query, sources, max_chars=6000, per_source=1800):
    parts, used, total = [], [], 0
    header = f"Поисковый запрос: {query}\n\n"
    parts.append(header)
    total += len(header)
    
    for i, src in enumerate(sources, 1):
        body = (src.get("body") or "")[:per_source]
        block = f"[{i}] {src.get('title', '')}\nURL: {src.get('url', '')}\nТекст: {body}\n\n"
        if total + len(block) > max_chars:
            block = block[:max(0, max_chars - total)]
        parts.append(block)
        total += len(block)
        used.append(src)
        if total >= max_chars: break
    
    return "".join(parts), used

def source_list(used):
    return "\n".join(f"[{i}] {s.get('title', '')} — {s.get('url', '')}" for i, s in enumerate(used, 1))

# --- Движок ---
class Engine:
    def __init__(self):
        self.llm = None
        self.model_path = None
        self.n_ctx = None
        self.n_gpu_layers = None
    
    def auto_layers(self):
        if not HAS_GPU: return 0
        if GPU_MEM_GB >= 16: return -1
        if GPU_MEM_GB >= 12: return 35
        if GPU_MEM_GB >= 10: return 25
        if GPU_MEM_GB >= 8: return 20
        if GPU_MEM_GB >= 6: return 10
        return 5
    
    def unload(self):
        if self.llm:
            print("Выгружаю модель...")
            del self.llm
            self.llm = None
    
    def load(self, path, n_ctx=4096, n_gpu_layers=None):
        if self.llm and self.model_path == path and self.n_ctx == n_ctx and self.n_gpu_layers == n_gpu_layers:
            return
        
        self.unload()
        if n_gpu_layers is None: n_gpu_layers = self.auto_layers()
        
        print(f"Загружаю: {path}\nКонтекст: {n_ctx}, GPU слоёв: {n_gpu_layers}")
        
        try:
            self.llm = Llama(model_path=path, n_ctx=n_ctx, n_gpu_layers=n_gpu_layers, verbose=False)
            self.model_path, self.n_ctx, self.n_gpu_layers = path, n_ctx, n_gpu_layers
            print("Готово.")
        except Exception as e:
            print("Ошибка:", e)
            if n_gpu_layers != 0:
                print("Пробую CPU...")
                try:
                    self.llm = Llama(model_path=path, n_ctx=n_ctx, n_gpu_layers=0, verbose=False)
                    self.model_path, self.n_ctx, self.n_gpu_layers = path, n_ctx, 0
                    print("Готово на CPU.")
                except Exception as e2:
                    print("И CPU не работает:", e2)
                    raise
    
    def generate(self, messages, max_new, temp, stop_event):
        if not self.llm: raise RuntimeError("Модель не загружена.")
        
        parts = []
        try:
            stream = self.llm.create_chat_completion(messages=messages, max_tokens=max_new, temperature=temp, top_p=0.95, repeat_penalty=1.1, stream=True)
            for chunk in stream:
                if stop_event.is_set(): break
                content = (chunk.get("choices") or [{}])[0].get("delta", {}).get("content", "")
                if content:
                    print(content, end="", flush=True)
                    parts.append(content)
        except Exception as e:
            print(f"\nОшибка: {e}")
            raise
        
        print()
        return "".join(parts).strip()
    
    def generate_text(self, messages, max_new=250, temp=0.2):
        if not self.llm: raise RuntimeError("Модель не загружена.")
        
        try:
            r = self.llm.create_chat_completion(messages=messages, max_tokens=max_new, temperature=temp, top_p=0.9, repeat_penalty=1.1, stream=False)
            return ((r.get("choices") or [{}])[0].get("message") or {}).get("content", "").strip()
        except:
            prompt = "".join(f"<|{m.get('role', 'user')}|>\n{m.get('content', '')}<|end|>\n" for m in messages) + "<|assistant|>\n"
            r = self.llm.create_completion(prompt=prompt, max_tokens=max_new, temperature=temp, top_p=0.9, repeat_penalty=1.1, stream=False)
            return ((r.get("choices") or [{}])[0].get("text") or "").strip()

# --- Состояние ---
class State:
    def __init__(self):
        self.repo_id = MODELS["coder7"]
        self.quant = DEFAULT_QUANT
        self.model_path = None
        self.max_new = 400
        self.temp = 0.7
        self.n_ctx = 4096
        self.n_gpu_layers = None
        self.history = [{"role": "system", "content": SYSTEM}]
        self.auto_search = True
        self.search_results = 5
        self.deep_mode = False
        self.last_hf = []
        self.cached = []
        self.active_skill = None
        self.skill_text = ""
        self.memory_enabled = True
        self.session_summary = ""
        self.memory_max = 24
        self.memory_keep = 10

def trim_history(h, keep=8):
    return h if len(h) <= keep + 1 else [h[0]] + h[-keep:]

def save_history(h, filename=None):
    if not filename: filename = f"chat_{time.strftime('%Y%m%d_%H%M%S')}.txt"
    with open(filename, "w", encoding="utf-8") as f:
        for m in h:
            if m["role"] == "system": continue
            who = "Ты" if m["role"] == "user" else "ИИ"
            f.write(f"{who}: {m['content']}\n\n")
    print("Сохранено:", filename)

# --- Память ---
def build_prompt(state):
    p = SYSTEM
    if state.skill_text:
        p += f"\n\nАктивный скилл:\n{state.skill_text[:6000]}"
    if state.memory_enabled and state.session_summary:
        p += f"\n\nПамять сессии:\n{state.session_summary[:1500]}"
    return p

def format_for_summary(h):
    lines = []
    for m in h[1:]:
        role, content = m.get("role", ""), m.get("content", "")
        if role == "user": lines.append(f"Ты: {content[:1000]}")
        elif role == "assistant": lines.append(f"ИИ: {content[:1000]}")
    return "\n".join(lines)

def make_summary(state, engine):
    if not state.memory_enabled: return
    old = state.history[1:-state.memory_keep]
    if not old or not ensure_loaded(state, engine): return
    
    prompt = f"Сделай краткое резюме диалога на русском. Максимум 12 предложений. Оставь главное.\n\nДиалог:\n{format_for_summary(old)[:8000]}"
    messages = [{"role": "system", "content": "Ты кратко суммаризируешь диалог."}, {"role": "user", "content": prompt}]
    
    try:
        summary = engine.generate_text(messages, 250, 0.2)
        if summary:
            state.session_summary = summary[:1500]
            print("Память обновлена.")
    except Exception as e:
        print("Ошибка памяти:", e)

def compress_history(state, engine):
    if not state.memory_enabled or len(state.history) <= state.memory_max: return
    make_summary(state, engine)
    state.history = [state.history[0]] + state.history[-state.memory_keep:]

# --- Скиллы ---
def list_skills():
    skills = []
    try:
        for name in os.listdir(SKILLS_DIR):
            if name.lower().endswith((".md", ".txt")):
                path = os.path.join(SKILLS_DIR, name)
                if os.path.isfile(path):
                    skills.append({"name": name, "path": path, "size": os.path.getsize(path)})
    except: pass
    return sorted(skills, key=lambda x: x["name"].lower())

def print_skills():
    skills = list_skills()
    if not skills:
        print("Скиллов нет. Добавь: /skill add ссылка")
        return
    print("Скиллы:")
    for i, s in enumerate(skills, 1):
        print(f"{i}. {s['name']} ({human_size(s['size'])})")

def add_skill(url):
    if not url:
        print("Использование: /skill add ссылка")
        return
    
    # Нормализация GitHub
    if "github.com" in url and "/blob/" in url:
        url = url.replace("github.com", "raw.githubusercontent.com").replace("/blob/", "/")
    if "huggingface.co" in url and "/blob/" in url:
        url = url.replace("/blob/", "/raw/")
    
    parsed = urllib.parse.urlparse(url)
    if parsed.netloc.lower() not in ("raw.githubusercontent.com", "huggingface.co"):
        print("Только GitHub raw или Hugging Face")
        return
    
    if not parsed.path.lower().endswith((".md", ".txt")):
        print("Только .md или .txt")
        return
    
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as r:
            data = r.read().decode("utf-8", "ignore")
    except Exception as e:
        print("Ошибка:", e)
        return
    
    if len(data) > 120000:
        print("Слишком большой файл")
        return
    
    name = re.sub(r"[^\w\-\.]+", "_", os.path.basename(parsed.path) or "skill.md").strip("._")[:80]
    if not name.lower().endswith((".md", ".txt")): name += ".md"
    
    path = os.path.join(SKILLS_DIR, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(data)
    
    print("Сохранено:", path)
    print(f"Активировать: /skill use {name}")

def find_skill(name_or_idx):
    skills = list_skills()
    if not skills: return None
    
    try:
        idx = int(name_or_idx)
        if 1 <= idx <= len(skills): return skills[idx - 1]
    except: pass
    
    needle = str(name_or_idx).lower()
    for s in skills:
        if s["name"].lower() == needle or needle in s["name"].lower(): return s
    return None

def use_skill(state, name_or_idx):
    if not name_or_idx:
        print("Использование: /skill use имя_или_номер")
        print_skills()
        return
    
    skill = find_skill(name_or_idx)
    if not skill:
        print("Не найден")
        print_skills()
        return
    
    try:
        with open(skill["path"], "r", encoding="utf-8", errors="replace") as f:
            text = f.read(8000)
    except Exception as e:
        print("Ошибка:", e)
        return
    
    state.active_skill = skill["name"]
    state.skill_text = text
    print(f"Активирован: {skill['name']}")

# --- Проекты ---
def extract_code(text):
    blocks = re.findall(r"```(?:python|py)?\s*\n(.*?)```", text, re.S | re.I)
    if blocks: return max(blocks, key=len).strip()
    
    lines, started = [], False
    for line in text.splitlines():
        if not started and re.match(r"\s*(import |from |def |class |@|if __name__|#)", line):
            started = True
        if started: lines.append(line)
    return "\n".join(lines).strip()

def list_projects():
    projects = []
    try:
        for name in os.listdir(PROJECTS_DIR):
            path = os.path.join(PROJECTS_DIR, name)
            main = os.path.join(path, "main.py")
            if os.path.isdir(path) and os.path.isfile(main):
                projects.append({"name": name, "path": path, "main": main, "mtime": os.path.getmtime(main)})
    except: pass
    return sorted(projects, key=lambda x: x["mtime"], reverse=True)

def print_projects():
    projects = list_projects()
    if not projects:
        print("Проектов нет. Создай: /create задача")
        return
    print("Проекты:")
    for i, p in enumerate(projects, 1):
        print(f"{i}. {p['name']}\n   {p['path']}")
    print("\nЗапустить: /run 1")

def confirm(text):
    try: return input(f"{text} [y/N]: ").strip().lower() in ("y", "yes", "да", "д")
    except: return False

def create_project(state, engine, task):
    if not task:
        print("Использование: /create задача")
        return
    
    if not ensure_loaded(state, engine): return
    
    prompt = f"Создай Python проект: {task}\n\nТребования:\n1. ТОЛЬКО блок ```python``` с полным кодом main.py.\n2. Без TODO, pass, объяснений.\n3. Добавь if __name__ == '__main__'.\n4. Комментарии по-русски."
    messages = [{"role": "system", "content": build_prompt(state)}] + state.history[1:][-2:] + [{"role": "user", "content": prompt}]
    
    print("Генерирую код...")
    stop_event = threading.Event()
    
    try:
        answer = engine.generate(messages, max(1200, state.max_new), state.temp, stop_event)
    except Exception as e:
        print("Ошибка:", e)
        return
    
    code = extract_code(answer)
    if not code:
        print("Нет валидного кода. Сохраняю сырой ответ.")
        raw_dir = os.path.join(PROJECTS_DIR, f"{time.strftime('%Y%m%d_%H%M%S')}_failed_{re.sub(r'[^\w\-]', '_', task)[:40]}")
        os.makedirs(raw_dir, exist_ok=True)
        with open(os.path.join(raw_dir, "raw.txt"), "w", encoding="utf-8") as f:
            f.write(f"{task}\n\nОтвет:\n{answer}")
        print("Папка:", raw_dir)
        return
    
    folder = f"{time.strftime('%Y%m%d_%H%M%S')}_{re.sub(r'[^\w\-]', '_', task)[:40]}"
    project_dir = os.path.join(PROJECTS_DIR, folder)
    os.makedirs(project_dir, exist_ok=True)
    
    with open(os.path.join(project_dir, "main.py"), "w", encoding="utf-8") as f:
        f.write(code + "\n")
    
    with open(os.path.join(project_dir, "prompt.txt"), "w", encoding="utf-8") as f:
        f.write(f"{task}\n\nОтвет:\n{answer}\n")
    
    print(f"\nПроект создан: {project_dir}")
    print("Запустить: /run 1")
    
    state.history.append({"role": "user", "content": f"/create {task}"})
    state.history.append({"role": "assistant", "content": f"Проект создан: {project_dir}"})
    compress_history(state, engine)

def run_project(state, arg):
    projects = list_projects()
    if not projects:
        print("Проектов нет")
        return
    
    if not arg:
        print("Укажи номер: /run 1")
        print_projects()
        return
    
    try: idx = int(arg)
    except:
        print("Нужен номер")
        return
    
    if not (1 <= idx <= len(projects)):
        print(f"Нет проекта {idx}")
        print_projects()
        return
    
    project = projects[idx - 1]
    print(f"Проект: {project['path']}\nФайл: {project['main']}")
    
    if not confirm("Запустить?"):
        print("Отменено")
        return
    
    try:
        r = subprocess.run([sys.executable, project["main"]], cwd=project["path"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        print(f"Код: {r.returncode}")
        if r.stdout.strip(): print("\nВывод:\n" + r.stdout.strip()[:4000])
        if r.stderr.strip(): print("\nОшибки:\n" + r.stderr.strip()[:4000])
    except subprocess.TimeoutExpired:
        print("Таймаут 30с")
    except Exception as e:
        print("Ошибка:", e)

# --- Загрузка модели ---
def ensure_loaded(state, engine):
    if engine.llm and engine.model_path == state.model_path and engine.n_ctx == state.n_ctx and (state.n_gpu_layers is None or engine.n_gpu_layers == state.n_gpu_layers):
        return True
    
    if state.model_path and os.path.exists(state.model_path):
        try:
            engine.load(state.model_path, state.n_ctx, state.n_gpu_layers)
            return True
        except Exception as e:
            print("Ошибка:", e)
            state.model_path = None
    
    if not state.repo_id or "/" not in state.repo_id:
        print("Модель не выбрана. Выбери: /model coder7")
        return False
    
    print(f"Ищу файлы в {state.repo_id}...")
    files = list_gguf_files(state.repo_id)
    if not files:
        print("Нет GGUF файлов")
        return False
    
    filename = pick_gguf(files, state.quant)
    if not filename:
        print("Не выбран файл")
        return False
    
    parts = get_split_group(files, filename)
    print(f"Файл: {filename}")
    if len(parts) > 1: print(f"Split: {len(parts)} частей")
    
    paths = []
    for part in parts:
        path = download_gguf(state.repo_id, part)
        if not path:
            print(f"Не скачал: {part}")
            return False
        paths.append(path)
    
    state.model_path = paths[0]
    state.quant = quant_from_filename(os.path.basename(state.model_path))
    
    try:
        engine.load(state.model_path, state.n_ctx, state.n_gpu_layers)
        return True
    except Exception as e:
        print("Ошибка загрузки:", e)
        return False

# --- Выбор при старте ---
def choose_startup(state):
    models = list_cached()
    state.cached = models
    
    if not models:
        print("Нет моделей в D:\\hf\\gguf")
        print("Выбери: /model coder7 или /hf qwen coder")
        return
    
    if len(models) == 1:
        m = models[0]
        state.model_path, state.repo_id, state.quant = m["path"], m["filename"], m["quant"]
        print(f"Модель: {m['filename']} ({m['quant']}, {human_size(m['size'])})")
        if "coder" in m["filename"].lower():
            print("Это coder. Для общения: /hf qwen instruct")
        return
    
    print(f"Моделей: {len(models)}\nВыбери:")
    for i, m in enumerate(models, 1):
        split = f" [split {m['parts']}]" if m.get("split") else ""
        print(f"{i}. {m['filename']} ({m['quant']}){split} — {human_size(m['size'])}")
    
    print("Номер или Enter для первой:")
    try: choice = input("> ").strip()
    except: choice = ""
    
    if not choice:
        m = models[0]
    else:
        try:
            idx = int(choice)
            m = models[idx - 1] if 1 <= idx <= len(models) else models[0]
        except: m = models[0]
    
    state.model_path, state.repo_id, state.quant = m["path"], m["filename"], m["quant"]
    print(f"Выбрана: {state.repo_id}")

# --- Поиск ---
def should_search(text):
    if not text or text.startswith("/search"): return False
    if SEARCH_TRIGGERS.search(text): return True
    if "?" in text and len(text) > 15:
        simple = ["как дела", "кто ты", "привет", "спасибо", "пока"]
        if not any(sq in text.lower() for sq in simple): return True
    return False

def do_search(state, engine, query):
    print("🔍 Ищу...", end="", flush=True)
    try: sources = search_web(query, state.search_results, state.deep_mode)
    except Exception as e:
        print(f" Ошибка: {e}")
        return
    
    if not sources:
        print(" Ничего не нашёл")
        return
    
    print(f" Нашёл {len(sources)}")
    if not ensure_loaded(state, engine): return
    
    max_chars = min(6000, max(1500, state.n_ctx * 2))
    per_source = 1200 if not state.deep_mode else 2000
    context, used = build_context(query, sources, max_chars, per_source)
    
    prompt = f"Вопрос: {query}\n\nИсточники:\n{context}\n\nОтветь, используя ТОЛЬКО эти источники. Указывай [1], [2]. Если нет ответа — скажи."
    keep = 2 if state.n_ctx < 4096 else 4
    messages = [{"role": "system", "content": build_prompt(state)}] + state.history[1:][-keep:] + [{"role": "user", "content": prompt}]
    
    print("💡 Анализирую...\nИИ: ", end="", flush=True)
    stop_event = threading.Event()
    
    try: answer = engine.generate(messages, state.max_new, state.temp, stop_event)
    except Exception as e:
        print(f"Ошибка: {e}")
        return
    
    final = answer + f"\n\n📚 Источники:\n{source_list(used)}"
    state.history.append({"role": "user", "content": query})
    state.history.append({"role": "assistant", "content": final})
    compress_history(state, engine)

# --- Команды ---
def handle_cmd(line, state, engine):
    parts = line.split(maxsplit=1)
    cmd, arg = parts[0].lower(), parts[1].strip() if len(parts) > 1 else ""
    
    if cmd in ("/exit", "/quit", "/выход"): return False
    
    if cmd == "/help": print(HELP)
    elif cmd == "/clear":
        state.history = [{"role": "system", "content": SYSTEM}]
        state.session_summary = ""
        print("Очищено")
    
    elif cmd == "/models":
        for k, v in MODELS.items():
            marker = " <-" if v == state.repo_id else ""
            print(f"{k}: {v}{marker}")
    
    elif cmd == "/cache":
        models = list_cached()
        state.cached = models
        if not models: print("Нет моделей")
        else:
            print("Модели:")
            for i, m in enumerate(models, 1):
                split = f" [split {m['parts']}]" if m.get("split") else ""
                print(f"{i}. {m['filename']} ({m['quant']}){split} — {human_size(m['size'])}")
    
    elif cmd == "/hf":
        if not arg: print("Использование: /hf запрос")
        else:
            print(f"Ищу: {arg}...")
            found = search_hf(arg, 10)
            state.last_hf = found
            if not found: print("Не найдено")
            else:
                print(f"\nНайдено (популярность ↓):\n")
                for i, m in enumerate(found, 1):
                    print(f"{i}. {m['id']}\n   Загрузки: {m['downloads']:,} | Лайки: {m['likes']}")
                print("\nВыбрать: /model номер")
    
    elif cmd == "/files":
        if not state.repo_id or "/" not in state.repo_id:
            print("Укажи репозиторий: /model coder7")
        else:
            files = list_gguf_files(state.repo_id)
            if not files: print("Нет файлов")
            else:
                print(f"Файлы в {state.repo_id}:")
                for i, f in enumerate(files, 1):
                    tag = " [split]" if is_split(f) else ""
                    print(f"{i}. {f}{tag}")
    
    elif cmd == "/quant":
        if not arg: print(f"Текущий: {state.quant}\nПримеры: Q4_K_M, Q5_K_M, Q6_K")
        else:
            state.quant = arg.upper()
            state.model_path = None
            engine.unload()
            print(f"Квант: {state.quant}")
    
    elif cmd == "/model":
        if not arg: print(f"Модель: {state.repo_id}\nКвант: {state.quant}\nПуть: {state.model_path or 'нет'}")
        else:
            key = arg.lower()
            selected = None
            
            if key in MODELS:
                selected = MODELS[key]
                state.quant = DEFAULT_QUANT
                state.model_path = None
                engine.unload()
            elif state.last_hf:
                try:
                    idx = int(key)
                    if 1 <= idx <= len(state.last_hf):
                        selected = state.last_hf[idx - 1]["id"]
                        state.quant = DEFAULT_QUANT
                        state.model_path = None
                        engine.unload()
                except: pass
            
            if selected is None and state.cached:
                try:
                    idx = int(key)
                    if 1 <= idx <= len(state.cached):
                        m = state.cached[idx - 1]
                        state.repo_id, state.quant, state.model_path = m["filename"], m["quant"], m["path"]
                        engine.unload()
                        print(f"Из кэша: {state.repo_id}")
                        selected = "cached"
                except: pass
            
            if selected == "cached": pass
            elif selected:
                state.repo_id = selected
                print(f"Выбрана: {state.repo_id}")
            elif "/" in arg:
                state.repo_id = arg
                state.quant = DEFAULT_QUANT
                state.model_path = None
                engine.unload()
                print(f"Внешняя: {state.repo_id}")
            else:
                print("Не понял. Пример: /model coder7")
    
    elif cmd == "/tokens":
        if arg:
            try: state.max_new = max(32, int(arg)); print(f"Токенов: {state.max_new}")
            except: print("Число")
    
    elif cmd == "/temp":
        if arg:
            try: state.temp = max(0.0, float(arg)); print(f"Температура: {state.temp}")
            except: print("Число")
    
    elif cmd == "/ctx":
        if arg:
            try:
                state.n_ctx = max(512, int(arg))
                engine.unload()
                print(f"Контекст: {state.n_ctx}")
            except: print("Число")
    
    elif cmd == "/layers":
        if arg:
            try:
                state.n_gpu_layers = int(arg)
                engine.unload()
                print(f"GPU слоёв: {state.n_gpu_layers}")
            except: print("Число")
    
    elif cmd == "/memory":
        sub = arg.split(maxsplit=1)
        sub_cmd = sub[0].lower() if sub else "info"
        sub_arg = sub[1].strip() if len(sub) > 1 else ""
        
        if sub_cmd == "on": state.memory_enabled = True; print("Вкл")
        elif sub_cmd == "off": state.memory_enabled = False; state.session_summary = ""; print("Выкл")
        elif sub_cmd == "clear": state.session_summary = ""; print("Очищено")
        elif sub_cmd == "show": print(state.session_summary if state.session_summary else "Нет резюме")
        elif sub_cmd == "update": make_summary(state, engine)
        elif sub_cmd == "info":
            print(f"Память: {'вкл' if state.memory_enabled else 'выкл'}")
            print(f"Резюме: {'есть' if state.session_summary else 'нет'}")
            print(f"История: {len(state.history)}")
        else:
            print("Команды: /memory on/off/show/clear/update/info")
    
    elif cmd == "/create": create_project(state, engine, arg)
    elif cmd == "/projects": print_projects()
    elif cmd == "/run": run_project(state, arg)
    
    elif cmd in ("/skills", "/skill"):
        sub = arg.split(maxsplit=1)
        sub_cmd = sub[0].lower() if sub else "list"
        sub_arg = sub[1].strip() if len(sub) > 1 else ""
        
        if sub_cmd == "add": add_skill(sub_arg)
        elif sub_cmd == "use": use_skill(state, sub_arg)
        elif sub_cmd == "off": state.active_skill = None; state.skill_text = ""; print("Выкл")
        elif sub_cmd == "list": print_skills()
        elif sub_cmd == "remove":
            skill = find_skill(sub_arg)
            if not skill: print("Не найден")
            elif confirm(f"Удалить {skill['name']}?"):
                try:
                    os.remove(skill["path"])
                    if state.active_skill == skill["name"]:
                        state.active_skill = None
                        state.skill_text = ""
                    print("Удалён")
                except Exception as e: print("Ошибка:", e)
        else:
            print("Команды: /skill add/use/list/off/remove")
    
    elif cmd == "/search":
        if arg: do_search(state, engine, arg)
        else: print("Использование: /search запрос")
    
    elif cmd == "/auto":
        v = arg.lower()
        if v in ("on", "вкл", "да", "1"): state.auto_search = True; print("Вкл")
        elif v in ("off", "выкл", "нет", "0"): state.auto_search = False; print("Выкл")
        else: print(f"Сейчас: {state.auto_search}")
    
    elif cmd == "/deep":
        v = arg.lower()
        if v in ("on", "вкл", "да", "1"): state.deep_mode = True; print("Вкл")
        elif v in ("off", "выкл", "нет", "0"): state.deep_mode = False; print("Выкл")
        else: print(f"Сейчас: {state.deep_mode}")
    
    elif cmd == "/results":
        if arg:
            try: state.search_results = max(1, min(10, int(arg))); print(f"Источников: {state.search_results}")
            except: print("Число 1-10")
    
    elif cmd == "/save": save_history(state.history, arg if arg else None)
    
    elif cmd == "/info":
        print(f"Модель: {state.repo_id}")
        print(f"Квант: {state.quant}")
        print(f"Путь: {state.model_path or 'нет'}")
        print(f"GPU: {HAS_GPU} ({GPU_MEM_GB:.1f} ГБ)")
        print(f"GPU слоёв: {state.n_gpu_layers if state.n_gpu_layers is not None else 'авто'}")
        print(f"Контекст: {state.n_ctx}")
        print(f"Токенов: {state.max_new}")
        print(f"Температура: {state.temp}")
        print(f"Автопоиск: {state.auto_search}")
        print(f"Deep: {state.deep_mode}")
        print(f"Источников: {state.search_results}")
        print(f"Скилл: {state.active_skill or 'нет'}")
        print(f"Память: {'вкл' if state.memory_enabled else 'выкл'}")
        print(f"История: {len(state.history)}")
    
    elif cmd == "/nuke":
        print("УДАЛЯЮ КЭШ GGUF...")
        try:
            engine.unload()
            if os.path.exists(GGUF_DIR):
                shutil.rmtree(GGUF_DIR)
                os.makedirs(GGUF_DIR, exist_ok=True)
                print("Удалено")
            else: print("Пусто")
            state.model_path, state.cached = None, []
        except Exception as e: print("Ошибка:", e)
    
    else: print("Неизвестная команда. /help")
    
    return True

# --- Главный цикл ---
def main():
    engine = Engine()
    state = State()
    
    print("Терминальный ИИ на GGUF")
    print("Проверяю кэш...")
    choose_startup(state)
    print(f"\nМодель: {state.repo_id} {state.quant}")
    print("/help — команды\n")
    
    while True:
        try: user = input("\nТы: ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nПока.")
            break
        
        if not user: continue
        
        if user.startswith("/"):
            if not handle_cmd(user, state, engine):
                print("Пока.")
                break
            continue
        
        if state.auto_search and should_search(user):
            do_search(state, engine, user)
            continue
        
        if not ensure_loaded(state, engine): continue
        
        state.history.append({"role": "user", "content": user})
        keep = 4 if state.n_ctx < 4096 else 8
        messages = [{"role": "system", "content": build_prompt(state)}] + trim_history(state.history, keep)[1:]
        
        print("ИИ: ", end="", flush=True)
        stop_event = threading.Event()
        
        try: answer = engine.generate(messages, state.max_new, state.temp, stop_event)
        except KeyboardInterrupt: print("Остановлено"); continue
        except Exception as e: print(f"Ошибка: {e}"); continue
        
        state.history.append({"role": "assistant", "content": answer})
        compress_history(state, engine)

if __name__ == "__main__":
    main()