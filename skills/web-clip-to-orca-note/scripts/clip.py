#!/usr/bin/env python3
"""
clip.py — 网页剪藏到 Orca Note（虎鲸笔记）的确定性步骤合集。

子命令：
  extract  从保存的 HTML（静态抓取）或浏览器提取的 JSON 生成 article.json
  assets   下载正文图片 → 转 AVIF → 存入 <repo>/assets/<标题>_<年月日小时>/ → 重写图片路径 → 生成 article.md
  publish  在今日日记末尾插入标题块（H2）与摘要正文，打「剪藏」标签并填 4 个属性，读回自检
  verify   读回检查一个已剪藏的标题块

依赖：Python 3.8+；静态提取需要 lxml；AVIF 编码需要 avifenc / ffmpeg(libsvtav1|libaom-av1) / magick 之一（macOS 上系统自带的 sips 也可作为候选，非必需）；
写入需要 orcanote CLI（Orca Note 的 MCP 命令行）以及 Orca Note 正在运行并打开了目标库。
所有路径用 pathlib/os.path 拼接，临时文件用 tempfile，不依赖任何特定平台的路径约定或 shell。
"""

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit, parse_qs

# ---------------- 剪藏格式常量（如你的库用别的名字，改这里） ----------------
TAG_NAME = "剪藏"
TAG_PROPS = {
    "分类": "block-ref",
    "网址": "link",
    "剪藏时间": "datetime",
    "关键词": "text",
    "封面": "image",
}
# Orca Note 内部把链接类属性存为 PropType.Text + typeArgs.subType="link"，
# 「分类」是 PropType.BlockRefs(2)，「剪藏时间」是 PropType.DateTime(5) + subType datetime，
# 「关键词」是 PropType.Text(1)。用于 core.editor.setProperties 把属性定义规范化（兼容旧库）。
TAG_PROP_DEFS = [
    {"name": "分类", "type": 2, "value": None, "pos": 0},
    {"name": "网址", "type": 1, "typeArgs": {"subType": "link"}, "value": None, "pos": 1},
    {"name": "剪藏时间", "type": 5, "typeArgs": {"subType": "datetime"}, "value": None, "pos": 2},
    {"name": "关键词", "type": 1, "value": None, "pos": 3},
    {"name": "封面", "type": 1, "typeArgs": {"subType": "image"}, "value": None, "pos": 4},
]
DEFAULT_TITLE_LEVEL = 2
UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

NOISE_TAGS = {
    "script", "style", "noscript", "template", "svg", "canvas", "form", "button",
    "input", "select", "textarea", "nav", "aside", "footer", "header", "dialog",
    "link", "meta",
}
NOISE_RE = re.compile(
    r"(^|[-_\s])(comment|comments|share|social|related|recommend|advert|advertisement|ads?|"
    r"subscribe|newsletter|breadcrumb|toolbar|sidebar|popup|cookie|banner|login|signup|"
    r"qrcode|pagination|pager|footer|header|nav|menu)([-_\s]|$)",
    re.I,
)
HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
BLOCK_TAGS = {
    "p", "div", "section", "article", "main", "ul", "ol", "li", "h1", "h2", "h3", "h4",
    "h5", "h6", "blockquote", "pre", "figure", "table", "hr", "img", "iframe", "video",
}


def die(msg, code=2):
    print(json.dumps({"success": False, "error": msg}, ensure_ascii=False))
    sys.exit(code)


def log(msg):
    print(msg, file=sys.stderr)


def clean_text(s):
    if not s:
        return ""
    s = s.replace("\u00a0", " ")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r" ?\n ?", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


# ======================= extract: 静态 HTML ↓ =======================

def _localname(el):
    t = el.tag if isinstance(el.tag, str) else ""
    return t.lower()


def _text_of(el):
    return clean_text(el.text_content())


def _has_block_child(el):
    return any(_localname(ch) in BLOCK_TAGS for ch in el)


def _img_src(el):
    for attr in ("src", "data-src", "data-original", "data-lazy-src", "data-actualsrc"):
        v = (el.get(attr) or "").strip()
        if v and not v.startswith("data:image/gif"):
            return v
    srcset = el.get("srcset") or el.get("data-srcset") or ""
    if srcset:
        first = srcset.split(",")[0].strip().split(" ")[0]
        if first and not first.startswith("data:image/gif"):
            return first
    return ""


def _normalize_video_url(src):
    """把常见站点的 embed 播放地址换成可阅读的观看链接。"""
    try:
        u = urlsplit(src)
        host = u.hostname or ""
        q = parse_qs(u.query)
        if "bilibili.com" in host and "bvid" in q:
            return f"https://www.bilibili.com/video/{q['bvid'][0]}"
        m = re.search(r"/embed/([A-Za-z0-9_-]{6,})", u.path)
        if "youtube" in host and m:
            return f"https://www.youtube.com/watch?v={m.group(1)}"
        m = re.search(r"/video/(\d+)", u.path)
        if host.endswith("player.vimeo.com") and m:
            return f"https://vimeo.com/{m.group(1)}"
    except Exception:
        pass
    return src


