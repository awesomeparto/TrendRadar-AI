# coding=utf-8
"""
全球一手 AI 资讯 · 跨洋中译深度整合 + 免梯图文推送引擎 (0 成本 / 海外高权重 / 双语图文 HTML)

核心设计（针对用户需求定制）：
1. 海外一手资讯高权重（占比 ~80%）：
   直采 OpenAI、Google AI、Hugging Face、The Verge AI、TechCrunch AI、MIT Tech Review AI、
   MarkTechPost（大模型研究/开源权重）、Simon Willison、Ars Technica、Hacker News 等海外一手源；
   国内资讯（IT之家、华尔街见闻、财联社、知乎等）权重适当放低，仅保留 2~3 条重磅补充。
2. 英文原站正文深抓 + 自动中文翻译与整合（0 API 费用）：
   在 GitHub Actions 海外节点直接深入访问英文原网页，提取核心事实段落与技术指标，
   自动翻译为流畅中文（标题中英双语对照 + 200~260 字中文核心内容整合），手机不挂梯子无需点开原网页即可在微信内完整读懂。
3. 海外原版配图免梯加速（图文配合）：
   提取海外原文高清架构图/实拍配图（og:image / 正文大图），自动通过全球图片加速网关 (wsrv.nl)
   镜像优化，手机微信无梯子环境下也能秒加载国外文章原图。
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

# ═══════════════════════════════════════════════════════════════
# 1. 海外一手 AI 核心源（高权重，GitHub Actions 美国节点直连秒抓）
#    ai_dedicated=True 表示该频道本身就是纯 AI 垂直频道，新模型代号即使未收录词表也自动纳入
# ═══════════════════════════════════════════════════════════════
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

# ═══════════════════════════════════════════════════════════════
# 2. 国内辅助资讯源（低权重，仅挑最重磅的少量条目作补充）
# ═══════════════════════════════════════════════════════════════
DOMESTIC_RSS_FEEDS = [
    {"id": "ithome", "name": "IT之家", "url": "https://www.ithome.com/rss/", "base_weight": 72},
    {"id": "oschina", "name": "开源中国", "url": "https://www.oschina.net/news/rss", "base_weight": 70},
    {"id": "ifanr", "name": "爱范儿", "url": "https://www.ifanr.com/feed", "base_weight": 68},
]

DOMESTIC_HOTLISTS = [
    ("wallstreetcn-hot", "华尔街见闻", 74),
    ("cls-hot", "财联社", 73),
    ("zhihu", "知乎热榜", 70),
    ("baidu", "百度热搜", 64),
]

# 国内直连图片域名（无需走海外图片代理）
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
    """检测文本是否主要包含中文字符"""
    if not text:
        return False
    cjk_count = len(re.findall(r"[\u4e00-\u9fa5]", text))
    return cjk_count >= max(3, int(len(text) * 0.12))


def is_usable_image(img_url: str) -> bool:
    if not img_url or not img_url.startswith(("http://", "https://")):
        return False
    low = img_url.lower()
    for bad in BAD_IMAGE_PATTERNS:
        if bad in low:
            return False
    return True


def normalize_image_url(img_url: str, base_url: str = "") -> str:
    if not img_url:
        return ""
    img_url = html.unescape(img_url).strip()
    if img_url.startswith("//"):
        img_url = "https:" + img_url
    elif base_url and not img_url.startswith(("http://", "https://")):
        img_url = urljoin(base_url, img_url)
    return img_url


def to_wechat_safe_image(img_url: str, is_overseas: bool) -> str:
    """
    将海外原版配图转换为国内无梯子手机微信也能秒开的全球 CDN 镜像地址 (wsrv.nl)
    国内 CDN 图片则直接升级为 HTTPS。
    """
    if not img_url:
        return ""
    host = (urlparse(img_url).hostname or "").lower()
    is_domestic_cdn = any(host == d or host.endswith("." + d) for d in DOMESTIC_IMG_DOMAINS)
    if not is_overseas and is_domestic_cdn:
        if img_url.startswith("http://"):
            return "https://" + img_url[7:]
        return img_url
    if is_domestic_cdn:
        return "https://" + img_url[7:] if img_url.startswith("http://") else img_url
    enc = urllib.parse.quote(img_url, safe="")
    return f"https://wsrv.nl/?url={enc}&w=720&q=82&output=jpg"


def extract_first_good_image(raw_html: str, base_url: str = "") -> str:
    if not raw_html:
        return ""
    unesc = html.unescape(raw_html)
    candidates = re.findall(
        r"<img[^>]+?(?:data-original|data-src|src)=[\x22\x27]([^\x22\x27]+)[\x22\x27]",
        unesc,
        flags=re.I,
    )
    for c in candidates:
        # 处理 srcset 可能带空格宽度
        c_clean = c.strip().split(" ")[0]
        u = normalize_image_url(c_clean, base_url)
        if is_usable_image(u):
            return u
    return ""


def clean_raw_text(raw_html_or_text: str, title: str = "", max_chars: int = 900) -> str:
    """从 HTML 或 RSS 摘要中清洗出高信息密度的原文段落（供后续英译中或直接展示）"""
    if not raw_html_or_text:
        return ""
    text = html.unescape(raw_html_or_text)
    text = re.sub(r"</(p|div|li|h\d|blockquote|br)\s*>", "\n", text, flags=re.I)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"<script[^>]*>.*?</script>", "", text, flags=re.I | re.S)
    text = re.sub(r"<style[^>]*>.*?</style>", "", text, flags=re.I | re.S)
    text = re.sub(r"<figcaption[^>]*>.*?</figcaption>", "", text, flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)

    for pat in NOISE_PATTERNS:
        text = re.sub(pat, "", text, flags=re.I)

    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
    good_lines = []
    for ln in lines:
        if len(ln) < 18:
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
                "image credits:",
                "photo by ",
                "getty images",
                "题图来自",
                "图片来源",
            )
        ):
            continue
        good_lines.append(ln)

    if not good_lines:
        return ""

    merged = " ".join(good_lines[:6]).strip()
    merged = re.sub(r"\s{2,}", " ", merged)
    if title and merged.lower().startswith(title.lower()):
        merged = merged[len(title) :].lstrip(" :：—-｜|,，.")
    return merged[:max_chars].strip()


def trim_chinese_digest(zh_text: str, max_chars: int = 235) -> str:
    """将翻译或提取后的中文摘要优雅裁剪到完整句号"""
    zh_text = re.sub(r"\s+", " ", (zh_text or "")).strip()
    if len(zh_text) <= max_chars:
        return zh_text
    cut = zh_text[:max_chars]
    last_punc = max(cut.rfind("。"), cut.rfind("！"), cut.rfind("？"), cut.rfind("；"), cut.rfind(". "))
    if last_punc >= int(max_chars * 0.55):
        return cut[: last_punc + 1].strip()
    return cut.rstrip("，,、 ") + "……"


def translate_en_to_zh(text: str) -> str:
    """
    免费高精度英译中（0 API Key、0 费用）：
    主通道：Google GTX 神经机器翻译（GitHub Actions 美国节点直连 ~50ms，保留技术专有名词）
    备用通道：MyMemory 免费翻译接口
    """
    text = (text or "").strip()
    if not text or has_cjk(text):
        return text

    # 控制单次翻译长度在 1100 字符内，确保完整快译
    snippet = text[:1100]
    try:
        resp = requests.get(
            "https://translate.googleapis.com/translate_a/single",
            params={
                "client": "gtx",
                "sl": "auto",
                "tl": "zh-CN",
                "dt": "t",
                "q": snippet,
            },
            headers={"User-Agent": DESKTOP_UA},
            timeout=8,
        )
        if resp.status_code == 200:
            arr = resp.json()
            if isinstance(arr, list) and arr and isinstance(arr[0], list):
                translated = "".join(seg[0] for seg in arr[0] if isinstance(seg, list) and seg and seg[0])
                if translated.strip():
                    return translated.strip()
    except Exception:
        pass

    # Fallback: MyMemory Free API (max 500 chars)
    try:
        resp2 = requests.get(
            "https://api.mymemory.translated.net/get",
            params={"q": snippet[:480], "langpair": "en|zh-CN"},
            headers={"User-Agent": DESKTOP_UA},
            timeout=8,
        )
        if resp2.status_code == 200:
            t2 = (resp2.json().get("responseData") or {}).get("translatedText") or ""
            if t2 and "MYMEMORY WARNING" not in t2:
                return html.unescape(t2).strip()
    except Exception:
        pass

    return text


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

        # 先用标题精准匹配分类，再用摘要辅助归类（仅针对纯 AI 垂直源）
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

        if allow_unmatched_ai_channel:
            return "海外 AI 前沿"
        return None


def _entry_is_fresh(entry: Dict, max_age_hours: int) -> bool:
    st = entry.get("published_parsed") or entry.get("updated_parsed")
    if not st:
        return True
    try:
        pub_ts = calendar.timegm(st)
        now_ts = time.time()
        # 允许轻微未来时区偏差
        return (now_ts - pub_ts) <= max_age_hours * 3600
    except Exception:
        return True


def _extract_entry_image(entry: Dict, raw_body: str, link: str) -> str:
    # 1. media_content / media_thumbnail
    for key in ("media_content", "media_thumbnail"):
        media_list = entry.get(key) or []
        if isinstance(media_list, list):
            for m in media_list:
                if isinstance(m, dict) and m.get("url"):
                    u = normalize_image_url(str(m["url"]), link)
                    if is_usable_image(u):
                        return u
    # 2. enclosures / links
    for lnk in entry.get("links") or []:
        if isinstance(lnk, dict) and "image" in str(lnk.get("type") or ""):
            u = normalize_image_url(str(lnk.get("href") or ""), link)
            if is_usable_image(u):
                return u
    # 3. HTML img tag
    return extract_first_good_image(raw_body, link)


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
                print(f"[{'海外' if is_overseas else '国内'}RSS] {feed['name']} HTTP {resp.status_code}，跳过")
                return []
            parsed = feedparser.parse(resp.content)
        except Exception as e:
            print(f"[{'海外' if is_overseas else '国内'}RSS] {feed['name']} 跳过: {e}")
            return []

        max_age_h = feed.get("max_age_hours", 48 if not is_overseas else 84)
        ai_dedicated = bool(feed.get("ai_dedicated", False))
        base_w = int(feed.get("base_weight", 110 if is_overseas else 70))

        for idx, entry in enumerate((parsed.entries or [])[:25]):
            if not _entry_is_fresh(entry, max_age_h):
                continue

            title = html.unescape(str(entry.get("title") or "")).strip()
            title = re.sub(r"\s+", " ", title)
            link = str(entry.get("link") or "").strip()
            if not title or not link:
                continue

            # Hacker News 特殊处理：如果是 hnrss，description 里往往只有 Comments URL，真正的外链在 link
            raw_body = ""
            if entry.get("content") and isinstance(entry["content"], list):
                raw_body = str(entry["content"][0].get("value") or "")
            if not raw_body:
                raw_body = str(entry.get("summary") or entry.get("description") or "")

            raw_summary = clean_raw_text(raw_body, title=title, max_chars=950)
            category = matcher.classify(title, raw_summary, allow_unmatched_ai_channel=ai_dedicated)
            if not category:
                continue

            img_url = _extract_entry_image(entry, raw_body, link)
            region_tag = "🌍 海外一手" if is_overseas else "🇨🇳 国内精选"
            out.append(
                {
                    "title_orig": title,
                    "title": title,
                    "url": link,
                    "source": feed["name"],
                    "is_overseas": is_overseas,
                    "region_tag": region_tag,
                    "category": category,
                    "raw_summary": raw_summary,
                    "summary": "",
                    "image": img_url,
                    "hot_badge": f"{region_tag} · {feed['name']}",
                    "score": base_w - min(idx * 2, 24) + (12 if img_url else 0) + (8 if len(raw_summary) > 100 else 0),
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
            hover = clean_raw_text(str(extra.get("hover") or ""), title=title, max_chars=450)
            hot_info = str(extra.get("info") or "").strip()
            badge = f"🇨🇳 {pname} #{rank_idx}" + (f" · {hot_info}" if hot_info else "")
            out.append(
                {
                    "title_orig": title,
                    "title": title,
                    "url": url,
                    "source": pname,
                    "is_overseas": False,
                    "region_tag": "🇨🇳 国内热榜",
                    "category": cat,
                    "raw_summary": hover,
                    "summary": "",
                    "image": "",
                    "hot_badge": badge,
                    "score": base_w - min(rank_idx * 2, 24) + (8 if hover else 0),
                }
            )
        print(f"[国内热榜补充] {pname}: 命中 {len(out)} 条")
        return out

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for chunk in pool.map(_fetch_one, DOMESTIC_HOTLISTS):
            results.extend(chunk)
    return results


def enrich_from_source_webpage(item: Dict) -> Dict:
    """深入访问海外/国内原网页，补齐完整英文/中文核心段落与 og:image 原版高清配图"""
    need_text = len(item.get("raw_summary") or "") < 140
    need_img = not item.get("image")
    if not need_text and not need_img:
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
            timeout=9,
            allow_redirects=True,
        )
        if resp.status_code != 200:
            return item
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if "pdf" in ctype or "image" in ctype:
            return item
        resp.encoding = resp.apparent_encoding or "utf-8"
        page = resp.text[:220000]
    except Exception:
        return item

    if need_img:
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
                if is_usable_image(u):
                    item["image"] = u
                    break
            if item.get("image"):
                break

        if not item.get("image"):
            art = re.search(r"<(?:article|main)[^>]*>(.*?)</(?:article|main)>", page, flags=re.I | re.S)
            u = extract_first_good_image(art.group(1) if art else page[:80000], resp.url)
            if u:
                item["image"] = u

    if need_text:
        desc_matches = re.findall(
            r"<meta[^>]+(?:name|property)=[\x22\x27](?:og:|twitter:)?description[\x22\x27][^>]+content=[\x22\x27]([^\x22\x27]+)[\x22\x27]",
            page,
            flags=re.I,
        ) or re.findall(
            r"<meta[^>]+content=[\x22\x27]([^\x22\x27]+)[\x22\x27][^>]+(?:name|property)=[\x22\x27](?:og:|twitter:)?description[\x22\x27]",
            page,
            flags=re.I,
        )
        meta_desc = clean_raw_text(desc_matches[0], title=item["title_orig"], max_chars=450) if desc_matches else ""

        # 优先在 <article> 或 <main> 内提取核心段落
        scope_match = re.search(r"<(?:article|main)[^>]*>(.*?)</(?:article|main)>", page, flags=re.I | re.S)
        scope_html = scope_match.group(1) if scope_match else page
        raw_paras = re.findall(r"<p[^>]*>(.*?)</p>", scope_html, flags=re.I | re.S)

        good_paras = []
        for rp in raw_paras:
            cp = clean_raw_text(rp, title=item["title_orig"], max_chars=420)
            if len(cp) >= 55 and "cookie" not in cp.lower() and "ICP备" not in cp:
                good_paras.append(cp)
            if len(" ".join(good_paras)) >= 850:
                break

        combined_text = " ".join(good_paras).strip()
        if meta_desc and meta_desc[:40].lower() not in combined_text.lower():
            combined_text = f"{meta_desc} {combined_text}".strip()
        if len(combined_text) > len(item.get("raw_summary") or ""):
            item["raw_summary"] = combined_text[:950]

    return item


def translate_and_polish_item(item: Dict) -> Dict:
    """对海外英文条目执行【标题中译 + 正文中文整合提炼 + 配图免梯镜像转换】"""
    orig_title = item["title_orig"]
    raw_sum = item.get("raw_summary") or ""

    if item["is_overseas"]:
        if not has_cjk(orig_title):
            zh_title = translate_en_to_zh(orig_title)
            item["title_zh"] = zh_title
        else:
            item["title_zh"] = orig_title

        if raw_sum:
            zh_sum = translate_en_to_zh(raw_sum) if not has_cjk(raw_sum) else raw_sum
            item["summary"] = trim_chinese_digest(zh_sum, max_chars=245)
        else:
            item["summary"] = "海外一手首发动态（原页面为交互式演示或简讯，可在电脑端挂梯打开原链接查看完整技术细节）。"
    else:
        item["title_zh"] = orig_title
        item["summary"] = trim_chinese_digest(raw_sum, max_chars=185) or "国内平台热议 AI 动态。"

    if item.get("image"):
        item["wechat_image"] = to_wechat_safe_image(item["image"], is_overseas=item["is_overseas"])
    else:
        item["wechat_image"] = ""

    return item


def _title_tokens(title: str) -> set:
    cleaned = re.sub(r"[^\u4e00-\u9fa5a-zA-Z0-9]", " ", title.lower()).strip()
    words = [w for w in cleaned.split() if len(w) >= 2]
    if len(words) >= 3:
        return set(words)
    compact = re.sub(r"\s+", "", cleaned)
    if len(compact) < 4:
        return {compact}
    return {compact[i : i + 2] for i in range(len(compact) - 1)}


def deduplicate_and_select(overseas_items: List[Dict], domestic_items: List[Dict]) -> Tuple[List[Dict], List[Dict]]:
    """
    去重并按【海外一手 ~80% + 国内重磅 ~20%】配比精选，
    确保推送核心全是海外一手干货，同时不错过国内真正的大新闻。
    """
    def _dedup(pool_items: List[Dict]) -> List[Dict]:
        ordered = sorted(
            pool_items,
            key=lambda x: (x.get("score", 0), 1 if x.get("image") else 0, len(x.get("raw_summary") or "")),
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
                    if not out[idx].get("image") and it.get("image"):
                        out[idx]["image"] = it["image"]
                    if len(it.get("raw_summary") or "") > len(out[idx].get("raw_summary") or ""):
                        out[idx]["raw_summary"] = it["raw_summary"]
                    is_dup = True
                    break
            if not is_dup:
                it["platforms"] = [it["source"]]
                out.append(it)
                tok_list.append(toks)
                seen_urls.add(u_norm)
        return out

    ov_dedup = _dedup(overseas_items)
    # 保证海外多个源均衡出现（同一源在精选区最多占 3 条，避免单一博客霸榜）
    ov_balanced: List[Dict] = []
    ov_overflow: List[Dict] = []
    src_counter: Dict[str, int] = {}
    for it in ov_dedup:
        s = it["source"]
        if src_counter.get(s, 0) < 3:
            ov_balanced.append(it)
            src_counter[s] = src_counter.get(s, 0) + 1
        else:
            ov_overflow.append(it)
    ov_final = (ov_balanced + ov_overflow)[:12]

    dom_dedup = _dedup(domestic_items)[:3]
    return ov_final, dom_dedup


def build_global_bilingual_html(
    overseas_selected: List[Dict],
    domestic_selected: List[Dict],
    total_ov_raw: int,
    total_dom_raw: int,
    now_cst: datetime.datetime,
) -> Tuple[str, str]:
    """构建【海外一手为主 + 双语对照 + 完整中文解读 + 免梯配图】的微信 HTML 内参（严格控制在 <18KB）"""
    hour = now_cst.hour
    period_label = "早报" if hour < 11 else ("午报" if hour < 17 else "晚报")
    date_str = now_cst.strftime("%m月%d日")
    time_str = now_cst.strftime("%H:%M")

    # 重点图文深读：优先选 6 条海外一手 + 1 条国内最重磅（共 7 张图文卡片）
    ov_with_img = [x for x in overseas_selected if x.get("wechat_image")]
    ov_no_img = [x for x in overseas_selected if not x.get("wechat_image")]
    ov_featured = (ov_with_img + ov_no_img)[:6]
    ov_quick = [x for x in overseas_selected if x not in ov_featured][:5]

    dom_featured = domestic_selected[:1]
    dom_quick = domestic_selected[1:3]

    featured_all = ov_featured + dom_featured
    quick_all = ov_quick + dom_quick

    overview_rows = []
    for idx, ov in enumerate(ov_featured[:5], 1):
        src = html.escape(ov["source"])
        t_zh = html.escape(ov.get("title_zh") or ov["title_orig"])
        short_zh = trim_chinese_digest(ov.get("summary") or "", max_chars=72)
        short_span = f"<span class='ov-s'> — {html.escape(short_zh)}</span>" if short_zh else ""
        overview_rows.append(
            f"<div class='ov-i'><span class='tag-ov'>{idx}. {src}</span><b>{t_zh}</b>{short_span}</div>"
        )

    featured_cards = []
    for idx, ft in enumerate(featured_all, 1):
        is_ov = ft["is_overseas"]
        cat = html.escape(ft["category"])
        t_zh = html.escape(ft.get("title_zh") or ft["title_orig"])
        t_orig = html.escape(ft["title_orig"])
        url = html.escape(ft["url"])
        badge_cls = "pill-ov" if is_ov else "pill-cn"
        badge_prefix = "🌍 海外一手" if is_ov else "🇨🇳 国内补充"
        src_label = html.escape(" · ".join(ft.get("platforms", [ft["source"]])[:2]))

        orig_sub = (
            f"<div class='c-en'>EN: {t_orig}</div>"
            if is_ov and not has_cjk(ft["title_orig"])
            else ""
        )

        img_html = ""
        if ft.get("wechat_image"):
            img_src = html.escape(ft["wechat_image"])
            img_html = f"<img class='c-img' src='{img_src}' referrerpolicy='no-referrer' alt='{t_zh}' />"

        sum_label = "中文深度编译：" if is_ov else "核心内容提炼："
        link_tip = "英文原站（电脑挂梯直达） →" if is_ov else "国内原文 →"

        featured_cards.append(
            f"<div class='card'>"
            f"<div class='c-top'><span class='{badge_cls}'>{badge_prefix} · {cat}</span>"
            f"<span class='meta'>{src_label}</span></div>"
            f"<div class='c-ttl'>{idx}. {t_zh}</div>"
            f"{orig_sub}"
            f"{img_html}"
            f"<div class='c-sum'><b>{sum_label}</b>{html.escape(ft.get('summary') or '')}</div>"
            f"<div class='c-lnk'><a href='{url}'>{link_tip}</a></div>"
            f"</div>"
        )

    css = (
        "<meta name='referrer' content='no-referrer'>"
        "<style>"
        ".tr-w{max-width:640px;margin:0 auto;padding:8px;background:#f1f5f9;"
        "font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;color:#0f172a}"
        ".hero{background:linear-gradient(135deg,#0f172a,#1e3a8a 55%,#0284c7);color:#fff;border-radius:14px;padding:16px;margin-bottom:12px}"
        ".hero-sub{font-size:12px;opacity:.9}.hero-t{font-size:19px;font-weight:800;margin:4px 0 6px}"
        ".box-ov{background:#fff;border:1px solid #bfdbfe;border-radius:12px;padding:13px;margin-bottom:12px}"
        ".ov-h{font-size:15px;font-weight:700;color:#1e3a8a;margin-bottom:8px}"
        ".ov-tip{background:#eff6ff;border-radius:8px;padding:7px 10px;font-size:12px;color:#1d4ed8;margin-bottom:9px;line-height:1.5}"
        ".ov-i{margin-bottom:7px;line-height:1.55;font-size:13.5px;color:#1e293b}.ov-s{color:#475569}"
        ".tag-ov{display:inline-block;background:#dbeafe;color:#1e40af;font-weight:600;font-size:11px;padding:1px 6px;border-radius:4px;margin-right:5px}"
        ".sec-t{font-size:15px;font-weight:700;margin:12px 4px 8px;color:#0f172a}"
        ".card{background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:13px;margin-bottom:12px}"
        ".c-top{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:4px;margin-bottom:6px}"
        ".pill-ov{background:linear-gradient(135deg,#1d4ed8,#0284c7);color:#fff;font-size:11px;font-weight:600;padding:2px 8px;border-radius:99px}"
        ".pill-cn{background:#64748b;color:#fff;font-size:11px;font-weight:600;padding:2px 8px;border-radius:99px}"
        ".meta{color:#64748b;font-size:11.5px;font-weight:600}"
        ".c-ttl{font-size:15.5px;font-weight:700;line-height:1.45;margin:4px 0 3px;color:#0f172a}"
        ".c-en{font-size:11.5px;color:#64748b;line-height:1.4;margin-bottom:7px;font-family:ui-sans-serif,system-ui,sans-serif}"
        ".c-img{width:100%;max-height:210px;object-fit:cover;display:block;border-radius:9px;margin:8px 0;background:#e2e8f0}"
        ".c-sum{background:#f8fafc;border-left:3px solid #2563eb;padding:8px 10px;border-radius:0 8px 8px 0;font-size:13.5px;color:#1e293b;line-height:1.68}"
        ".c-sum b{color:#1d4ed8}"
        ".c-lnk{text-align:right;margin-top:7px}.c-lnk a{color:#2563eb;font-size:12px;text-decoration:none}"
        ".sec-h{font-size:15px;font-weight:700;margin-bottom:6px}"
        ".q-i{padding:9px 0;border-bottom:1px dashed #e2e8f0}.q-i:last-child{border-bottom:none}"
        ".q-ttl{font-size:14px;font-weight:600;line-height:1.45}.q-ttl a{color:#0f172a;text-decoration:none}"
        ".q-src{color:#1d4ed8;font-size:12px;margin-right:5px}"
        ".q-en{font-size:11px;color:#94a3b8;margin-top:2px}"
        ".q-sum{font-size:12.5px;color:#334155;line-height:1.58;margin-top:4px}"
        ".ft{text-align:center;color:#94a3b8;font-size:11px;padding:8px 0;line-height:1.5}"
        "</style>"
    )

    while True:
        total_shown = len(featured_all) + len(quick_all)
        ov_cnt = sum(1 for x in (featured_all + quick_all) if x["is_overseas"])
        cn_cnt = total_shown - ov_cnt
        push_title = f"🌍 全球一手 AI 内参 · {date_str}{period_label}（海外{ov_cnt}条+国内{cn_cnt}条）"

        quick_rows = []
        for qt in quick_all:
            is_ov = qt["is_overseas"]
            flag = "🌍" if is_ov else "🇨🇳"
            src = html.escape(qt["source"])
            t_zh = html.escape(qt.get("title_zh") or qt["title_orig"])
            t_en = (
                f"<div class='q-en'>{html.escape(qt['title_orig'])}</div>"
                if is_ov and not has_cjk(qt["title_orig"])
                else ""
            )
            url = html.escape(qt["url"])
            s_zh = html.escape(trim_chinese_digest(qt.get("summary") or "", max_chars=145))
            quick_rows.append(
                f"<div class='q-i'>"
                f"<div class='q-ttl'><span class='q-src'>{flag} [{src}]</span><a href='{url}'>{t_zh}</a></div>"
                f"{t_en}"
                f"<div class='q-sum'>{s_zh}</div>"
                f"</div>"
            )

        quick_section = (
            f"<div class='card'><div class='sec-h'>⚡ 更多海外一手编译 & 国内要闻补充</div>{''.join(quick_rows)}</div>"
            if quick_rows
            else ""
        )

        img_count = sum(1 for x in featured_all if x.get("wechat_image"))
        body_fragment = (
            f"{css}<div class='tr-w'>"
            f"<div class='hero'>"
            f"<div class='hero-sub'>🌍 海外一手高权重 (80%+) · 原文深抓中文编译 · 配图免梯加速</div>"
            f"<div class='hero-t'>全球 AI 一手图文内参（{date_str} {period_label}）</div>"
            f"<div class='hero-sub'>{time_str} 更新｜海外捕获 {total_ov_raw} 条 + 国内 {total_dom_raw} 条 → 精选 {total_shown} 条深读 · {img_count} 张原版配图</div>"
            f"</div>"
            f"<div class='box-ov'>"
            f"<div class='ov-h'>📌 海外一手 AI 核心速览（已全中文编译，手机免梯直接读）</div>"
            f"<div class='ov-tip'>已自动深入海外英文原站提取正文并完成中文编译与原图加速镜像，无需点开外链即可通读全部核心信息。</div>"
            f"{''.join(overview_rows)}"
            f"</div>"
            f"<div class='sec-t'>🖼️ 全球一手重点图文深读（中英对照 + 原文配图）</div>"
            f"{''.join(featured_cards)}"
            f"{quick_section}"
            f"<div class='ft'>一手源：OpenAI · Google AI · Hugging Face · TechCrunch · The Verge · MIT Tech Review · MarkTechPost · Hacker News · Simon Willison（辅以少量国内重磅）</div>"
            f"</div>"
        )
        if len(body_fragment.encode("utf-8")) <= 18500 or len(quick_all) <= 1:
            break
        quick_all = quick_all[:-1]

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


def main() -> int:
    dry_run = "--dry-run" in sys.argv
    freq_file = str(ROOT_DIR / "config" / "frequency_words.txt")
    matcher = KeywordMatcher(freq_file)

    print("=== 1. 开始采集海外一手 AI 核心源（高权重）与国内补充源（低权重） ===")
    ov_items = fetch_rss_group(OVERSEAS_FIRST_HAND_FEEDS, matcher, is_overseas=True)
    dom_rss = fetch_rss_group(DOMESTIC_RSS_FEEDS, matcher, is_overseas=False)
    dom_hot = fetch_domestic_hotlists_low_weight(matcher)
    dom_items = dom_rss + dom_hot

    ov_selected, dom_selected = deduplicate_and_select(ov_items, dom_items)
    print(
        f"=== 2. 筛选完成：海外一手候选 {len(ov_items)} 条 → 精选 {len(ov_selected)} 条；"
        f"国内候选 {len(dom_items)} 条 → 低权重补充 {len(dom_selected)} 条 ==="
    )

    all_selected = ov_selected + dom_selected
    if not all_selected:
        print("当前时段无匹配 AI 资讯，跳过推送。")
        return 0

    print("=== 3. 并发深入英文/中文原网页提取核心正文与原版高清配图 ===")
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        all_selected = list(pool.map(enrich_from_source_webpage, all_selected))

    print("=== 4. 并发执行海外一手英文资讯 -> 中文深度编译与原图免梯镜像加速 ===")
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        all_selected = list(pool.map(translate_and_polish_item, all_selected))

    ov_polished = [x for x in all_selected if x["is_overseas"]]
    dom_polished = [x for x in all_selected if not x["is_overseas"]]

    cst_tz = datetime.timezone(datetime.timedelta(hours=8))
    now_cst = datetime.datetime.now(cst_tz)
    title, html_body = build_global_bilingual_html(
        ov_polished, dom_polished, len(ov_items), len(dom_items), now_cst
    )
    html_bytes = len(html_body.encode("utf-8"))
    print(f"=== 5. 全球一手双语图文 HTML 构建完成：{title}（大小 {html_bytes} 字节） ===")

    out_preview = ROOT_DIR / "output" / "latest_rich_digest.html"
    out_preview.parent.mkdir(parents=True, exist_ok=True)
    out_preview.write_text(html_body, encoding="utf-8")

    for i, it in enumerate(ov_polished[:8], 1):
        print(
            f"  [海外#{i}] [{it['source']}] {it.get('title_zh')} (EN: {it['title_orig'][:45]}) "
            f"| 图:{'有' if it.get('wechat_image') else '无'} | 中译摘要:{(it.get('summary') or '')[:65]}"
        )

    if dry_run:
        return 0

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
            "title": title,
            "content": html_body,
            "template": "html",
        },
        timeout=30,
    )
    print(f"PushPlus 响应 HTTP {resp.status_code}: {resp.text[:300]}")
    try:
        rj = resp.json()
        if rj.get("code") == 200:
            print("✅ PushPlus 全球一手 AI 图文简报推送成功！")
            return 0
        print(f"❌ PushPlus 返回异常: {rj}")
        return 1
    except Exception:
        return 0 if 200 <= resp.status_code < 300 else 1


if __name__ == "__main__":
    raise SystemExit(main())
