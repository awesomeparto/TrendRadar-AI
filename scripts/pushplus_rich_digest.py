# coding=utf-8
"""
全球一手 AI 资讯 · 免梯中文全文图文阅读站 + 微信页内可展开双模推送引擎 (0 成本)

彻底解决微信内「点不开内容 / 外链白屏打不开」三大问题：
1. 【核心速览可点开】：每条速览均采用原生 HTML5 <details><summary> 手风琴交互，在微信内点击即刻 0 毫秒展开配图 + 深度摘要 + 全文直达按钮。
2. 【重点图文深读可点开】：自动抓取海外一手英文原站完整多段正文（最高 3000+ 字符）与多张原版架构图/配图，全部编译为中文全文并自动发布至专属免梯阅读站（awesomeparto.github.io，国内微信裸连 1 秒直开，无需梯子！）。点击标题、图片或按钮均直接打开免梯中文全文阅读页，不再跳往微信打不开的境外死链。
3. 【更多海外编译可点开】：底部快讯同样支持微信页内点击展开详情 + 一键打开免梯中文全文阅读页。
"""

from __future__ import annotations

import calendar
import concurrent.futures
import datetime
import html
import json
import os
import re
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

import feedparser
import requests

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from trendradar.core.frequency import load_frequency_words  # noqa: E402

DESKTOP_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

PAGES_BASE_URL = os.environ.get(
    "PAGES_BASE_URL", "https://awesomeparto.github.io/TrendRadar-AI"
).rstrip("/")

# 1. 海外一手 AI 核心源（高权重，占比 ~80%）
OVERSEAS_FIRST_HAND_FEEDS = [
    {
        "id": "openai",
        "name": "OpenAI Official",
        "url": "https://openai.com/news/rss.xml",
        "ai_dedicated": True,
        "base_weight": 125,
        "max_age_hours": 96,
    },
    {
        "id": "google-ai",
        "name": "Google AI Blog",
        "url": "https://blog.google/technology/ai/rss/",
        "ai_dedicated": True,
        "base_weight": 122,
        "max_age_hours": 96,
    },
    {
        "id": "huggingface",
        "name": "Hugging Face Blog",
        "url": "https://huggingface.co/blog/feed.xml",
        "ai_dedicated": True,
        "base_weight": 122,
        "max_age_hours": 96,
    },
    {
        "id": "marktechpost",
        "name": "MarkTechPost AI",
        "url": "https://www.marktechpost.com/feed/",
        "ai_dedicated": True,
        "base_weight": 118,
        "max_age_hours": 72,
    },
    {
        "id": "techcrunch-ai",
        "name": "TechCrunch AI",
        "url": "https://techcrunch.com/category/artificial-intelligence/feed/",
        "ai_dedicated": True,
        "base_weight": 116,
        "max_age_hours": 72,
    },
    {
        "id": "verge-ai",
        "name": "The Verge AI",
        "url": "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml",
        "ai_dedicated": True,
        "base_weight": 115,
        "max_age_hours": 72,
    },
    {
        "id": "mit-tr-ai",
        "name": "MIT Tech Review AI",
        "url": "https://www.technologyreview.com/topic/artificial-intelligence/feed",
        "ai_dedicated": True,
        "base_weight": 114,
        "max_age_hours": 96,
    },
    {
        "id": "venturebeat-ai",
        "name": "VentureBeat AI",
        "url": "https://venturebeat.com/category/ai/feed/",
        "ai_dedicated": True,
        "base_weight": 112,
        "max_age_hours": 72,
    },
    {
        "id": "simon-willison",
        "name": "Simon Willison",
        "url": "https://simonwillison.net/atom/everything/",
        "ai_dedicated": False,
        "base_weight": 115,
        "max_age_hours": 72,
    },
    {
        "id": "hn-frontpage",
        "name": "Hacker News",
        "url": "https://hnrss.org/frontpage",
        "ai_dedicated": False,
        "base_weight": 114,
        "max_age_hours": 48,
    },
    {
        "id": "arstechnica",
        "name": "Ars Technica",
        "url": "https://feeds.arstechnica.com/arstechnica/index",
        "ai_dedicated": False,
        "base_weight": 108,
        "max_age_hours": 72,
    },
]

# 2. 国内辅助资讯源（低权重，仅挑 2~3 条重磅作补充）
DOMESTIC_RSS_FEEDS = [
    {"id": "ithome", "name": "IT之家", "url": "https://www.ithome.com/rss/", "base_weight": 72},
    {"id": "oschina", "name": "开源中国", "url": "https://www.oschina.net/news/rss", "base_weight": 70},
    {"id": "ifanr", "name": "爱范儿", "url": "https://www.ifanr.com/feed", "base_weight": 68},
]

DOMESTIC_HOTLISTS = [
    ("wallstreetcn-hot", "华尔街见闻", 74),
    ("cls-hot", "财联社", 73),
    ("zhihu", "知乎热榜", 70),
]

DOMESTIC_IMG_DOMAINS = (
    "ithome.com",
    "ifanr.com",
    "tmtpost.com",
    "huxiucdn.com",
    "awtmt.com",
    "thepaper.cn",
    "hdslb.com",
    "zhimg.com",
    "bdimg.com",
    "sinaimg.cn",
    "oschina.net",
    "sspai.com",
)

BAD_IMAGE_PATTERNS = (
    "avatar",
    "logo",
    "icon",
    "favicon",
    "emoji",
    "qrcode",
    "wx_qrcode",
    "erweima",
    "ad_",
    "ads/",
    "banner_ad",
    "1x1",
    "pixel",
    "spacer",
    "svg+xml",
    ".svg",
    "gravatar.com",
    "activity-plat/static",
    "common-images/",
    "s.weibo.com",
    "feeds.feedburner.com",
)

NOISE_PATTERNS = [
    r"欢迎关注[^。！？\n]{0,40}[。！？]?",
    r"微信号[:：][^\s。！？\n]+",
    r"本文来自[^。！？\n]{0,40}[。！？]?",
    r"广告声明[:：][^。！？\n]{0,80}[。！？]?",
    r"Comments\s*URL:\s*https?://\S+",
    r"Points:\s*\d+",
    r"#\s*Comments:\s*\d+",
    r"Article\s*URL:\s*https?://\S+",
    r"The post .*? appeared first on .*?\.",
    r"Continue reading on .*?$",
]