class StaticExtractor:
    def __init__(self, base_url):
        self.base = base_url
        self.seen_img = set()

    def abs(self, u):
        if not u:
            return u
        if u.startswith("data:"):
            return u
        return urljoin(self.base or "", u)

    def add_img(self, el, blocks, alt_hint=""):
        mark = id(el)
        # 用属性标记避免重复（lxml 代理对象 id 不稳定）
        if el.get("data-clip-seen"):
            return
        el.set("data-clip-seen", "1")
        src = _img_src(el)
        if not src:
            return
        try:
            w = int(float(el.get("width") or 0))
            h = int(float(el.get("height") or 0))
        except ValueError:
            w = h = 0
        if (w and w < 80) or (h and h < 80):
            return
        blocks.append(
            {
                "type": "image",
                "src": self.abs(src),
                "alt": clean_text(el.get("alt") or alt_hint or ""),
                "width": w or None,
                "height": h or None,
            }
        )

    def add_video(self, el, blocks):
        tag = _localname(el)
        if tag == "iframe":
            src = (el.get("src") or el.get("data-src") or "").strip()
        else:
            src = (el.get("src") or el.get("data-src") or "").strip()
            if not src:
                for so in el.iter("source"):
                    src = (so.get("src") or "").strip()
                    if src:
                        break
        if src:
            blocks.append({"type": "video", "src": self.abs(src)})

    def walk(self, el, blocks, title):
        tag = _localname(el)
        if not tag or tag in NOISE_TAGS:
            return
        sig = ((el.get("class") or "") + " " + (el.get("id") or "")).strip()
        if sig and NOISE_RE.search(sig):
            return
        style = (el.get("style") or "").lower()
        if "display:none" in style.replace(" ", ""):
            return

        if tag == "img":
            self.add_img(el, blocks)
            return
        if tag in ("iframe", "video"):
            self.add_video(el, blocks)
            return
        if tag == "hr":
            blocks.append({"type": "hr"})
            return
        if tag in HEADING_TAGS:
            text = _text_of(el)
            if text and not (tag == "h1" and text == title):
                blocks.append({"type": "heading", "level": min(4, int(tag[1])), "text": text})
            for img in el.iter("img"):
                self.add_img(img, blocks)
            return
        if tag == "pre":
            code = el.text_content() or ""
            if code.strip():
                blocks.append({"type": "code", "text": code.rstrip()})
            return
        if tag == "blockquote":
            text = _text_of(el)
            for img in el.iter("img"):
                self.add_img(img, blocks)
            if text:
                blocks.append({"type": "quote", "text": text})
            return
        if tag == "figure":
            cap_el = el.find(".//figcaption")
            cap = _text_of(cap_el) if cap_el is not None else ""
            imgs = list(el.iter("img"))
            if imgs:
                for img in imgs:
                    self.add_img(img, blocks, cap)
            else:
                t = _text_of(el)
                if t:
                    blocks.append({"type": "paragraph", "text": t})
            return
        if tag in ("ul", "ol"):
            items = []
            for li in el:
                if _localname(li) == "li":
                    t = _text_of(li)
                    if t:
                        items.append(t)
            if items:
                blocks.append({"type": "list", "ordered": tag == "ol", "items": items})
            for img in el.iter("img"):
                self.add_img(img, blocks)
            return
        if tag == "table":
            rows = []
            for tr in el.iter("tr"):
                cells = [_text_of(c) for c in tr]
                cells = [c for c in cells if c]
                if cells:
                    rows.append(" | ".join(cells))
            if rows:
                blocks.append({"type": "table", "rows": rows})
            return
        if tag in ("p", "li"):
            text = _text_of(el)
            imgs = list(el.iter("img"))
            if text:
                blocks.append({"type": "paragraph", "text": text})
            for img in imgs:
                self.add_img(img, blocks)
            return
        if not _has_block_child(el):
            text = _text_of(el)
            imgs = list(el.iter("img"))
            if text:
                blocks.append({"type": "paragraph", "text": text})
            for img in imgs:
                self.add_img(img, blocks)
            return
        for ch in el:
            self.walk(ch, blocks, title)


def extract_from_html(html_text, url, selector=None, title_override=None):
    try:
        import lxml.html as LH
    except ImportError:
        die("静态提取需要 lxml（pip install lxml）；或改用浏览器提取脚本 extract_in_page.js。")

    doc = LH.document_fromstring(html_text)
    base = url or ""
    # <base href>
    for b in doc.iter("base"):
        href = b.get("href")
        if href:
            base = urljoin(base, href)
            break

    def meta(prop=None, name=None):
        if prop:
            for m in doc.iter("meta"):
                if (m.get("property") or m.get("name")) == prop:
                    return clean_text(m.get("content") or "")
        if name:
            for m in doc.iter("meta"):
                if (m.get("name") or m.get("property")) == name:
                    return clean_text(m.get("content") or "")
        return ""

    title = ""
    for h1 in doc.iter("h1"):
        t = _text_of(h1)
        if len(t) > 1:
            title = t
            break
    if not title:
        title = meta(prop="og:title")
    site_name = meta(prop="og:site_name")
    if title and site_name and title.endswith(" - " + site_name):
        title = title[: -(len(site_name) + 3)].strip()
    if not title:
        t = doc.findtext(".//title") or ""
        title = re.sub(r"\s+[-–|]\s+[^-–|]+$", "", clean_text(t)).strip()
    if title_override:
        title = title_override
    description = meta(prop="og:description") or meta(name="description")
    # 网页自带的封面候选（og:image / twitter:image），按 <base href> 规整成绝对地址
    og_image_raw = (
        meta(prop="og:image") or meta(name="twitter:image") or meta(prop="og:image:url")
    )
    og_image = urljoin(base, og_image_raw) if og_image_raw else ""

    # 噪音清理
    for el in list(doc.iter()):
        if not isinstance(el.tag, str):
            continue
        tag = _localname(el)
        if tag in NOISE_TAGS:
            _drop(el)
            continue
        sig = ((el.get("class") or "") + " " + (el.get("id") or "")).strip()
        if sig and NOISE_RE.search(sig):
            _drop(el)
            continue
        if "display:none" in (el.get("style") or "").lower().replace(" ", ""):
            _drop(el)

    def block_score(el):
        total = 0
        for p in el.iter():
            if _localname(p) in ("p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "blockquote", "pre"):
                total += len(_text_of(p))
        return total

    def descend(el):
        cur = el
        for _ in range(20):
            cur_score = block_score(cur)
            if cur_score <= 0:
                break
            best, best_score = None, 0
            for ch in cur:
                s = block_score(ch)
                if s > best_score:
                    best, best_score = ch, s
            if best is None or best_score < cur_score * 0.9:
                break
            cur = best
        return cur

    root = None
    if selector:
        root = doc.cssselect(selector)[0] if hasattr(doc, "cssselect") else None
        if root is None:
            for el in doc.iter():
                if isinstance(el.tag, str) and el.get("class") and selector.lstrip(".") in (el.get("class") or "").split():
                    root = el
                    break
        if root is None:
            die(f"找不到主内容选择器 {selector!r}")
    else:
        primary = [el for el in doc.iter() if isinstance(el.tag, str) and (
            _localname(el) == "article"
            or _localname(el) == "main"
            or (el.get("role") or "") == "main"
        )]
        if primary:
            scored = sorted(((block_score(el), el) for el in primary), key=lambda x: -x[0])
            if scored[0][0] > 150:
                root = descend(scored[0][1])
        if root is None:
            best, best_score = doc, 0
            for el in doc.iter():
                if isinstance(el.tag, str) and _localname(el) in ("div", "section", "td", "body"):
                    s = block_score(el)
                    if s > best_score:
                        best, best_score = el, s
            root = descend(best)

    ex = StaticExtractor(base)
    blocks = []
    ex.walk(root, blocks, title)
    return {
        "url": url or "",
        "title": title,
        "site": urlsplit(url or "").hostname or "",
        "description": description,
        "image": og_image,
        "content": blocks,
    }


def _drop(el):
    try:
        el.drop_tree()
    except Exception:
        parent = el.getparent()
        if parent is not None:
            parent.remove(el)


def cmd_extract(args):
    out = args.out
    if args.json:
        with open(args.json, "r", encoding="utf-8") as f:
            art = json.load(f)
        art.setdefault("url", args.url or "")
        if args.url:
            art["url"] = args.url
        if not art.get("title"):
            die("浏览器提取的 JSON 里没有 title，请用 --title 指定或检查提取脚本。")
        if args.title:
            art["title"] = args.title
        art.setdefault("site", urlsplit(art["url"]).hostname or "")
        art.setdefault("content", [])
        art["content"] = [b for b in art["content"] if b.get("type")]
        with open(out, "w", encoding="utf-8") as f:
            json.dump(art, f, ensure_ascii=False, indent=1)
        print(json.dumps({"success": True, "out": out, "title": art["title"], "blocks": len(art["content"])}, ensure_ascii=False))
        return

    if not args.html:
        die("需要 --html <保存的 HTML 文件> 或 --json <浏览器提取的 JSON 文件>")
    with open(args.html, "rb") as f:
        raw = f.read()
    html_text = raw.decode(args.encoding or "utf-8", errors="replace")
    art = extract_from_html(html_text, args.url, args.selector, args.title)
    if not art["title"]:
        die("未能识别文章标题，请用 --title 指定。")
    if len(art["content"]) < 2:
        die(
            "从静态 HTML 里几乎没提取到正文（页面可能是 JS 动态渲染的）。"
            "请用浏览器自动化打开页面并运行 scripts/extract_in_page.js 拿到 JSON，"
            "再用 `clip.py extract --json page.json --out article.json`。",
            code=3,
        )
    with open(out, "w", encoding="utf-8") as f:
        json.dump(art, f, ensure_ascii=False, indent=1)
    print(json.dumps({"success": True, "out": out, "title": art["title"], "blocks": len(art["content"])}, ensure_ascii=False))


# ======================= assets: 下载 + AVIF + 重写 =======================

def sanitize_title_for_path(title):
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", title or "")
    s = re.sub(r"\s+", "_", s)
    s = re.sub(r"_+", "_", s).strip("_. ")
    return (s or "clip")[:60]


def sniff_image_ext(data, content_type=""):
    ct = (content_type or "").lower()
    if data[:4] == b"\x89PNG":
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[4:12] in (b"ftypavif", b"ftypavis"):
        return "avif"
    if data[:2] == b"BM":
        return "bmp"
    if b"<svg" in data[:512] or "svg" in ct:
        return "svg"
    if data[4:8] == b"ftyp":
        return "heic"
    if "png" in ct:
        return "png"
    if "jpeg" in ct or "jpg" in ct:
        return "jpg"
    if "webp" in ct:
        return "webp"
    if "avif" in ct:
        return "avif"
    return "bin"


def http_get_bytes(url, referer):
    from urllib.request import Request, urlopen

    req = Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Referer": referer or url,
        },
    )
    with urlopen(req, timeout=45) as r:
        return r.read(), r.headers.get("Content-Type", "")


def _run(cmd):
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out = (p.stderr or b"").decode("utf-8", errors="replace")
    out += (p.stdout or b"").decode("utf-8", errors="replace")
    return p.returncode, out


def _available_encoders():
    enc = []
    if shutil.which("avifenc"):
        enc.append("avifenc")
    if shutil.which("ffmpeg"):
        rc, out = _run(["ffmpeg", "-hide_banner", "-encoders"])
        if "libsvtav1" in out:
            enc.append("ffmpeg-svtav1")
        elif "libaom-av1" in out:
            enc.append("ffmpeg-aomav1")
    if sys.platform == "darwin" and shutil.which("sips"):
        enc.append("sips")  # macOS 系统自带，仅作为候选之一
    if shutil.which("magick"):
        enc.append("magick")
    return enc


def convert_to_avif(src_path, dst_path, encoder="auto", quality=None):
    """把 src 转成 AVIF 存到 dst；成功返回所用 encoder 名，失败抛 RuntimeError。"""
    avail = _available_encoders()
    if not avail:
        raise RuntimeError(
            "没有可用的 AVIF 编码器。请安装 avifenc(libavif) / ffmpeg(带 libsvtav1 或 libaom-av1) / "
            "ImageMagick(带 AVIF) 之一；macOS 上系统自带的 sips 也会被自动识别。"
        )
    order = avail if encoder in (None, "auto") else ([encoder] if encoder in avail else [])
    if not order:
        raise RuntimeError(f"指定的编码器 {encoder!r} 不可用；可用：{avail}")
    # sips / ffmpeg 的默认质量（0-100 / CRF 越小越好）
    errs = []
    for e in order:
        if os.path.exists(dst_path):
            os.remove(dst_path)
        if e == "avifenc":
            q = str(quality if quality is not None else 60)
            cmd = ["avifenc", "-q", q, "-s", "6", src_path, dst_path]
        elif e == "ffmpeg-svtav1":
            crf = str(quality if quality is not None else 32)
            cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", src_path, "-frames:v", "1",
                   "-c:v", "libsvtav1", "-crf", crf, "-preset", "6", "-f", "avif", dst_path]
        elif e == "ffmpeg-aomav1":
            crf = str(quality if quality is not None else 32)
            cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", src_path, "-frames:v", "1",
                   "-c:v", "libaom-av1", "-still_picture", "1", "-crf", crf, "-b:v", "0",
                   "-f", "avif", dst_path]
        elif e == "sips":
            q = str(quality if quality is not None else 60)
            cmd = ["sips", "-s", "format", "avif", "-s", "formatOptions", q, src_path, "--out", dst_path]
        else:  # magick
            q = str(quality if quality is not None else 60)
            cmd = ["magick", src_path, "-quality", q, dst_path]
        rc, err = _run(cmd)
        if rc == 0 and os.path.exists(dst_path) and os.path.getsize(dst_path) > 0:
            with open(dst_path, "rb") as f:
                head = f.read(16)
            if head[4:12] in (b"ftypavif", b"ftypavis"):
                if rc == 0:
                    return e
        errs.append(f"{e}: rc={rc} {err.strip()[:200]}")
    raise RuntimeError("AVIF 转换失败：" + " | ".join(errs))