def has_cjk(text: str) -> bool:
    if not text:
        return False
    cjk_count = len(re.findall(r"[\u4e00-\u9fa5]", text))
    return cjk_count >= max(3, int(len(text) * 0.12))


def is_usable_image(img_url: str) -> bool:
    if not img_url or not img_url.startswith(("http://", "https://")):
        return False
    low = img_url.lower()
    return not any(bad in low for bad in BAD_IMAGE_PATTERNS)


def normalize_image_url(img_url: str, base_url: str = "") -> str:
    if not img_url:
        return ""
    img_url = html.unescape(img_url).strip()
    if img_url.startswith("//"):
        img_url = "https:" + img_url
    elif base_url and not img_url.startswith(("http://", "https://")):
        img_url = urljoin(base_url, img_url)
    return img_url


def to_wechat_safe_image(img_url: str) -> str:
    """将海外原版图片转为国内微信无梯子秒开的全球 CDN 镜像地址 (wsrv.nl)"""
    if not img_url:
        return ""
    host = (urlparse(img_url).hostname or "").lower()
    if any(host == d or host.endswith("." + d) for d in DOMESTIC_IMG_DOMAINS):
        return "https://" + img_url[7:] if img_url.startswith("http://") else img_url
    enc = urllib.parse.quote(img_url, safe="")
    return f"https://wsrv.nl/?url={enc}&w=760&q=82&output=jpg"


def extract_good_images(raw_html: str, base_url: str = "", max_imgs: int = 4) -> List[str]:
    if not raw_html:
        return []
    unesc = html.unescape(raw_html)
    candidates = re.findall(
        r"<img[^>]+?(?:data-original|data-src|src)=[\x22\x27]([^\x22\x27]+)[\x22\x27]",
        unesc,
        flags=re.I,
    )
    out: List[str] = []
    seen = set()
    for c in candidates:
        c_clean = c.strip().split(" ")[0]
        u = normalize_image_url(c_clean, base_url)
        if is_usable_image(u) and u not in seen:
            seen.add(u)
            out.append(u)
            if len(out) >= max_imgs:
                break
    return out


def extract_clean_paragraphs(raw_html_or_text: str, title: str = "", max_paras: int = 10, max_total_chars: int = 2800) -> List[str]:
    """将 HTML 清洗为独立的干净正文段落列表（保留完整文章结构供全文阅读站翻译展示）"""
    if not raw_html_or_text:
        return []
    text = html.unescape(raw_html_or_text)
    text = re.sub(r"<script[^>]*>.*?</script>", "", text, flags=re.I | re.S)
    text = re.sub(r"<style[^>]*>.*?</style>", "", text, flags=re.I | re.S)
    text = re.sub(r"<figcaption[^>]*>.*?</figcaption>", "", text, flags=re.I | re.S)
    text = re.sub(r"</(p|div|li|h\d|blockquote|section|tr)\s*>", "\n", text, flags=re.I)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)

    for pat in NOISE_PATTERNS:
        text = re.sub(pat, "", text, flags=re.I)

    paras: List[str] = []
    total_len = 0
    seen_p = set()
    for raw_ln in text.splitlines():
        ln = re.sub(r"\s+", " ", raw_ln).strip()
        if len(ln) < 25:
            continue
        low = ln.lower()
        if any(
            skip in low
            for skip in (
                "subscribe to our newsletter",
                "sign up for",
                "all rights reserved",
                "cookie policy",
                "privacy policy",
                "terms of service",
                "image credits:",
                "photo by ",
                "getty images",
                "题图来自",
                "图片来源",
                "ICP备",
                "版权所有",
            )
        ):
            continue
        if title and low == title.lower():
            continue
        sig = low[:50]
        if sig in seen_p:
            continue
        seen_p.add(sig)
        paras.append(ln)
        total_len += len(ln)
        if len(paras) >= max_paras or total_len >= max_total_chars:
            break
    return paras


def trim_chinese_digest(zh_text: str, max_chars: int = 230) -> str:
    zh_text = re.sub(r"\s+", " ", (zh_text or "")).strip()
    if len(zh_text) <= max_chars:
        return zh_text
    cut = zh_text[:max_chars]
    last_punc = max(cut.rfind("。"), cut.rfind("！"), cut.rfind("？"), cut.rfind("；"))
    if last_punc >= int(max_chars * 0.55):
        return cut[: last_punc + 1].strip()
    return cut.rstrip("，,、 ") + "……"


def translate_en_to_zh(text: str) -> str:
    """免费高精度英译中（支持最多 ~2800 字符长文分段翻译，保持段落换行结构）"""
    text = (text or "").strip()
    if not text or has_cjk(text):
        return text

    # 按 1300 字符分块（按段落边界切分），避免单次 GET URL 过长
    chunks: List[str] = []
    cur = []
    cur_len = 0
    for line in text.split("\n"):
        if cur_len + len(line) > 1250 and cur:
            chunks.append("\n".join(cur))
            cur = [line]
            cur_len = len(line)
        else:
            cur.append(line)
            cur_len += len(line) + 1
    if cur:
        chunks.append("\n".join(cur))

    translated_chunks: List[str] = []
    for chk in chunks[:3]:
        ok = False
        try:
            resp = requests.get(
                "https://translate.googleapis.com/translate_a/single",
                params={
                    "client": "gtx",
                    "sl": "auto",
                    "tl": "zh-CN",
                    "dt": "t",
                    "q": chk,
                },
                headers={"User-Agent": DESKTOP_UA},
                timeout=10,
            )
            if resp.status_code == 200:
                arr = resp.json()
                if isinstance(arr, list) and arr and isinstance(arr[0], list):
                    tr = "".join(seg[0] for seg in arr[0] if isinstance(seg, list) and seg and seg[0])
                    if tr.strip():
                        translated_chunks.append(tr.strip())
                        ok = True
        except Exception:
            pass
        if not ok:
            translated_chunks.append(chk)

    return "\n".join(translated_chunks).strip()