def img_filename(url, idx, ext):
    path = urlsplit(url).path if not url.startswith("data:") else ""
    base = os.path.splitext(os.path.basename(path))[0]
    base = re.sub(r"[^A-Za-z0-9\u4e00-\u9fff_-]+", "", base)
    if len(base) < 4 or len(base) > 48:
        base = hashlib.sha1(url.encode("utf-8")).hexdigest()[:10]
    return f"{idx:02d}-{base}.{ext}"


def resolve_repo_dir(args, need=True):
    """定位目标库的本地目录（库的 sqlite 文件和 assets/ 所在目录）。

    不猜默认位置（不同平台、不同安装方式下 Orca Note 的数据目录不一样），只用显式来源，按顺序：
    1. --repo-dir
    2. 环境变量 ORCA_REPO_DIR（直接指向目标库目录）
    3. 环境变量 ORCA_REPOS_DIR（指向存放各库目录的父目录，再拼上 --repo 的 repoId）
    """
    repo_dir = getattr(args, "repo_dir", None) or os.environ.get("ORCA_REPO_DIR")
    repo = getattr(args, "repo", None)
    if not repo_dir and repo:
        repos_parent = os.environ.get("ORCA_REPOS_DIR")
        if repos_parent:
            cand = Path(repos_parent) / repo
            if cand.is_dir():
                repo_dir = str(cand)
    if need and (not repo_dir or not Path(repo_dir).is_dir()):
        die(
            "找不到目标库的本地目录（库数据库和 assets/ 所在目录）。请用 --repo-dir 指定，"
            "或设置环境变量 ORCA_REPO_DIR；也可以设 ORCA_REPOS_DIR 指向存放各库目录的父目录（配合 --repo）。"
        )
    return Path(repo_dir) if repo_dir else None


def store_image(src, idx, folder_path, folder, tmpdir, page_url, encoder, quality):
    """下载一张图并转 AVIF 存进 assets 文件夹；返回统计条目（含 local / file / before / after 等）。"""
    entry = {"index": idx, "src": (src or "")[:200], "status": "ok"}
    try:
        if src.startswith("data:"):
            header, b64 = src.split(",", 1)
            data = base64.b64decode(b64)
            ctype = header[5:].split(";")[0]
        else:
            data, ctype = http_get_bytes(src, page_url)
        ext = sniff_image_ext(data, ctype)
        entry["before"] = len(data)
        entry["format_before"] = ext
        if ext == "svg":
            entry["status"] = "skipped_svg"
            entry["local"] = None
            return entry
        fname = img_filename(src, idx, "avif")
        dst = folder_path / fname
        if ext == "avif":
            if not dst.exists() or dst.stat().st_size == 0:
                dst.write_bytes(data)
            entry["encoder"] = "none(already avif)"
        else:
            if dst.exists() and dst.stat().st_size > 0:
                entry["encoder"] = "reused"
            else:
                tmp_in = os.path.join(tmpdir, f"in{idx}.{ext}")
                with open(tmp_in, "wb") as f:
                    f.write(data)
                entry["encoder"] = convert_to_avif(tmp_in, str(dst), encoder, quality)
        entry["after"] = dst.stat().st_size
        entry["file"] = fname
        entry["local"] = f"./{folder}/{fname}"
    except Exception as e:  # noqa: BLE001
        entry["status"] = "failed"
        entry["error"] = str(e)[:300]
        entry["local"] = None
    return entry


def cmd_assets(args):
    with open(args.article, "r", encoding="utf-8") as f:
        art = json.load(f)
    title = art.get("title") or "clip"
    stamp = args.date or time.strftime("%Y%m%d%H")
    if not re.fullmatch(r"\d{10}", stamp):
        die("--date 需要 YYYYMMDDHH 格式（10 位数字），例如 2026010114")
    repo_dir = resolve_repo_dir(args)
    assets_dir = repo_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    folder = f"{sanitize_title_for_path(title)}_{stamp}"
    folder_path = assets_dir / folder
    folder_path.mkdir(parents=True, exist_ok=True)

    stats = []
    cover = None
    cover_entry = None
    idx = 0
    tmpdir = tempfile.mkdtemp(prefix="clip-assets-")
    try:
        for block in art.get("content", []):
            if block.get("type") != "image":
                continue
            idx += 1
            entry = store_image(block.get("src") or "", idx, folder_path, folder, tmpdir, art.get("url"), args.encoder, args.quality)
            entry = {"index": idx, **{k: v for k, v in entry.items() if k != "index"}}
            stats.append(entry)
            block["local"] = entry.get("local")

        # 封面：优先网页自带的 og:image / twitter:image；否则取正文第一张已落盘的图；
        # 网页完全没有图片资源时封面留空（None），不报错。封面图同样转 AVIF 存进该篇 assets 目录。
        cover_src = (art.get("image") or "").strip()
        if cover_src:
            for block in art.get("content", []):
                if block.get("type") == "image" and (block.get("src") or "") == cover_src and block.get("local"):
                    cover = block["local"]  # 与正文某张图同 URL，直接复用它
                    break
            if cover is None:
                cover_entry = store_image(cover_src, 0, folder_path, folder, tmpdir, art.get("url"), args.encoder, args.quality)
                if cover_entry.get("status") == "ok":
                    cover = cover_entry["local"]
        if cover is None:
            for block in art.get("content", []):
                if block.get("type") == "image" and block.get("local"):
                    cover = block["local"]
                    break
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    art["assetsFolder"] = folder
    art["assetsDir"] = str(folder_path)
    art["clippedAt"] = stamp
    art["images"] = stats
    art["cover"] = cover  # None 表示网页没有图片资源 → 封面属性留空

    out_path = args.out or str(Path(args.article).with_suffix(".final.json"))
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(art, f, ensure_ascii=False, indent=1)

    md_path = args.md or str(Path(out_path).with_suffix(".md"))
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(render_article_md(art))

    ok = [s for s in stats if s.get("status") == "ok"]
    failed = [s for s in stats if s.get("status") == "failed"]
    # og:image 下载/转换失败时如有正文第一张图做兜底，则不算失败（只在 coverEntry 里留痕）
    cover_failed = bool(cover_entry and cover_entry.get("status") == "failed" and not cover)
    print(json.dumps(
        {
            "success": not failed and not cover_failed,
            "article": out_path,
            "markdown": md_path,
            "assetsDir": str(folder_path),
            "folder": folder,
            "imagesTotal": len(stats),
            "imagesOk": len(ok),
            "imagesFailed": len(failed),
            "bytesBefore": sum(s.get("before", 0) for s in stats),
            "bytesAfter": sum(s.get("after", 0) for s in stats),
            "cover": cover,
            "coverEntry": cover_entry,
            "images": stats,
        },
        ensure_ascii=False,
        indent=1,
    ))
    if failed or cover_failed:
        sys.exit(3)


def md_escape_text(s):
    return s


def render_article_md(art):
    lines = []
    title = art.get("title") or ""
    lines.append(f"# {title}")
    lines.append("")
    lines.append(f"- 来源：{art.get('url','')}")
    if art.get("site"):
        lines.append(f"- 站点：{art['site']}")
    if art.get("description"):
        lines.append(f"- 简介：{art['description']}")
    lines.append(f"- 本地资源目录：assets/{art.get('assetsFolder','')}/")
    lines.append("")
    for b in art.get("content", []):
        t = b.get("type")
        if t == "heading":
            lvl = max(2, min(4, int(b.get("level") or 2)))
            lines.append("#" * lvl + " " + (b.get("text") or "").strip())
            lines.append("")
        elif t == "paragraph":
            lines.append((b.get("text") or "").strip())
            lines.append("")
        elif t == "list":
            for i, it in enumerate(b.get("items") or []):
                prefix = f"{i+1}. " if b.get("ordered") else "- "
                lines.append(prefix + it.replace("\n", " "))
            lines.append("")
        elif t == "quote":
            for ln in (b.get("text") or "").split("\n"):
                lines.append("> " + ln)
            lines.append("")
        elif t == "code":
            lines.append("```")
            lines.append(b.get("text") or "")
            lines.append("```")
            lines.append("")
        elif t == "image":
            src = b.get("local") or b.get("src") or ""
            lines.append(f"![{(b.get('alt') or '').replace(']', '')}]({src})")
            lines.append("")
        elif t == "video":
            src = _normalize_video_url(b.get("src") or "")
            # Orca Note 的 `![video](url)` 会落成视频块（type=video，_repr={type:"video",src,cap}），
            # 视频不下载，只插链接形式的视频块
            lines.append(f"![video]({src})")
            lines.append("")
        elif t == "table":
            for row in b.get("rows") or []:
                lines.append(row)
            lines.append("")
        elif t == "hr":
            lines.append("")
            lines.append("---")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# ======================= orcanote helpers =======================

def orcanote_bin():
    return os.environ.get("ORCANOTE_BIN") or shutil.which("orcanote") or "orcanote"


def run_orcanote(tool, repo, payload=None, repo_optional=False):
    cmd = [orcanote_bin(), tool, "--json"]
    if repo and not repo_optional:
        cmd += ["--repo", repo]
    if payload is not None:
        cmd += ["--input", json.dumps(payload, ensure_ascii=False)]
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out = p.stdout.decode("utf-8", errors="replace").strip()
    err = p.stderr.decode("utf-8", errors="replace").strip()
    try:
        data = json.loads(out)
    except Exception:
        raise RuntimeError(f"orcanote {tool} 返回无法解析：rc={p.returncode} stdout={out[:400]} stderr={err[:400]}")
    if p.returncode != 0 or data.get("success") is False:
        raise RuntimeError(f"orcanote {tool} 失败：{json.dumps(data, ensure_ascii=False)[:600]}")
    return data


def get_all_tags_and_pages(repo):
    tags, pages = [], []
    page = 1
    while True:
        d = run_orcanote("get_tags_and_pages", repo, {"pageNum": page, "pageSize": 200})
        t = d.get("tags") or {}
        p = d.get("pages") or {}
        tags.extend(t.get("items") or [])
        pages.extend(p.get("items") or [])
        total_pages = max(t.get("totalPages") or 1, p.get("totalPages") or 1)
        if page >= total_pages:
            break
        page += 1
        if page > 20:
            break
    return tags, pages


def md_escape_heading(s):
    return re.sub(r"([\\`*_\[\]<>#])", r"\\\1", s)


# ======================= publish =======================

def resolve_category(repo, value):
    """value → (blockId, kind, name)。数字直接当块 ID；否则在标签/页面里按名字精确匹配。"""
    if re.fullmatch(r"\d+", str(value).strip()):
        return int(value), "blockId", str(value)
    name = str(value).strip()
    tags, pages = get_all_tags_and_pages(repo)
    for t in tags:
        if t.get("name") == name:
            return int(t["id"]), "tag", name
    for p in pages:
        if p.get("name") == name:
            return int(p["id"]), "page", name
    names = sorted({t.get("name") for t in tags if t.get("name")})
    die(
        f"在库 {repo} 里找不到名为「{name}」的标签或页面作为「分类」的块引用。"
        f"请从已有标签/页面里选一个，或直接传块 ID（数字）。现有标签：{', '.join(names[:60])}",
        code=4,
    )


def get_journal(repo, date_str=None):
    payload = None
    if date_str:
        try:
            dt = datetime.strptime(date_str, "%Y-%m-%d")
        except ValueError:
            die("--date 需要 YYYY-MM-DD 格式")
        ts = int(time.mktime(dt.timetuple()))
        payload = {"date": ts}
    d = run_orcanote("get_journal", repo, payload)
    return int(d["blockId"]), d.get("date")


def read_blocks(repo, ids, include_content=False):
    """批量读块（core.ai.getBlocks），返回 {id: block}。"""
    res = {}
    ids = [int(i) for i in ids]
    for i in range(0, len(ids), 40):
        chunk = ids[i : i + 40]
        args = [chunk, {"includeContent": True}] if include_content else [chunk]
        d = run_orcanote("invoke_commands", repo, {"commands": [{"id": "core.ai.getBlocks", "args": args}]})
        ret = d["results"][0].get("ret") or {}
        for b in ret.get("blocks") or []:
            res[int(b["id"])] = b
    return res


def flatten_text_blocks(repo, block_id):
    d = run_orcanote("get_blocks_text", repo, {"blockIds": [int(block_id)]})
    res = d.get("results") or []
    if not res:
        return []
    return res[0].get("blocks") or []


def find_existing_clip(repo, journal_id, title, title_level):
    d = run_orcanote("invoke_commands", repo, {"commands": [{"id": "core.ai.getBlocks", "args": [[int(journal_id)]]}]})
    root = ((d["results"][0].get("ret") or {}).get("blocks") or [{}])[0]
    child_ids = [c for c in (root.get("children") or [])]
    if not child_ids:
        return None
    blocks = read_blocks(repo, child_ids, include_content=True)
    for cid in child_ids:
        b = blocks.get(int(cid)) or {}
        rep = (b.get("properties") or {}).get("_repr") or {}
        # getBlocks 的 text 会把块内容和标签属性摘要拼在一起（可能没有分隔符），
        # 所以用 content 里的真实块内容比较，而不是 text
        content_text = "".join(str(c.get("v", "")) for c in (b.get("content") or []) if c.get("t") == "t").strip()
        if b.get("type") == "heading" and rep.get("level") == title_level and content_text == title:
            if TAG_NAME in (b.get("tags") or []):
                return int(cid)
    return None