class KeywordMatcher:
    def __init__(self, freq_path: str):
        self.groups, self.filter_words, self.global_filters = load_frequency_words(freq_path)

    def _match_token(self, token: Dict, text_lower: str) -> bool:
        if token.get("is_regex") and token.get("pattern"):
            return bool(token["pattern"].search(text_lower))
        w = (token.get("word") or "").lower()
        return bool(w and w in text_lower)

    def classify(self, title: str, summary: str = "", allow_unmatched_ai_channel: bool = False) -> Optional[str]:
        if not title:
            return None
        title_lower = title.lower()
        combined_lower = f"{title}\n{summary[:160]}".lower()

        for gf in self.global_filters:
            if isinstance(gf, dict) and self._match_token(gf, combined_lower):
                return None
            if isinstance(gf, str) and gf.lower() in combined_lower:
                return None

        for check_text in (title_lower, combined_lower if allow_unmatched_ai_channel else ""):
            if not check_text:
                continue
            for grp in self.groups:
                required = grp.get("required", [])
                normal = grp.get("normal", [])
                if required and not all(self._match_token(r, check_text) for r in required):
                    continue
                if normal and not any(self._match_token(n, check_text) for n in normal):
                    continue
                if not required and not normal:
                    continue
                return grp.get("display_name") or grp.get("group_key") or "AI 前沿"

        return "海外 AI 前沿" if allow_unmatched_ai_channel else None


def _entry_is_fresh(entry: Dict, max_age_hours: int) -> bool:
    st = entry.get("published_parsed") or entry.get("updated_parsed")
    if not st:
        return True
    try:
        return (time.time() - calendar.timegm(st)) <= max_age_hours * 3600
    except Exception:
        return True


def _extract_entry_images(entry: Dict, raw_body: str, link: str) -> List[str]:
    imgs: List[str] = []
    for key in ("media_content", "media_thumbnail"):
        media_list = entry.get(key) or []
        if isinstance(media_list, list):
            for m in media_list:
                if isinstance(m, dict) and m.get("url"):
                    u = normalize_image_url(str(m["url"]), link)
                    if is_usable_image(u) and u not in imgs:
                        imgs.append(u)
    for lnk in entry.get("links") or []:
        if isinstance(lnk, dict) and "image" in str(lnk.get("type") or ""):
            u = normalize_image_url(str(lnk.get("href") or ""), link)
            if is_usable_image(u) and u not in imgs:
                imgs.append(u)
    for u in extract_good_images(raw_body, link, max_imgs=4):
        if u not in imgs:
            imgs.append(u)
    return imgs[:4]


def fetch_rss_group(feeds: List[Dict], matcher: KeywordMatcher, is_overseas: bool) -> List[Dict]:
    results: List[Dict] = []

    def _fetch_one(feed: Dict) -> List[Dict]:
        out = []
        try:
            resp = requests.get(
                feed["url"],
                headers={"User-Agent": DESKTOP_UA, "Accept": "application/rss+xml,application/atom+xml,application/xml,text/xml,*/*"},
                timeout=12,
            )
            if resp.status_code != 200:
                return []
            parsed = feedparser.parse(resp.content)
        except Exception:
            return []

        max_age_h = feed.get("max_age_hours", 48 if not is_overseas else 84)
        ai_dedicated = bool(feed.get("ai_dedicated", False))
        base_w = int(feed.get("base_weight", 110 if is_overseas else 70))

        for idx, entry in enumerate((parsed.entries or [])[:25]):
            if not _entry_is_fresh(entry, max_age_h):
                continue
            title = re.sub(r"\s+", " ", html.unescape(str(entry.get("title") or "")).strip())
            link = str(entry.get("link") or "").strip()
            if not title or not link:
                continue

            raw_body = ""
            if entry.get("content") and isinstance(entry["content"], list):
                raw_body = str(entry["content"][0].get("value") or "")
            if not raw_body:
                raw_body = str(entry.get("summary") or entry.get("description") or "")

            paras = extract_clean_paragraphs(raw_body, title=title, max_paras=10, max_total_chars=2800)
            joined_preview = " ".join(paras)[:300]
            category = matcher.classify(title, joined_preview, allow_unmatched_ai_channel=ai_dedicated)
            if not category:
                continue

            imgs = _extract_entry_images(entry, raw_body, link)
            region_tag = "🌍 海外一手" if is_overseas else "🇨🇳 国内精选"
            out.append(
                {
                    "title_orig": title,
                    "url": link,
                    "source": feed["name"],
                    "is_overseas": is_overseas,
                    "region_tag": region_tag,
                    "category": category,
                    "orig_paras": paras,
                    "images": imgs,
                    "hot_badge": f"{region_tag} · {feed['name']}",
                    "score": base_w - min(idx * 2, 24) + (12 if imgs else 0) + (10 if len(joined_preview) > 100 else 0),
                }
            )
        print(f"[{'海外一手' if is_overseas else '国内补充'}] {feed['name']}: 命中 {len(out)} 条")
        return out

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        for chunk in pool.map(_fetch_one, feeds):
            results.extend(chunk)
    return results


def fetch_domestic_hotlists_low_weight(matcher: KeywordMatcher) -> List[Dict]:
    results: List[Dict] = []

    def _fetch_one(triple: Tuple[str, str, int]) -> List[Dict]:
        pid, pname, base_w = triple
        out = []
        try:
            resp = requests.get(
                f"https://newsnow.busiyi.world/api/s?id={pid}",
                headers={"User-Agent": DESKTOP_UA, "Accept": "application/json"},
                timeout=10,
            )
            if resp.status_code != 200:
                return []
            items = (resp.json().get("items") or [])[:20]
        except Exception:
            return []

        for rank_idx, entry in enumerate(items, 1):
            title = str(entry.get("title") or "").strip()
            url = str(entry.get("url") or entry.get("mobileUrl") or "").strip()
            if not title or not url:
                continue
            cat = matcher.classify(title, "", allow_unmatched_ai_channel=False)
            if not cat:
                continue
            extra = entry.get("extra") if isinstance(entry.get("extra"), dict) else {}
            hover_paras = extract_clean_paragraphs(str(extra.get("hover") or ""), title=title, max_paras=4)
            hot_info = str(extra.get("info") or "").strip()
            badge = f"🇨🇳 {pname} #{rank_idx}" + (f" · {hot_info}" if hot_info else "")
            out.append(
                {
                    "title_orig": title,
                    "url": url,
                    "source": pname,
                    "is_overseas": False,
                    "region_tag": "🇨🇳 国内热榜",
                    "category": cat,
                    "orig_paras": hover_paras,
                    "images": [],
                    "hot_badge": badge,
                    "score": base_w - min(rank_idx * 2, 24) + (8 if hover_paras else 0),
                }
            )
        print(f"[国内热榜补充] {pname}: 命中 {len(out)} 条")
        return out

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for chunk in pool.map(_fetch_one, DOMESTIC_HOTLISTS):
            results.extend(chunk)
    return results