def ensure_tag_definitions(repo, tag_id):
    """把「剪藏」标签的 4 个属性定义规范化到期望类型（幂等，用于兼容旧库/旧类型）。

    背景：MCP 的 `create_tags` 对**已存在**的属性只会跳过、不会改类型（Orca 的 createTag 实现如此），
    而「链接类型」在 Orca 内部是 `PropType.Text(1)` + `typeArgs.subType="link"`（不是独立 PropType）。
    Orca UI 里改属性类型走的是 `core.editor.setProperties`（重写该属性定义行），这里用同一条命令。
    """
    run_orcanote(
        "invoke_commands",
        repo,
        {"commands": [{"id": "core.editor.setProperties", "args": [[int(tag_id)], TAG_PROP_DEFS]}]},
    )


def cmd_publish(args):
    repo = args.repo
    if not repo:
        die("缺少 --repo <笔记库 repoId>。若用户未指定笔记库，先向用户确认，不要猜。")
    with open(args.article, "r", encoding="utf-8") as f:
        art = json.load(f)
    title = (args.title or art.get("title") or "").strip()
    url = args.url or art.get("url") or ""
    if not title:
        die("没有文章标题（article.json 的 title 为空）")
    if not url:
        die("没有文章网址（article.json 的 url 为空，可用 --url 指定）")
    summary = Path(args.summary).read_text(encoding="utf-8")
    if not summary.strip():
        die("摘要文件为空")
    title_level = int(args.title_level)
    if title_level not in (1, 2, 3, 4):
        die("--title-level 只能是 1-4")
    # 摘要里的标题必须比文章标题块更深，否则会把文章结构打散
    for ln in summary.splitlines():
        m = re.match(r"^(#{1,6})\s", ln)
        if m and len(m.group(1)) <= title_level:
            die(f"摘要里有 {len(m.group(1))} 级标题（≤ 文章标题的 {title_level} 级）：{ln[:60]!r}。请把摘要标题都降到 {title_level+1} 级及以下（最多 4 级）。", code=5)
    keywords = (args.keywords or "").strip()
    if keywords:
        kws = [k.strip() for k in re.split(r"[,，]", keywords) if k.strip()]
        if not 1 <= len(kws) <= 5:
            log(f"[warn] 关键词数量为 {len(kws)}，规范是 1~5 个（逗号分隔）")
        keywords = ",".join(kws)

    pre_warn = []
    # 正文里的 `#词`（非行首、未转义）会被 Orca 解析为标签并自动新建别名块，污染库
    in_code_fence = False
    for ln in summary.splitlines():
        if ln.strip().startswith("```"):
            in_code_fence = not in_code_fence
            continue
        if in_code_fence:
            continue
        plain = re.sub(r"`[^`]*`", "", ln)  # 行内代码里的 # 不会被解析成标签
        for m in re.finditer(r"(?<!\\)#([^\s#]+)", plain):
            if m.start() == 0 and re.match(r"^#{1,6}\s", ln):
                continue  # 行首的 # 是标题
            pre_warn.append(f"摘要里有未转义的 {m.group(0)[:40]!r}：Orca 会把 #词 当标签解析并自动建别名块，请改成行内代码 `#词` 或全角 ＃（实测 \\# 转义会把 # 吃掉）")

    # 1. 确保标签存在且有 4 个属性（create_tags 对已存在标签是合并属性），再规范化属性定义类型
    tag_res = run_orcanote("create_tags", repo, {"tags": [{"name": TAG_NAME, "properties": [{"name": k, "type": v} for k, v in TAG_PROPS.items()]}]})
    tag_id = None
    for item in tag_res.get("result") or []:
        if item.get("name") == TAG_NAME:
            tag_id = item.get("id")
    if tag_id is None:
        for t in get_all_tags_and_pages(repo)[0]:
            if t.get("name") == TAG_NAME:
                tag_id = t.get("id")
                break
    if tag_id is not None:
        ensure_tag_definitions(repo, tag_id)

    # 2. 分类 → 块引用（必须是库里已有的标签或页面，或用数字块 ID）
    cat_id, cat_kind, cat_name = resolve_category(repo, args.category)

    # 3. 今日日记（或指定日期）
    journal_id, journal_date = get_journal(repo, args.date)

    # 4. 重复检查
    existing = find_existing_clip(repo, journal_id, title, title_level)
    if existing:
        print(json.dumps({"success": True, "already_clipped": True, "blockId": existing, "journalId": journal_id,
                          "journalDate": journal_date, "note": "今日日记里已有同标题的剪藏块，未重复写入。"}, ensure_ascii=False))
        return

    # 5. 插入文章标题块
    heading_md = "#" * title_level + " " + md_escape_heading(title)
    r = run_orcanote("insert_markdown", repo, {"refBlockId": journal_id, "position": args.position, "text": heading_md})
    heading_id = int(r["blockId"])
    hb = read_blocks(repo, [heading_id]).get(heading_id) or {}
    rep = (hb.get("properties") or {}).get("_repr") or {}
    if hb.get("type") != "heading" or rep.get("level") != title_level:
        die(f"标题块创建结果不对：{json.dumps(hb, ensure_ascii=False)[:300]}，已插入块 {heading_id}，请人工检查。", code=3)
    heading_text = (hb.get("text") or "").strip()
    warn = list(pre_warn)
    if heading_text != title:
        warn.append(f"标题回读文本与原标题不完全一致：{heading_text!r}")

    # 6. 在标题块下插入摘要正文
    body_md = "\n\n" + summary.lstrip("\n")
    r2 = run_orcanote("insert_markdown", repo, {"refBlockId": heading_id, "position": "lastChild", "text": body_md})
    inserted = r2.get("insertedCount")

    # 7. 给标题块打「剪藏」标签 + 4 个属性
    clip_ts = int(args.clip_time) if args.clip_time else int(time.time())
    props = {
        "分类": [cat_id],
        "网址": url,
        "剪藏时间": clip_ts,
        "关键词": keywords,
    }
    cover = art.get("cover") or None  # assets 阶段选好的封面（相对 assets 的 ./...avif）；网页无图则为 None
    if cover:
        props["封面"] = cover
    run_orcanote("insert_tags", repo, {"blockIds": [heading_id], "tags": [{"name": TAG_NAME, "props": props}]})

    # 8. 读回自检
    expected_videos = [_normalize_video_url(b.get("src") or "") for b in art.get("content", []) if b.get("type") == "video" and b.get("src")]
    report = verify_clip(repo, heading_id, repo_dir=resolve_repo_dir(args, need=False), expect_title=title, expect_videos=expected_videos,
                         expect_cover=cover if "cover" in art else None, cover_known="cover" in art)
    report["journalId"] = journal_id
    report["journalDate"] = journal_date
    report["title"] = title
    report["insertedBodyBlocks"] = inserted
    report["category"] = {"requested": args.category, "blockId": cat_id, "kind": cat_kind, "name": cat_name}
    report["warnings"] = warn + report.get("warnings", [])
    out_json = dict(report)
    out_json["success"] = not report.get("issues")
    print(json.dumps(out_json, ensure_ascii=False, indent=1))
    if report.get("issues"):
        sys.exit(3)


def verify_clip(repo, block_id, repo_dir=None, expect_title=None, expect_videos=None, expect_cover=None, cover_known=False):
    issues, warnings = [], []
    blocks = read_blocks(repo, [block_id], include_content=True)
    b = blocks.get(int(block_id)) or {}
    if not b:
        return {"blockId": block_id, "issues": [f"读不到块 {block_id}"]}
    rep = (b.get("properties") or {}).get("_repr") or {}
    text = b.get("text") or ""
    # getBlocks 的 text = 块内容 + 标签属性摘要（拼在一起）；content 才是真正的块内容
    content_text = "".join(str(c.get("v", "")) for c in (b.get("content") or []) if c.get("t") == "t").strip()
    if not content_text:
        content_text = text
    tags = b.get("tags") or []
    parsed_props = {}
    for pname in TAG_PROPS:
        # text 里标题和第一个属性名之间可能没有分隔符，所以按已知属性名逐个找
        m = re.search(re.escape(pname) + r": ([^;]+);", text)
        if m:
            parsed_props[pname] = m.group(1).strip()

    if b.get("type") != "heading":
        issues.append(f"块类型不是 heading：{b.get('type')}")
    if TAG_NAME not in tags:
        issues.append(f"块上没有「{TAG_NAME}」标签，tags={tags}")
    if expect_title is not None and content_text != expect_title:
        issues.append(f"标题块内容与原标题不一致：{content_text[:80]!r}")
    if "#" + TAG_NAME in content_text:
        warnings.append(f"标题文本里残留了字面量 #{TAG_NAME}（标签应以 insert_tags 方式挂上）")
    for pname in TAG_PROPS:
        if pname == "封面":
            continue  # 封面允许为空（网页没有任何图片资源时就不设，这是约定行为）
        if pname not in parsed_props or parsed_props[pname] in ("", "[]"):
            issues.append(f"标签属性「{pname}」缺失或为空")

    # 标签属性定义（类型）：MCP get_tags_and_pages 只能区分 BlockRefs/DateTime/Text 等
    # （链接类型是 Text + subType "link"，在该读接口下只显示为 Text）
    tag_definition = None
    try:
        tag_list, _ = get_all_tags_and_pages(repo)
        for t in tag_list:
            if t.get("name") == TAG_NAME:
                tag_definition = {"id": t.get("id"), "properties": t.get("properties")}
                break
    except Exception:
        pass
    if tag_definition:
        prop_types = {p.get("name"): p.get("type") for p in (tag_definition.get("properties") or [])}
        for pname, want in (("分类", "BlockRefs"), ("剪藏时间", "DateTime"), ("网址", "Text"), ("关键词", "Text"), ("封面", "Text")):
            got = prop_types.get(pname)
            if got != want:
                issues.append(f"标签属性「{pname}」定义类型为 {got}，期望 {want}")

    # 封面：值为相对 assets 的 ./<文件夹>/<文件>.avif（图片属性在 Orca 里是 Text + subType "image"）
    cover_val = parsed_props.get("封面")
    if cover_val:
        if not cover_val.startswith("./") or not cover_val.lower().endswith(".avif"):
            issues.append(f"封面属性值不是 ./ 开头的 AVIF 相对路径：{cover_val!r}")
        elif repo_dir:
            cp = Path(repo_dir) / "assets" / cover_val[2:]
            if not cp.exists():
                issues.append(f"封面的文件不存在：{cp}")
    if cover_known:
        if expect_cover and cover_val != expect_cover:
            issues.append(f"封面属性值 {cover_val!r} 与期望 {expect_cover!r} 不一致")
        if not expect_cover and cover_val:
            issues.append(f"网页无图片资源，封面属性应为空，但读到了 {cover_val!r}")

    # 用扁平文本拿到全部后代 id，再用 getBlocks 读真实块类型/_repr（扁平文本对刚插入的块可能不带 type）
    flat = flatten_text_blocks(repo, block_id)
    desc_ids = [fb.get("id") for fb in flat if fb.get("id") and int(fb["id"]) != int(block_id)]
    desc = read_blocks(repo, desc_ids, include_content=True)
    images = []
    videos = []
    plain_video_links = []
    leftovers = []
    for fb in flat:
        ft = fb.get("text") or ""
        fid = fb.get("id")
        db = desc.get(int(fid)) if fid is not None else None
        drep = ((db or {}).get("properties") or {}).get("_repr") or {}
        is_img = (db or {}).get("type") == "image" or drep.get("type") == "image" or ft.startswith("image: ")
        is_vid = (db or {}).get("type") == "video" or drep.get("type") == "video"
        if is_img:
            src = drep.get("src") or ""
            if not src:
                m = re.search(r"image: (.*?);", ft)
                src = m.group(1).strip() if m else ""
            images.append({"src": src, "blockId": fid})
            if src and not src.lower().endswith(".avif"):
                issues.append(f"图片块不是 AVIF：{src}")
            if src and not src.startswith("./"):
                issues.append(f"图片块没有指向库内 assets（应为 ./ 开头）：{src}")
        elif is_vid:
            src = drep.get("src") or ""
            videos.append({"src": src, "blockId": fid, "cap": drep.get("cap")})
            if not re.match(r"^https?://", src or ""):
                issues.append(f"视频块的 src 不是 http(s) 链接：{src!r}")
        else:
            # 普通文本块里的链接：若指向本应成视频块的地址，说明写法降级成了普通链接块
            for c in (db or {}).get("content") or []:
                if c.get("t") == "l" and c.get("l"):
                    plain_video_links.append({"url": c.get("l"), "blockId": fid})
        if ft:
            for marker in ("**", "=="):
                if marker in ft:
                    leftovers.append(f"{fid}: {marker} 残留")
            if "![video](" in ft or "[视频链接](" in ft:
                issues.append(f"块 {fid} 里残留了未解析的 markdown 视频标记：{ft[:60]!r}")
    if leftovers:
        warnings.extend(leftovers[:8])
    if expect_videos is not None:
        got = {v["src"] for v in videos}
        for u in expect_videos:
            if u not in got:
                bad = [p for p in plain_video_links if p["url"] == u]
                if bad:
                    issues.append(f"视频 {u} 是普通链接块，不是视频块（block {bad[0]['blockId']}）")
                else:
                    issues.append(f"缺少视频块：{u}")

    # 检查 assets 文件是否存在
    missing = []
    if repo_dir:
        for im in images:
            src = im["src"]
            if src.startswith("./"):
                p = Path(repo_dir) / "assets" / src[2:]
                im["exists"] = p.exists()
                im["bytes"] = p.stat().st_size if p.exists() else 0
                if not p.exists():
                    missing.append(str(p))
    if missing:
        issues.append(f"图片引用的本地文件不存在：{missing[:5]}")

    children = b.get("children") or []
    if not children:
        issues.append("标题块下没有任何子块（正文没插进去？）")

    return {
        "blockId": int(block_id),
        "blockType": b.get("type"),
        "repr": rep,
        "headingText": content_text,
        "tags": tags,
        "props": parsed_props,
        "tagDefinition": tag_definition,
        "childrenCount": len(children),
        "childrenIds": children[:50],
        "descendantBlocks": len(flat),
        "cover": cover_val,
        "images": images,
        "videos": videos,
        "issues": issues,
        "warnings": warnings,
    }