def enrich_full_article_from_webpage(item: Dict) -> Dict:
    """深入访问海外/国内原网页，提取完整多段英文/中文正文（最高 10 段 ~2800 字符）+ 多张原版高清配图"""
    cur_text_len = sum(len(p) for p in item.get("orig_paras", []))
    need_more_text = cur_text_len < 650
    need_more_imgs = len(item.get("images", [])) < 2

    if not need_more_text and not need_more_imgs:
        return item

    url = item.get("url") or ""
    if any(k in url for k in ("baidu.com/s?", "s.weibo.com")):
        return item

    try:
        resp = requests.get(
            url,
            headers={
                "User-Agent": DESKTOP_UA,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8",
            },
            timeout=10,
            allow_redirects=True,
        )
        if resp.status_code != 200:
            return item
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if "pdf" in ctype or "image" in ctype:
            return item
        resp.encoding = resp.apparent_encoding or "utf-8"
        page = resp.text[:260000]
    except Exception:
        return item

    imgs = list(item.get("images") or [])
    for prop in ("og:image", "twitter:image", "twitter:image:src"):
        matches = re.findall(
            rf"<meta[^>]+(?:property|name)=[\x22\x27]{re.escape(prop)}[\x22\x27][^>]+content=[\x22\x27]([^\x22\x27]+)[\x22\x27]",
            page,
            flags=re.I,
        ) or re.findall(
            rf"<meta[^>]+content=[\x22\x27]([^\x22\x27]+)[\x22\x27][^>]+(?:property|name)=[\x22\x27]{re.escape(prop)}[\x22\x27]",
            page,
            flags=re.I,
        )
        for cand in matches:
            u = normalize_image_url(cand, resp.url)
            if is_usable_image(u) and u not in imgs:
                imgs.insert(0, u)
                break

    scope_match = re.search(r"<(?:article|main)[^>]*>(.*?)</(?:article|main)>", page, flags=re.I | re.S)
    scope_html = scope_match.group(1) if scope_match else page[:120000]

    if len(imgs) < 4:
        for u in extract_good_images(scope_html, resp.url, max_imgs=4):
            if u not in imgs:
                imgs.append(u)
            if len(imgs) >= 4:
                break
    item["images"] = imgs[:4]

    if need_more_text:
        desc_matches = re.findall(
            r"<meta[^>]+(?:name|property)=[\x22\x27](?:og:|twitter:)?description[\x22\x27][^>]+content=[\x22\x27]([^\x22\x27]+)[\x22\x27]",
            page,
            flags=re.I,
        ) or re.findall(
            r"<meta[^>]+content=[\x22\x27]([^\x22\x27]+)[\x22\x27][^>]+(?:name|property)=[\x22\x27](?:og:|twitter:)?description[\x22\x27]",
            page,
            flags=re.I,
        )
        meta_desc = html.unescape(desc_matches[0]).strip() if desc_matches else ""

        raw_p_tags = re.findall(r"<(?:p|li|blockquote)[^>]*>(.*?)</(?:p|li|blockquote)>", scope_html, flags=re.I | re.S)
        web_paras = extract_clean_paragraphs("\n".join(raw_p_tags), title=item["title_orig"], max_paras=10, max_total_chars=2800)
        if meta_desc and len(meta_desc) >= 35:
            if not web_paras or meta_desc[:35].lower() not in web_paras[0].lower():
                web_paras.insert(0, meta_desc)

        if sum(len(p) for p in web_paras) > cur_text_len:
            item["orig_paras"] = web_paras[:10]

    return item


def translate_full_article(item: Dict) -> Dict:
    """将整篇多段英文资讯完整翻译为中文多段全文 + 浓缩导读 + 多图免梯 CDN 转换"""
    orig_title = item["title_orig"]
    orig_paras: List[str] = item.get("orig_paras") or []

    if item["is_overseas"]:
        item["title_zh"] = translate_en_to_zh(orig_title) if not has_cjk(orig_title) else orig_title
        if orig_paras:
            joined_en = "\n".join(orig_paras)
            joined_zh = translate_en_to_zh(joined_en) if not has_cjk(joined_en) else joined_en
            zh_paras = [p.strip() for p in joined_zh.split("\n") if p.strip()]
            item["zh_paras"] = zh_paras
            item["summary"] = trim_chinese_digest(" ".join(zh_paras), max_chars=235)
        else:
            item["zh_paras"] = ["该条目为海外首发交互页面或快讯讨论，核心标题信息已完成编译。"]
            item["summary"] = item["zh_paras"][0]
    else:
        item["title_zh"] = orig_title
        item["zh_paras"] = orig_paras if orig_paras else ["国内热议 AI 话题动态。"]
        item["summary"] = trim_chinese_digest(" ".join(item["zh_paras"]), max_chars=185)

    safe_imgs = [to_wechat_safe_image(u) for u in (item.get("images") or []) if u]
    item["wechat_images"] = [u for u in safe_imgs if u]
    item["wechat_image"] = item["wechat_images"][0] if item["wechat_images"] else ""
    return item


def _title_tokens(title: str) -> set:
    cleaned = re.sub(r"[^\u4e00-\u9fa5a-zA-Z0-9]", " ", title.lower()).strip()
    words = [w for w in cleaned.split() if len(w) >= 2]
    if len(words) >= 3:
        return set(words)
    compact = re.sub(r"\s+", "", cleaned)
    return {compact} if len(compact) < 4 else {compact[i : i + 2] for i in range(len(compact) - 1)}


def deduplicate_and_select(overseas_items: List[Dict], domestic_items: List[Dict]) -> Tuple[List[Dict], List[Dict]]:
    def _dedup(pool_items: List[Dict]) -> List[Dict]:
        ordered = sorted(
            pool_items,
            key=lambda x: (x.get("score", 0), len(x.get("images") or []), sum(len(p) for p in x.get("orig_paras", []))),
            reverse=True,
        )
        out: List[Dict] = []
        tok_list: List[set] = []
        seen_urls = set()
        for it in ordered:
            u_norm = it["url"].split("?")[0].rstrip("/")
            if u_norm in seen_urls:
                continue
            toks = _title_tokens(it["title_orig"])
            is_dup = False
            for idx, et in enumerate(tok_list):
                if toks and et and (len(toks & et) / min(len(toks), len(et))) >= 0.65:
                    if it["source"] not in out[idx]["platforms"]:
                        out[idx]["platforms"].append(it["source"])
                    if not out[idx].get("images") and it.get("images"):
                        out[idx]["images"] = it["images"]
                    if sum(len(p) for p in it.get("orig_paras", [])) > sum(len(p) for p in out[idx].get("orig_paras", [])):
                        out[idx]["orig_paras"] = it["orig_paras"]
                    is_dup = True
                    break
            if not is_dup:
                it["platforms"] = [it["source"]]
                out.append(it)
                tok_list.append(toks)
                seen_urls.add(u_norm)
        return out

    ov_dedup = _dedup(overseas_items)
    ov_balanced, ov_overflow = [], []
    src_counter: Dict[str, int] = {}
    for it in ov_dedup:
        s = it["source"]
        if src_counter.get(s, 0) < 3:
            ov_balanced.append(it)
            src_counter[s] = src_counter.get(s, 0) + 1
        else:
            ov_overflow.append(it)
    return (ov_balanced + ov_overflow)[:11], _dedup(domestic_items)[:3]