def cmd_verify(args):
    repo_dir = resolve_repo_dir(args, need=False)
    cover_known = args.expect_cover is not None
    report = verify_clip(args.repo, int(args.block_id), repo_dir=repo_dir, expect_title=args.expect_title,
                         expect_cover=args.expect_cover or None, cover_known=cover_known)
    report["success"] = not report.get("issues")
    print(json.dumps(report, ensure_ascii=False, indent=1))
    if report.get("issues"):
        sys.exit(3)


# ======================= CLI =======================

def main():
    ap = argparse.ArgumentParser(description="网页剪藏到 Orca Note：extract / assets / publish / verify")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("extract", help="HTML 或浏览器 JSON → article.json")
    p.add_argument("--html", help="保存的页面 HTML 文件（静态提取）")
    p.add_argument("--json", help="浏览器里运行 extract_in_page.js 得到的 JSON 文件（动态页面推荐）")
    p.add_argument("--url", help="页面网址")
    p.add_argument("--out", required=True, help="输出 article.json 路径")
    p.add_argument("--selector", help="主内容容器的 CSS 选择器（可选，自动探测失败时用）")
    p.add_argument("--title", help="手动指定文章标题（可选）")
    p.add_argument("--encoding", help="HTML 编码（默认 utf-8 自动替换）")
    p.set_defaults(func=cmd_extract)

    p = sub.add_parser("assets", help="下载图片 → AVIF → 写入 assets 目录 → 重写路径并产出 article.md")
    p.add_argument("--article", required=True, help="article.json")
    p.add_argument("--repo-dir", help="目标库本地目录（库数据库与 assets/ 所在目录）；不传则用 $ORCA_REPO_DIR，或用 $ORCA_REPOS_DIR + --repo")
    p.add_argument("--repo", help="目标库 repoId（配合 $ORCA_REPOS_DIR 定位库目录时用）")
    p.add_argument("--date", help="标题文件夹时间戳 YYYYMMDDHH（默认当前本地时间）")
    p.add_argument("--encoder", default="auto", help="auto|avifenc|ffmpeg-svtav1|ffmpeg-aomav1|sips|magick")
    p.add_argument("--quality", type=int, help="编码质量（默认：avifenc 60 / ffmpeg crf 32 / sips 60）")
    p.add_argument("--out", help="输出 article.final.json（默认与 --article 同目录）")
    p.add_argument("--md", help="输出 article.md（默认与 --out 同目录）")
    p.set_defaults(func=cmd_assets)

    p = sub.add_parser("publish", help="写入今日日记并打标签、填属性、读回自检")
    p.add_argument("--repo", required=True, help="目标库 repoId（必填）")
    p.add_argument("--repo-dir", help="目标库本地目录（可选：用于检查图片/视频资源文件是否落盘）；默认 $ORCA_REPO_DIR / $ORCA_REPOS_DIR+--repo")
    p.add_argument("--article", required=True, help="article.json / article.final.json")
    p.add_argument("--summary", required=True, help="摘要 Markdown 文件（标题层级须深于 title-level）")
    p.add_argument("--category", required=True, help="「分类」块引用：库里已有的标签名/页面名，或块 ID")
    p.add_argument("--keywords", help="关键词，1~5 个，逗号分隔")
    p.add_argument("--title-level", type=int, default=DEFAULT_TITLE_LEVEL, help="文章标题块层级（默认 2）")
    p.add_argument("--position", default="lastChild", choices=["lastChild", "firstChild", "before", "after"], help="标题块插到日记的哪个位置（默认 lastChild）")
    p.add_argument("--date", help="目标日记日期 YYYY-MM-DD（默认今天）")
    p.add_argument("--clip-time", help="剪藏时间 Unix 秒（默认当前时间）")
    p.add_argument("--url", help="覆盖 article.json 里的网址")
    p.add_argument("--title", help="覆盖 article.json 里的标题")
    p.set_defaults(func=cmd_publish)

    p = sub.add_parser("verify", help="读回检查一个剪藏标题块")
    p.add_argument("--repo", required=True)
    p.add_argument("--block-id", required=True, type=int)
    p.add_argument("--repo-dir", help="目标库本地目录（可选：检查图片/视频资源文件是否存在）；默认 $ORCA_REPO_DIR / $ORCA_REPOS_DIR+--repo")
    p.add_argument("--expect-title", help="期望的标题文本")
    p.add_argument("--expect-cover", help="期望的封面属性值（如 ./<文件夹>/<文件>.avif）；传空串表示期望无封面")
    p.set_defaults(func=cmd_verify)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