def build_hosted_full_reader_page(
    all_articles: List[Dict],
    issue_title: str,
    now_cst: datetime.datetime,
) -> str:
    """
    生成部署在 GitHub Pages (awesomeparto.github.io) 上的免梯中文全文 + 多图画廊阅读站
    微信内置浏览器无需挂梯子 1 秒直开，包含完整多段中文全文翻译、全套原版配图、英文原文折叠对照与一键复制原网址！
    """
    toc_links = []
    article_sections = []

    for idx, art in enumerate(all_articles, 1):
        aid = f"art-{idx}"
        is_ov = art["is_overseas"]
        flag = "🌍 海外一手" if is_ov else "🇨🇳 国内补充"
        src = html.escape(" · ".join(art.get("platforms", [art["source"]])[:2]))
        cat = html.escape(art["category"])
        t_zh = html.escape(art.get("title_zh") or art["title_orig"])
        t_orig = html.escape(art["title_orig"])
        orig_url = html.escape(art["url"])

        toc_links.append(
            f"<a class='toc-item' href='#{aid}'>"
            f"<span class='toc-num'>{idx}</span>"
            f"<span class='toc-txt'><b>[{html.escape(art['source'])}]</b> {t_zh}</span>"
            f"</a>"
        )

        imgs_html = ""
        w_imgs = art.get("wechat_images") or []
        if w_imgs:
            img_tags = "".join(
                f"<img class='art-img' src='{html.escape(u)}' referrerpolicy='no-referrer' loading='lazy' alt='{t_zh}' />"
                for u in w_imgs[:3]
            )
            imgs_html = f"<div class='img-grid'>{img_tags}</div>"

        zh_p_html = "".join(f"<p>{html.escape(p)}</p>" for p in (art.get("zh_paras") or []))

        en_toggle = ""
        if is_ov and art.get("orig_paras"):
            en_p_html = "".join(f"<p>{html.escape(p)}</p>" for p in art["orig_paras"])
            en_toggle = (
                f"<details class='en-box'><summary>🔤 展开查看英文原文段落对照（Original English Text）</summary>"
                f"<div class='en-body'>{en_p_html}</div></details>"
            )

        en_sub = f"<div class='art-en'>Original: {t_orig}</div>" if is_ov and not has_cjk(art["title_orig"]) else ""

        url_action = (
            f"<div class='url-bar'>"
            f"<button class='btn-copy' onclick=\"navigator.clipboard.writeText('{orig_url}').then(()=>{{this.innerText='✅ 已复制原网址，可在电脑浏览器打开'}})\">"
            f"📋 复制原站网址（{html.escape(urlparse(art['url']).hostname or 'source')}）</button>"
            + (f"<a class='btn-direct' href='{orig_url}' target='_blank'>直达国内原文 →</a>" if not is_ov else "")
            + "</div>"
        )

        article_sections.append(
            f"<article id='{aid}' class='art-card'>"
            f"<div class='art-meta'><span class='badge {'b-ov' if is_ov else 'b-cn'}'>{flag} · {cat}</span>"
            f"<span class='src-name'>{src}</span></div>"
            f"<h2 class='art-h2'>{idx}. {t_zh}</h2>"
            f"{en_sub}"
            f"{imgs_html}"
            f"<div class='zh-body'>{zh_p_html}</div>"
            f"{en_toggle}"
            f"{url_action}"
            f"<div class='back-top'><a href='#top'>↑ 返回顶部目录</a></div>"
            f"</article>"
        )

    time_str = now_cst.strftime("%Y-%m-%d %H:%M")
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="referrer" content="no-referrer">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=5">
<title>{html.escape(issue_title)}</title>
<style>
*{{box-sizing:border-box}}
html{{scroll-behavior:smooth}}
body{{margin:0;padding:0;background:#f1f5f9;color:#0f172a;font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;line-height:1.72}}
.wrap{{max-width:720px;margin:0 auto;padding:12px}}
.hero{{background:linear-gradient(135deg,#0f172a,#1e3a8a 58%,#0284c7);color:#fff;border-radius:16px;padding:20px 18px;margin-bottom:14px;box-shadow:0 4px 14px rgba(15,23,42,.12)}}
.hero-tag{{font-size:12px;opacity:.9}}.hero h1{{font-size:21px;margin:6px 0 8px;line-height:1.35}}
.toc{{background:#fff;border:1px solid #cbd5e1;border-radius:14px;padding:14px;margin-bottom:16px}}
.toc-h{{font-size:15px;font-weight:700;color:#1e3a8a;margin-bottom:10px}}
.toc-item{{display:flex;align-items:flex-start;gap:8px;padding:7px 6px;border-bottom:1px dashed #e2e8f0;text-decoration:none;color:#1e293b;font-size:13.5px;line-height:1.45}}
.toc-item:last-child{{border-bottom:none}}
.toc-num{{flex-shrink:0;width:20px;height:20px;border-radius:6px;background:#dbeafe;color:#1d4ed8;font-size:11.5px;font-weight:700;display:inline-flex;align-items:center;justify-content:center;margin-top:1px}}
.art-card{{background:#fff;border:1px solid #e2e8f0;border-radius:16px;padding:18px 16px;margin-bottom:16px;scroll-margin-top:12px;box-shadow:0 1px 4px rgba(15,23,42,.04)}}
.art-meta{{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:6px;margin-bottom:8px}}
.badge{{color:#fff;font-size:11.5px;font-weight:600;padding:3px 10px;border-radius:99px}}
.b-ov{{background:linear-gradient(135deg,#1d4ed8,#0284c7)}}.b-cn{{background:#64748b}}
.src-name{{font-size:12px;color:#64748b;font-weight:600}}
.art-h2{{font-size:18px;line-height:1.42;margin:6px 0 4px;color:#0f172a}}
.art-en{{font-size:12px;color:#64748b;margin-bottom:10px;line-height:1.4}}
.img-grid{{display:flex;flex-direction:column;gap:10px;margin:12px 0}}
.art-img{{width:100%;max-height:340px;object-fit:contain;background:#f8fafc;border-radius:10px;border:1px solid #e2e8f0;display:block}}
.zh-body p{{margin:0 0 12px;font-size:15px;color:#1e293b;text-align:justify}}
.en-box{{background:#f8fafc;border:1px solid #e2e8f0;border-radius:10px;padding:9px 12px;margin-top:12px;font-size:13px}}
.en-box summary{{cursor:pointer;color:#2563eb;font-weight:600;outline:none}}
.en-body p{{margin:10px 0 0;color:#475569;font-size:13px;line-height:1.6}}
.url-bar{{display:flex;flex-wrap:wrap;gap:8px;margin-top:14px;padding-top:12px;border-top:1px solid #f1f5f9}}
.btn-copy{{background:#eff6ff;color:#1d4ed8;border:1px solid #bfdbfe;border-radius:8px;padding:7px 12px;font-size:12.5px;font-weight:600;cursor:pointer}}
.btn-direct{{background:#f1f5f9;color:#334155;border-radius:8px;padding:7px 12px;font-size:12.5px;text-decoration:none;font-weight:600}}
.back-top{{text-align:right;margin-top:8px}}.back-top a{{font-size:12px;color:#64748b;text-decoration:none}}
.ft{{text-align:center;color:#94a3b8;font-size:12px;padding:14px 0 24px}}
</style>
</head>
<body id="top">
<div class="wrap">
  <div class="hero">
    <div class="hero-tag">🌍 微信免梯直读 · 全文多段中文精译 · 原版高清组图</div>
    <h1>{html.escape(issue_title)}</h1>
    <div class="hero-tag">更新时间：{time_str}（北京时间）｜点击下方目录可直接跳至对应全文</div>
  </div>
  <div class="toc">
    <div class="toc-h">📑 本期全文快速导航（点击直达对应译文）</div>
    {''.join(toc_links)}
  </div>
  {''.join(article_sections)}
  <div class="ft">Powered by TrendRadar-AI · 海外一手资讯自动全文编译阅读站</div>
</div>
</body>
</html>"""


def build_pushplus_wechat_html(
    featured_all: List[Dict],
    quick_all: List[Dict],
    reader_url: str,
    total_ov_raw: int,
    total_dom_raw: int,
    now_cst: datetime.datetime,
) -> Tuple[str, str]:
    """
    构建发送给 PushPlus 的微信卡片 HTML（严格控制在 <=18.5KB）：
    - 【1. 核心速览】：每条均使用 <details><summary> 点击即刻原地展开详情 + 免梯全文链接！
    - 【2. 重点图文深读】：标题、图片、底部按钮全部可点开，直达免梯中文全文阅读站对应章节 (#art-N)！
    - 【3. 更多海外编译】：每条同样使用 <details><summary> 点击展开编译详情 + 免梯全文直达按钮！
    """
    hour = now_cst.hour
    period_label = "早报" if hour < 11 else ("午报" if hour < 17 else "晚报")
    date_str = now_cst.strftime("%m月%d日")
    time_str = now_cst.strftime("%H:%M")

    # 为所有展示文章分配稳定的 #art-1 .. #art-N 锚点（与 hosted reader 一一对应）
    combined = featured_all + quick_all
    for idx, art in enumerate(combined, 1):
        art["_anchor_url"] = f"{reader_url}#art-{idx}"
        art["_idx"] = idx

    # 1. 顶部【海外一手 AI 核心速览】—— 每一条都可点击 <details> 原地展开 + 打开免梯全文！
    ov_top5 = [x for x in featured_all if x["is_overseas"]][:5]
    overview_rows = []
    for i, ov in enumerate(ov_top5, 1):
        src = html.escape(ov["source"])
        t_zh = html.escape(ov.get("title_zh") or ov["title_orig"])
        full_link = html.escape(ov["_anchor_url"])
        sum_zh = html.escape(trim_chinese_digest(ov.get("summary") or "", max_chars=170))
        overview_rows.append(
            f"<details class='ov-d'>"
            f"<summary class='ov-sum'><span class='tag-ov'>{i}. {src}</span>"
            f"<b>{t_zh}</b> <span class='tap-hint'>▾ 点击展开</span></summary>"
            f"<div class='ov-pop'>{sum_zh}"
            f"<div class='ov-go'><a href='{full_link}'>📖 打开完整中文全文与组图（免梯秒开） →</a></div>"
            f"</div></details>"
        )

    # 2. 中部【全球一手重点图文深读】—— 标题、图片、按钮全部链接到免梯中文全文阅读页 #art-N！
    featured_cards = []
    for ft in featured_all:
        idx = ft["_idx"]
        is_ov = ft["is_overseas"]
        cat = html.escape(ft["category"])
        t_zh = html.escape(ft.get("title_zh") or ft["title_orig"])
        t_orig = html.escape(ft["title_orig"])
        full_link = html.escape(ft["_anchor_url"])
        badge_cls = "pill-ov" if is_ov else "pill-cn"
        badge_prefix = "🌍 海外一手" if is_ov else "🇨🇳 国内补充"
        src_label = html.escape(" · ".join(ft.get("platforms", [ft["source"]])[:2]))
        para_cnt = len(ft.get("zh_paras") or [])

        orig_sub = f"<div class='c-en'>EN: {t_orig}</div>" if is_ov and not has_cjk(ft["title_orig"]) else ""

        img_html = ""
        if ft.get("wechat_image"):
            img_src = html.escape(ft["wechat_image"])
            img_html = (
                f"<a href='{full_link}' style='display:block;text-decoration:none'>"
                f"<img class='c-img' src='{img_src}' referrerpolicy='no-referrer' alt='{t_zh}' /></a>"
            )

        featured_cards.append(
            f"<div class='card'>"
            f"<div class='c-top'><span class='{badge_cls}'>{badge_prefix} · {cat}</span>"
            f"<span class='meta'>{src_label}</span></div>"
            f"<a class='c-ttl' href='{full_link}'>{idx}. {t_zh}</a>"
            f"{orig_sub}"
            f"{img_html}"
            f"<div class='c-sum'><b>核心导读：</b>{html.escape(ft.get('summary') or '')}</div>"
            f"<a class='btn-read' href='{full_link}'>📖 点击阅读中文全文精译（共 {para_cnt} 段 + 高清组图，免梯直开） →</a>"
            f"</div>"
        )

    css = (
        "<meta name='referrer' content='no-referrer'>"
        "<style>"
        ".tr-w{max-width:640px;margin:0 auto;padding:8px;background:#f1f5f9;"
        "font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;color:#0f172a}"
        ".hero{background:linear-gradient(135deg,#0f172a,#1e3a8a 55%,#0284c7);color:#fff;border-radius:14px;padding:16px;margin-bottom:12px}"
        ".hero-sub{font-size:12px;opacity:.9}.hero-t{font-size:19px;font-weight:800;margin:4px 0 8px}"
        ".hero-btn{display:block;text-align:center;background:#fff;color:#1e3a8a;font-weight:700;font-size:13.5px;padding:8px 12px;border-radius:9px;text-decoration:none;margin-top:10px}"
        ".box-ov{background:#fff;border:1px solid #bfdbfe;border-radius:12px;padding:12px;margin-bottom:12px}"
        ".ov-h{font-size:15px;font-weight:700;color:#1e3a8a;margin-bottom:8px}"
        ".ov-d{border-bottom:1px dashed #e2e8f0;padding:7px 0}.ov-d:last-child{border-bottom:none}"
        ".ov-sum{cursor:pointer;font-size:13.5px;line-height:1.5;color:#0f172a;list-style:none;outline:none}"
        ".tap-hint{color:#2563eb;font-size:11.5px;font-weight:600;margin-left:4px}"
        ".ov-pop{background:#eff6ff;border-radius:8px;padding:8px 10px;margin-top:6px;font-size:13px;color:#1e293b;line-height:1.6}"
        ".ov-go{margin-top:6px;text-align:right}.ov-go a{color:#1d4ed8;font-weight:700;font-size:12.5px;text-decoration:none}"
        ".tag-ov{display:inline-block;background:#dbeafe;color:#1e40af;font-weight:600;font-size:11px;padding:1px 6px;border-radius:4px;margin-right:5px}"
        ".sec-t{font-size:15px;font-weight:700;margin:12px 4px 8px;color:#0f172a}"
        ".card{background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:13px;margin-bottom:12px}"
        ".c-top{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:4px;margin-bottom:6px}"
        ".pill-ov{background:linear-gradient(135deg,#1d4ed8,#0284c7);color:#fff;font-size:11px;font-weight:600;padding:2px 8px;border-radius:99px}"
        ".pill-cn{background:#64748b;color:#fff;font-size:11px;font-weight:600;padding:2px 8px;border-radius:99px}"
        ".meta{color:#64748b;font-size:11.5px;font-weight:600}"
        ".c-ttl{display:block;font-size:15.5px;font-weight:700;line-height:1.45;margin:4px 0 3px;color:#0f172a;text-decoration:none}"
        ".c-en{font-size:11.5px;color:#64748b;line-height:1.4;margin-bottom:7px}"
        ".c-img{width:100%;max-height:210px;object-fit:cover;display:block;border-radius:9px;margin:8px 0;background:#e2e8f0}"
        ".c-sum{background:#f8fafc;border-left:3px solid #2563eb;padding:8px 10px;border-radius:0 8px 8px 0;font-size:13.5px;color:#1e293b;line-height:1.65}"
        ".c-sum b{color:#1d4ed8}"
        ".btn-read{display:block;text-align:center;background:#eff6ff;color:#1d4ed8;border:1px solid #bfdbfe;border-radius:8px;padding:7px 10px;margin-top:9px;font-size:12.5px;font-weight:700;text-decoration:none}"
        ".sec-h{font-size:15px;font-weight:700;margin-bottom:6px}"
        ".q-d{padding:8px 0;border-bottom:1px dashed #e2e8f0}.q-d:last-child{border-bottom:none}"
        ".q-sum-h{cursor:pointer;font-size:13.8px;font-weight:600;line-height:1.48;color:#0f172a;outline:none}"
        ".q-src{color:#1d4ed8;font-size:12px;margin-right:5px}"
        ".q-pop{background:#f8fafc;border-radius:8px;padding:8px 10px;margin-top:6px;font-size:12.8px;color:#334155;line-height:1.6}"
        ".ft{text-align:center;color:#94a3b8;font-size:11px;padding:8px 0}"
        "</style>"
    )

    active_quick = list(quick_all)
    while True:
        total_shown = len(featured_all) + len(active_quick)
        ov_cnt = sum(1 for x in (featured_all + active_quick) if x["is_overseas"])
        cn_cnt = total_shown - ov_cnt
        push_title = f"🌍 全球一手 AI 内参 · {date_str}{period_label}（海外{ov_cnt}条+国内{cn_cnt}条）"

        # 3. 底部【更多海外一手编译】—— 每条都支持 <details> 点击展开 + 打开免梯中文全文阅读页！
        quick_rows = []
        for qt in active_quick:
            is_ov = qt["is_overseas"]
            flag = "🌍" if is_ov else "🇨🇳"
            src = html.escape(qt["source"])
            t_zh = html.escape(qt.get("title_zh") or qt["title_orig"])
            full_link = html.escape(qt["_anchor_url"])
            s_zh = html.escape(trim_chinese_digest(qt.get("summary") or "", max_chars=155))
            quick_rows.append(
                f"<details class='q-d'>"
                f"<summary class='q-sum-h'><span class='q-src'>{flag} [{src}]</span>{t_zh} "
                f"<span class='tap-hint'>▾ 展开</span></summary>"
                f"<div class='q-pop'>{s_zh}"
                f"<div class='ov-go'><a href='{full_link}'>📖 阅读完整中文全文译文（免梯直开） →</a></div>"
                f"</div></details>"
            )

        quick_section = (
            f"<div class='card'><div class='sec-h'>⚡ 更多海外一手编译 & 国内补充（点击任意标题展开）</div>"
            f"{''.join(quick_rows)}</div>"
            if quick_rows
            else ""
        )

        img_count = sum(1 for x in featured_all if x.get("wechat_image"))
        safe_reader_url = html.escape(reader_url)
        body_fragment = (
            f"{css}<div class='tr-w'>"
            f"<div class='hero'>"
            f"<div class='hero-sub'>🌍 海外一手高权重 (80%+) · 全文中文精译 · 微信免梯直开</div>"
            f"<div class='hero-t'>全球 AI 一手图文内参（{date_str} {period_label}）</div>"
            f"<div class='hero-sub'>{time_str} 更新｜精选 {total_shown} 篇全文编译 · {img_count} 张原版配图</div>"
            f"<a class='hero-btn' href='{safe_reader_url}'>📚 一键进入本期「完整中文全文 + 组图」阅读站 →</a>"
            f"</div>"
            f"<div class='box-ov'>"
            f"<div class='ov-h'>📌 海外一手 AI 核心速览（点击任意条目立即展开）</div>"
            f"{''.join(overview_rows)}"
            f"</div>"
            f"<div class='sec-t'>🖼️ 全球一手重点图文深读（点击标题/配图/按钮阅读全文）</div>"
            f"{''.join(featured_cards)}"
            f"{quick_section}"
            f"<div class='ft'>OpenAI · Google AI · Hugging Face · TechCrunch · The Verge · MIT Tech Review · MarkTechPost · Hacker News</div>"
            f"</div>"
        )
        if len(body_fragment.encode("utf-8")) <= 18500 or len(active_quick) <= 1:
            break
        active_quick = active_quick[:-1]

    return push_title, body_fragment


def resolve_pushplus_token() -> str:
    direct = os.environ.get("PUSHPLUS_TOKEN", "").strip()
    if direct:
        return direct
    tpl = os.environ.get("GENERIC_WEBHOOK_TEMPLATE", "").strip()
    if tpl:
        try:
            obj = json.loads(tpl)
            if isinstance(obj, dict) and obj.get("token"):
                return str(obj["token"]).strip()
        except Exception:
            m = re.search(r'"token"\s*:\s*"([a-zA-Z0-9]+)"', tpl)
            if m:
                return m.group(1)
    return ""


def send_payload_file(payload_path: Path) -> int:
    data = json.loads(payload_path.read_text(encoding="utf-8"))
    token = resolve_pushplus_token()
    if not token:
        print("错误：未找到 PushPlus Token")
        return 1
    webhook_url = os.environ.get("GENERIC_WEBHOOK_URL", "").strip() or "https://www.pushplus.plus/send"
    resp = requests.post(
        webhook_url,
        headers={"Content-Type": "application/json"},
        json={
            "token": token,
            "title": data["title"],
            "content": data["content"],
            "template": "html",
        },
        timeout=30,
    )
    print(f"PushPlus 响应 HTTP {resp.status_code}: {resp.text[:300]}")
    rj = resp.json()
    if rj.get("code") == 200:
        print(f"✅ PushPlus 推送成功！全文阅读站地址: {data.get('reader_url')}")
        return 0
    print(f"❌ PushPlus 返回异常: {rj}")
    return 1


def main() -> int:
    if "--send-only" in sys.argv:
        return send_payload_file(ROOT_DIR / "output" / "pushplus_payload.json")

    build_only = "--build-only" in sys.argv
    dry_run = "--dry-run" in sys.argv

    freq_file = str(ROOT_DIR / "config" / "frequency_words.txt")
    matcher = KeywordMatcher(freq_file)

    print("=== 1. 采集海外一手 AI 核心源（高权重）与国内补充源 ===")
    ov_items = fetch_rss_group(OVERSEAS_FIRST_HAND_FEEDS, matcher, is_overseas=True)
    dom_items = fetch_rss_group(DOMESTIC_RSS_FEEDS, matcher, is_overseas=False) + fetch_domestic_hotlists_low_weight(matcher)

    ov_selected, dom_selected = deduplicate_and_select(ov_items, dom_items)
    all_selected = ov_selected + dom_selected
    if not all_selected:
        print("当前时段无匹配 AI 资讯。")
        return 0

    print(f"=== 2. 并发深入 {len(all_selected)} 篇原网页抓取完整多段正文与高清组图 ===")
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        all_selected = list(pool.map(enrich_full_article_from_webpage, all_selected))

    print("=== 3. 并发执行全文多段中文精译 + 原版组图免梯镜像加速 ===")
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        all_selected = list(pool.map(translate_full_article, all_selected))

    ov_polished = [x for x in all_selected if x["is_overseas"]]
    dom_polished = [x for x in all_selected if not x["is_overseas"]]

    ov_with_img = [x for x in ov_polished if x.get("wechat_image")]
    ov_no_img = [x for x in ov_polished if not x.get("wechat_image")]
    ov_featured = (ov_with_img + ov_no_img)[:6]
    ov_quick = [x for x in ov_polished if x not in ov_featured][:5]
    dom_featured = dom_polished[:1]
    dom_quick = dom_polished[1:3]

    featured_all = ov_featured + dom_featured
    quick_all = ov_quick + dom_quick
    ordered_articles = featured_all + quick_all

    cst_tz = datetime.timezone(datetime.timedelta(hours=8))
    now_cst = datetime.datetime.now(cst_tz)
    issue_slug = now_cst.strftime("%Y%m%d-%H%M")
    reader_url = f"{PAGES_BASE_URL}/issues/{issue_slug}.html"

    # 构建 PushPlus 微信页内卡片 + 免梯全文阅读站静态页
    push_title, wechat_html = build_pushplus_wechat_html(
        featured_all, quick_all, reader_url, len(ov_items), len(dom_items), now_cst
    )
    reader_html = build_hosted_full_reader_page(ordered_articles, push_title, now_cst)

    pages_dir = ROOT_DIR / "output" / "pages"
    (pages_dir / "issues").mkdir(parents=True, exist_ok=True)
    (pages_dir / "issues" / f"{issue_slug}.html").write_text(reader_html, encoding="utf-8")
    (pages_dir / "index.html").write_text(reader_html, encoding="utf-8")
    (pages_dir / ".nojekyll").write_text("", encoding="utf-8")

    payload_file = ROOT_DIR / "output" / "pushplus_payload.json"
    payload_file.write_text(
        json.dumps(
            {
                "title": push_title,
                "content": wechat_html,
                "reader_url": reader_url,
                "issue_slug": issue_slug,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    print(
        f"=== 4. 构建完成 ===\n"
        f"  微信卡片大小: {len(wechat_html.encode('utf-8'))} 字节\n"
        f"  全文阅读站大小: {len(reader_html.encode('utf-8'))} 字节 -> {reader_url}"
    )

    if dry_run or build_only:
        return 0

    return send_payload_file(payload_file)


if __name__ == "__main__":
    raise SystemExit(main())
