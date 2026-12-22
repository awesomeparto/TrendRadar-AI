# coding=utf-8
"""
AI 资讯国内直连 · 图文深度整合推送引擎 (0 成本 / 免梯子 / 微信 HTML 杂志排版)

核心解决痛点：
1. 纯国内直连：仅聚合国内主流热榜与国内优质中文科技媒体 RSS，彻底剔除需翻墙的境外链接。
2. 免点链接直接读懂：自动提取 RSS 全文核心段落、热榜 hover 导读及新闻详情页正文摘要，智能去重整合，在微信内一屏读完核心事实。
3. 图文并茂排版：提取新闻原配高清图（配合 no-referrer 兼容微信内置浏览器防盗链），通过 PushPlus HTML 模板生成公众号级图文卡片。
"""

from __future__ import annotations

import concurrent.futures
import datetime
import html
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

import requests

# 确保可以复用仓库自身的频率词解析器（保持与 config/frequency_words.txt 100% 同步）
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from trendradar.core.frequency import load_frequency_words  # noqa: E402

USER_AGENT = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Mobile/15E148 Safari/604.1"
)
DESKTOP_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

# 1. 纯国内直连科技/AI 图文 RSS 源（自带中文正文与国内 CDN 配图，免梯子秒开）
DOMESTIC_RSS_FEEDS = [
    {"id": "ithome", "name": "IT之家", "url": "https://www.ithome.com/rss/"},
    {"id": "ifanr", "name": "爱范儿", "url": "https://www.ifanr.com/feed"},
    {"id": "tmtpost", "name": "钛媒体", "url": "https://www.tmtpost.com/rss.xml"},
    {"id": "huxiu", "name": "虎嗅", "url": "https://rss.huxiu.com/"},
    {"id": "oschina", "name": "开源中国", "url": "https://www.oschina.net/news/rss"},
    {"id": "infoq", "name": "InfoQ中文", "url": "https://www.infoq.cn/feed"},
    {"id": "sspai", "name": "少数派", "url": "https://sspai.com/feed"},
]

# 2. 纯国内主流热榜平台（NewsNow 接口，全部国内直连）
DOMESTIC_HOTLISTS = [
    ("zhihu", "知乎热榜"),
    ("wallstreetcn-hot", "华尔街见闻"),
    ("cls-hot", "财联社"),
    ("thepaper", "澎湃新闻"),
    ("baidu", "百度热搜"),
    ("bilibili-hot-search", "B站热搜"),
    ("toutiao", "今日头条"),
    ("ifeng", "凤凰网"),
    ("weibo", "微博热搜"),
    ("douyin", "抖音热点"),
]

# 境外需翻墙域名黑名单（一旦链接或图片落入这些域名则自动剔除，确保国内 100% 直连）
BLOCKED_FOREIGN_DOMAINS = (
    "openai.com",
    "huggingface.co",
    "news.ycombinator.com",
    "hnrss.org",
    "techcrunch.com",
    "technologyreview.com",
    "twitter.com",
    "x.com",
    "youtube.com",
    "youtu.be",
    "reddit.com",
    "medium.com",
    "nytimes.com",
    "wsj.com",
    "bloomberg.com",
    "reuters.com",
    "theverge.com",
    "wired.com",
    "google.com",
    "blogspot.com",
    "substack.com",
    "discord.com",
    "telegram.org",
    "t.me",
)

# 常见的无意义追踪像素/表情/Logo 图片关键词过滤
BAD_IMAGE_PATTERNS = (
    "avatar",
    "logo",
    "icon",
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
    "activity-plat/static",  # B站热搜通用小火苗图标
    "common-images/",        # 爱范儿栏目通用分割条
    "s.weibo.com",
)

# 常见公众号导流/版权尾巴噪音清理
NOISE_SENTENCE_PATTERNS = [
    r"欢迎关注[^。！？\n]{0,40}[。！？]?",
    r"微信号[:：][^\s。！？\n]+",
    r"本文来自[^。！？\n]{0,40}[。！？]?",
    r"转载请联系[^。！？\n]{0,40}[。！？]?",
    r"未经允许不得转载[^。！？\n]{0,30}[。！？]?",
    r"点击查看原文[^。！？\n]{0,20}",
    r"责编[:：][^\s。！？\n]+",
    r"编辑[:：][^\s。！？\n]+",
    r"广告声明[:：][^。！？\n]{0,80}[。！？]?",
]


def is_domestic_accessible(url: str) -> bool:
    """校验 URL 是否为合法 HTTPS/HTTP 且不在境外被墙名单中"""
    if not url or not url.startswith(("http://", "https://")):
        return False
    host = (urlparse(url).hostname or "").lower()
    if not host:
        return False
    for blocked in BLOCKED_FOREIGN_DOMAINS:
        if host == blocked or host.endswith("." + blocked):
            return False
    return True


def is_usable_image(img_url: str) -> bool:
    """判断图片 URL 是否适合作为文章配图（国内直连 + 非小图标/二维码）"""
    if not is_domestic_accessible(img_url):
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
    if img_url.startswith("http://"):
        # 微信内置 WebView 优先加载 HTTPS 图片，主流国内 CDN 均支持 HTTPS
        img_url = "https://" + img_url[len("http://") :]
    return img_url


def clean_summary_text(raw_html_or_text: str, title: str = "", max_chars: int = 200) -> str:
    """将 HTML 或长文清洗并提炼出与标题最相关的核心事实摘要（跳过纯文学铺垫开头）"""
    if not raw_html_or_text:
        return ""
    text = html.unescape(raw_html_or_text)
    text = re.sub(r"</(p|div|li|h\d|br)\s*>", "\n", text, flags=re.I)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"<script[^>]*>.*?</script>", "", text, flags=re.I | re.S)
    text = re.sub(r"<style[^>]*>.*?</style>", "", text, flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", "", text)

    for pat in NOISE_SENTENCE_PATTERNS:
        text = re.sub(pat, "", text)

    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
    lines = [
        ln
        for ln in lines
        if len(ln) >= 12
        and not ln.startswith(("#", "题图来自", "图片来源", "图源：", "图源:", "文 |", "文｜", "作者 |", "作者｜"))
    ]
    if not lines:
        return ""

    # 如果是多段长文（如虎嗅/爱范儿深度稿），跳过与标题和 AI 完全无关的电影/故事引言段，定位核心事实段
    if len(lines) >= 3 and title:
        title_kws = set(re.findall(r"[a-zA-Z0-9]{2,}|[\u4e00-\u9fa5]{2}", title.lower()))
        ai_signals = ("ai", "人工智能", "模型", "大模型", "算力", "芯片", "agent", "智能体", "发布", "开源", "训练", "推理")
        start_idx = 0
        for idx, ln in enumerate(lines[:5]):
            low = ln.lower()
            hit_title = sum(1 for kw in title_kws if kw in low)
            hit_ai = any(sig in low for sig in ai_signals)
            if hit_title >= 1 or hit_ai:
                start_idx = idx
                break
        lines = lines[start_idx:]

    merged = " ".join(lines[:5]).strip()
    merged = re.sub(r"\s{2,}", " ", merged)

    clean_t = re.sub(r"\s+", "", title)
    if clean_t and len(clean_t) >= 6:
        if re.sub(r"\s+", "", merged[: len(title) + 4]).startswith(clean_t):
            merged = merged[len(title) :].lstrip(" ：:—-｜|，,。.")

    if len(merged) <= max_chars:
        return merged

    cut = merged[:max_chars]
    last_punc = max(cut.rfind("。"), cut.rfind("！"), cut.rfind("？"), cut.rfind("；"))
    if last_punc >= int(max_chars * 0.55):
        return cut[: last_punc + 1]
    return cut.rstrip("，,、 ") + "……"


def extract_first_good_image(raw_html: str, base_url: str = "") -> str:
    """从 HTML 片段中提取第一张合格的新闻配图"""
    if not raw_html:
        return ""
    unesc = html.unescape(raw_html)
    candidates = re.findall(
        r"<img[^>]+?(?:data-original|data-src|src)=[\x22\x27]([^\x22\x27]+)[\x22\x27]",
        unesc,
        flags=re.I,
    )
    for c in candidates:
        u = normalize_image_url(c, base_url)
        if is_usable_image(u):
            return u
    return ""


class KeywordMatcher:
    """复用 config/frequency_words.txt 的词组与全局过滤词"""

    def __init__(self, freq_path: str):
        self.groups, self.filter_words, self.global_filters = load_frequency_words(freq_path)

    def _match_token(self, token: Dict, text_lower: str) -> bool:
        if token.get("is_regex") and token.get("pattern"):
            return bool(token["pattern"].search(text_lower))
        w = (token.get("word") or "").lower()
        return bool(w and w in text_lower)

    def match(self, title: str, summary: str = "") -> Optional[str]:
        """返回命中的分类名称；未命中或被过滤则返回 None（优先用标题匹配确保高精准度）"""
        if not title:
            return None
        title_lower = title.lower()
        combined_lower = f"{title}\n{summary[:120]}".lower()

        # 全局过滤词
        for gf in self.global_filters:
            if isinstance(gf, dict):
                if self._match_token(gf, combined_lower):
                    return None
            elif isinstance(gf, str) and gf.lower() in combined_lower:
                return None

        # 逐组匹配（主要匹配标题，确保不会把正文偶然提到某个词的无关文章误抓进来）
        for grp in self.groups:
            required = grp.get("required", [])
            normal = grp.get("normal", [])
            if required and not all(self._match_token(r, title_lower) for r in required):
                continue
            if normal and not any(self._match_token(n, title_lower) for n in normal):
                continue
            if not required and not normal:
                continue
            return grp.get("display_name") or grp.get("group_key") or "AI 动态"
        return None


def fetch_domestic_rss(matcher: KeywordMatcher) -> List[Dict]:
    """抓取国内科技媒体 RSS，提取标题、正文摘要与原配大图"""
    results: List[Dict] = []
    cutoff = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=36)

    def _fetch_one(feed: Dict) -> List[Dict]:
        items_out = []
        try:
            resp = requests.get(
                feed["url"],
                headers={"User-Agent": DESKTOP_UA, "Accept": "application/rss+xml,application/xml,text/xml,*/*"},
                timeout=10,
            )
            if resp.status_code != 200:
                print(f"[RSS] {feed['name']} HTTP {resp.status_code}，跳过")
                return []
            root = ET.fromstring(resp.content)
        except Exception as e:
            print(f"[RSS] {feed['name']} 跳过: {e}")
            return []

        ns = {"content": "http://purl.org/rss/1.0/modules/content/", "atom": "http://www.w3.org/2005/Atom"}
        raw_items = root.findall(".//item")
        if not raw_items:
            raw_items = root.findall(".//atom:entry", ns)

        for idx, it in enumerate(raw_items[:35]):
            title_el = it.find("title")
            if title_el is None:
                title_el = it.find("atom:title", ns)
            title = html.unescape((title_el.text or "") if title_el is not None else "").strip()
            title = re.sub(r"\s+", " ", title)
            if not title:
                continue

            link = ""
            link_el = it.find("link")
            if link_el is not None:
                link = (link_el.text or link_el.attrib.get("href") or "").strip()
            else:
                atom_link = it.find("atom:link", ns)
                if atom_link is not None:
                    link = (atom_link.attrib.get("href") or "").strip()
            if not is_domestic_accessible(link):
                continue

            # 取最丰富的正文 HTML（content:encoded 优先于 description）
            encoded_el = it.find("content:encoded", ns)
            desc_el = it.find("description")
            if desc_el is None:
                desc_el = it.find("atom:summary", ns) or it.find("atom:content", ns)

            raw_body = ""
            if encoded_el is not None and encoded_el.text:
                raw_body = encoded_el.text
            elif desc_el is not None and desc_el.text:
                raw_body = desc_el.text

            category = matcher.match(title)
            if not category:
                continue

            img_url = extract_first_good_image(raw_body, link)
            if not img_url:
                enc = it.find("enclosure")
                if enc is not None and "image" in (enc.attrib.get("type") or ""):
                    cand = normalize_image_url(enc.attrib.get("url", ""), link)
                    if is_usable_image(cand):
                        img_url = cand

            summary = clean_summary_text(raw_body, title=title, max_chars=195)
            items_out.append(
                {
                    "title": title,
                    "url": link,
                    "source": feed["name"],
                    "source_type": "rss",
                    "category": category,
                    "summary": summary,
                    "image": img_url,
                    "rank": idx + 1,
                    "hot_badge": f"{feed['name']}精选",
                    "score": 85 - min(idx, 20) + (15 if img_url else 0) + (10 if len(summary) > 60 else 0),
                }
            )
        print(f"[RSS] {feed['name']}: 命中 {len(items_out)} 条 AI 资讯")
        return items_out

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        for chunk in pool.map(_fetch_one, DOMESTIC_RSS_FEEDS):
            results.extend(chunk)
    return results


def fetch_domestic_hotlists(matcher: KeywordMatcher) -> List[Dict]:
    """抓取国内 10 大主流热榜，提取标题、排名、热度与自带 hover 摘要"""
    results: List[Dict] = []

    def _fetch_platform(item_pair: Tuple[str, str]) -> List[Dict]:
        pid, pname = item_pair
        out = []
        try:
            resp = requests.get(
                f"https://newsnow.busiyi.world/api/s?id={pid}",
                headers={"User-Agent": DESKTOP_UA, "Accept": "application/json"},
                timeout=10,
            )
            if resp.status_code != 200:
                return []
            data = resp.json()
            items = data.get("items") or []
        except Exception as e:
            print(f"[热榜] {pname} 抓取跳过: {e}")
            return []

        for rank_idx, entry in enumerate(items[:30], 1):
            title = str(entry.get("title") or "").strip()
            url = str(entry.get("url") or entry.get("mobileUrl") or "").strip()
            if not title or not is_domestic_accessible(url):
                continue

            category = matcher.match(title)
            if not category:
                continue

            extra = entry.get("extra") if isinstance(entry.get("extra"), dict) else {}
            hover = clean_summary_text(str(extra.get("hover") or ""), title=title, max_chars=195)
            hot_info = str(extra.get("info") or "").strip()
            icon_img = normalize_image_url(str(extra.get("icon") or ""), url)
            img_url = icon_img if is_usable_image(icon_img) else ""

            badge = f"{pname} #{rank_idx}"
            if hot_info:
                badge += f" · {hot_info}"

            out.append(
                {
                    "title": title,
                    "url": url,
                    "source": pname,
                    "source_type": "hotlist",
                    "category": category,
                    "summary": hover,
                    "image": img_url,
                    "rank": rank_idx,
                    "hot_badge": badge,
                    "score": (100 - min(rank_idx * 2, 50)) + (12 if hover else 0) + (10 if img_url else 0),
                }
            )
        print(f"[热榜] {pname}: 命中 {len(out)} 条 AI 热点")
        return out

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        for chunk in pool.map(_fetch_platform, DOMESTIC_HOTLISTS):
            results.extend(chunk)
    return results


def enrich_item_from_webpage(item: Dict) -> Dict:
    """对缺少摘要或配图的重点条目，访问国内原网页补齐正文导读与 og:image 首图"""
    need_summary = len(item.get("summary") or "") < 45
    need_image = not item.get("image")
    if not need_summary and not need_image:
        return item

    url = item.get("url", "")
    # 搜索结果页（如百度 s?wd=、微博 s.weibo.com、B站 search）不适合直接抓单篇正文
    host = (urlparse(url).hostname or "").lower()
    if any(k in url for k in ("baidu.com/s?", "search.bilibili.com", "s.weibo.com", "douyin.com/hot")):
        return item

    try:
        resp = requests.get(
            url,
            headers={"User-Agent": USER_AGENT, "Accept-Language": "zh-CN,zh;q=0.9"},
            timeout=6,
            allow_redirects=True,
        )
        if resp.status_code != 200 or not is_domestic_accessible(resp.url):
            return item
        # 自动识别 UTF-8 / GBK
        resp.encoding = resp.apparent_encoding or "utf-8"
        page = resp.text[:180000]
    except Exception:
        return item

    if need_image:
        og_matches = re.findall(
            r"<meta[^>]+property=[\x22\x27]og:image[\x22\x27][^>]+content=[\x22\x27]([^\x22\x27]+)[\x22\x27]",
            page,
            flags=re.I,
        ) or re.findall(
            r"<meta[^>]+content=[\x22\x27]([^\x22\x27]+)[\x22\x27][^>]+property=[\x22\x27]og:image[\x22\x27]",
            page,
            flags=re.I,
        )
        for cand in og_matches:
            u = normalize_image_url(cand, resp.url)
            if is_usable_image(u):
                item["image"] = u
                break
        if not item.get("image"):
            # 尝试提取 <article> 区域第一张大图
            art_match = re.search(r"<article[^>]*>(.*?)</article>", page, flags=re.I | re.S)
            if art_match:
                u = extract_first_good_image(art_match.group(1), resp.url)
                if u:
                    item["image"] = u

    if need_summary:
        desc_matches = re.findall(
            r"<meta[^>]+(?:name|property)=[\x22\x27](?:og:)?description[\x22\x27][^>]+content=[\x22\x27]([^\x22\x27]+)[\x22\x27]",
            page,
            flags=re.I,
        ) or re.findall(
            r"<meta[^>]+content=[\x22\x27]([^\x22\x27]+)[\x22\x27][^>]+(?:name|property)=[\x22\x27](?:og:)?description[\x22\x27]",
            page,
            flags=re.I,
        )
        meta_desc = clean_summary_text(desc_matches[0], title=item["title"], max_chars=190) if desc_matches else ""

        # 提取正文长段落
        raw_paras = re.findall(r"<p[^>]*>(.*?)</p>", page, flags=re.I | re.S)
        good_paras = []
        for rp in raw_paras:
            cp = clean_summary_text(rp, title=item["title"], max_chars=220)
            if (
                len(cp) >= 35
                and "ICP备" not in cp
                and "版权所有" not in cp
                and "首页" not in cp[:15]
                and "客户端" not in cp[:20]
            ):
                good_paras.append(cp)
            if len(" ".join(good_paras)) >= 190:
                break

        para_desc = clean_summary_text(" ".join(good_paras), title=item["title"], max_chars=195)
        best = para_desc if len(para_desc) > len(meta_desc) else meta_desc
        if len(best) >= 25:
            item["summary"] = best

    return item


def _title_tokens(title: str) -> set:
    """用于相似事件合并去重的字符二元组集合"""
    cleaned = re.sub(r"[^\u4e00-\u9fa5a-zA-Z0-9]", "", title.lower())
    if len(cleaned) < 4:
        return {cleaned}
    return {cleaned[i : i + 2] for i in range(len(cleaned) - 1)}


def deduplicate_and_merge(items: List[Dict]) -> List[Dict]:
    """跨平台同一 AI 事件自动合并去重：保留摘要最详实、带配图的版本，并聚合多平台热度标签"""
    # 优先将有图、有长摘要、高排名的条目排在前面作为主条目
    sorted_items = sorted(
        items,
        key=lambda x: (
            1 if x.get("image") else 0,
            1 if len(x.get("summary") or "") >= 50 else 0,
            x.get("score", 0),
        ),
        reverse=True,
    )

    merged: List[Dict] = []
    token_cache: List[set] = []

    for it in sorted_items:
        toks = _title_tokens(it["title"])
        dup_idx = None
        for idx, existing_toks in enumerate(token_cache):
            if not toks or not existing_toks:
                continue
            overlap = len(toks & existing_toks) / min(len(toks), len(existing_toks))
            if overlap >= 0.62:
                dup_idx = idx
                break

        if dup_idx is None:
            it["platforms"] = [it["source"]]
            merged.append(it)
            token_cache.append(toks)
        else:
            primary = merged[dup_idx]
            if it["source"] not in primary["platforms"]:
                primary["platforms"].append(it["source"])
            if not primary.get("image") and it.get("image"):
                primary["image"] = it["image"]
            if len(it.get("summary") or "") > len(primary.get("summary") or ""):
                primary["summary"] = it["summary"]
            primary["score"] = max(primary.get("score", 0), it.get("score", 0)) + 8

    # 最终按综合重要度排序（多平台热议 + 有图有深度摘要优先）
    for m in merged:
        m["final_score"] = (
            m.get("score", 0)
            + (len(m.get("platforms", [])) - 1) * 15
            + (18 if m.get("image") else 0)
            + (15 if len(m.get("summary") or "") >= 50 else 0)
        )
    merged.sort(key=lambda x: x["final_score"], reverse=True)
    return merged


def build_magazine_html(items: List[Dict], now_cst: datetime.datetime) -> Tuple[str, str]:
    """构建适合微信阅读的图文并茂 HTML 简报（紧凑 CSS 类名，单条 <15KB，避免 PushPlus 超限或拆分）"""
    hour = now_cst.hour
    period_label = "早报" if hour < 11 else ("午报" if hour < 17 else "晚报")
    date_str = now_cst.strftime("%m月%d日")
    time_str = now_cst.strftime("%H:%M")

    # 挑选前 7 条重点图文深读（优先带配图与完整摘要的资讯）
    with_img = [x for x in items if x.get("image") and len(x.get("summary") or "") >= 30]
    without_img_rich = [x for x in items if x not in with_img and len(x.get("summary") or "") >= 30]
    featured = (with_img[:7] + without_img_rich[: max(0, 7 - len(with_img[:7]))])[:7]
    featured_set = {id(x) for x in featured}

    # 其余高价值资讯归入底部「更多 AI 动态速读」（带完整摘要，最多 7 条）
    quick_items = [x for x in items if id(x) not in featured_set and len(x.get("summary") or "") >= 15][:7]
    if len(quick_items) < 5:
        extra_q = [x for x in items if id(x) not in featured_set and x not in quick_items]
        quick_items.extend(extra_q[: 6 - len(quick_items)])

    shown_count = len(featured) + len(quick_items)
    push_title = f"AI 图文内参 · {date_str}{period_label}（精选{shown_count}条）"

    # 统计本期热点分类分布，生成顶部「全网态势整合综述」
    cat_counts: Dict[str, int] = {}
    for it in items:
        c = it.get("category") or "AI 综合动态"
        cat_counts[c] = cat_counts.get(c, 0) + 1
    top_cats = sorted(cat_counts.items(), key=lambda kv: kv[1], reverse=True)[:4]
    cat_summary_str = "、".join(f"「{html.escape(k)}」({v}条)" for k, v in top_cats)

    # 顶部「30 秒一屏核心整合」要点（取前 5 条浓缩核心事实）
    overview_lis = []
    for idx, ov in enumerate(items[:5], 1):
        cat = html.escape(ov["category"])
        t = html.escape(ov["title"])
        short_s = clean_summary_text(ov.get("summary") or "", title=ov["title"], max_chars=75)
        short_html = f"<span class='ov-s'> — {html.escape(short_s)}</span>" if short_s else ""
        overview_lis.append(
            f"<div class='ov-i'><span class='tag-sm'>{idx}. {cat}</span><b>{t}</b>{short_html}</div>"
        )

    # 中部「精选图文深度解读」卡片
    featured_cards = []
    for idx, ft in enumerate(featured, 1):
        cat = html.escape(ft["category"])
        t = html.escape(ft["title"])
        url = html.escape(ft["url"])
        plats = " · ".join(ft.get("platforms", [ft["source"]])[:3])
        plat_badge = f"🔥 {html.escape(plats)}" if len(ft.get("platforms", [])) > 1 else html.escape(ft["hot_badge"])
        summary_txt = ft.get("summary") or "国内平台热议话题，下方提供国内免梯直连链接。"
        summary_html = html.escape(summary_txt)

        img_block = ""
        if ft.get("image"):
            img_src = html.escape(ft["image"])
            img_block = f"<img class='c-img' src='{img_src}' referrerpolicy='no-referrer' alt='{t}' />"

        featured_cards.append(
            f"<div class='card'>"
            f"<div class='c-top'><span class='pill'>{cat}</span><span class='meta'>{plat_badge}</span></div>"
            f"<div class='c-ttl'>{idx}. {t}</div>"
            f"{img_block}"
            f"<div class='c-sum'><b>核心内容整合：</b>{summary_html}</div>"
            f"<div class='c-lnk'><a href='{url}'>查看国内原文（免梯直连） →</a></div>"
            f"</div>"
        )

    # 底部「更多全网 AI 动态速读（均附摘要）」
    quick_blocks = []
    for qt in quick_items:
        cat = html.escape(qt["category"])
        t = html.escape(qt["title"])
        url = html.escape(qt["url"])
        plats = " · ".join(qt.get("platforms", [qt["source"]])[:3])
        s_txt = qt.get("summary") or ""
        s_block = f"<div class='q-sum'>{html.escape(s_txt)}</div>" if s_txt else ""
        quick_blocks.append(
            f"<div class='q-i'>"
            f"<div class='q-ttl'><span class='q-cat'>[{cat}]</span><a href='{url}'>{t}</a></div>"
            f"{s_block}"
            f"<div class='q-meta'>来源：{html.escape(plats)}</div>"
            f"</div>"
        )

    quick_section = (
        f"<div class='card'><div class='sec-h'>⚡ 更多国内 AI 动态速读（含摘要）</div>{''.join(quick_blocks)}</div>"
        if quick_blocks
        else ""
    )

    img_count = sum(1 for x in featured if x.get("image"))
    css = (
        "<meta name='referrer' content='no-referrer'>"
        "<style>"
        ".tr-w{max-width:640px;margin:0 auto;padding:8px;background:#f1f5f9;"
        "font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;color:#0f172a}"
        ".hero{background:linear-gradient(135deg,#1e1b4b,#312e81 58%,#0284c7);color:#fff;border-radius:14px;padding:16px;margin-bottom:12px}"
        ".hero-sub{font-size:12px;opacity:.88}.hero-t{font-size:19px;font-weight:800;margin:4px 0 6px}"
        ".box-ov{background:#fff;border:1px solid #c7d2fe;border-radius:12px;padding:13px;margin-bottom:12px}"
        ".trend-bar{background:#eef2ff;border-radius:8px;padding:8px 10px;font-size:12.5px;color:#3730a3;line-height:1.55;margin-bottom:10px}"
        ".ov-h{font-size:15px;font-weight:700;color:#312e81;margin-bottom:8px}"
        ".ov-i{margin-bottom:7px;line-height:1.55;font-size:13.5px;color:#1e293b}.ov-s{color:#475569}"
        ".tag-sm{display:inline-block;background:#e0e7ff;color:#3730a3;font-weight:600;font-size:11px;padding:1px 6px;border-radius:4px;margin-right:5px}"
        ".sec-t{font-size:15px;font-weight:700;margin:12px 4px 8px;color:#0f172a}"
        ".card{background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:13px;margin-bottom:12px}"
        ".c-top{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:4px;margin-bottom:6px}"
        ".pill{background:linear-gradient(135deg,#4f46e5,#0ea5e9);color:#fff;font-size:11px;font-weight:600;padding:2px 8px;border-radius:99px}"
        ".meta{color:#64748b;font-size:11.5px}"
        ".c-ttl{font-size:15.5px;font-weight:700;line-height:1.45;margin:4px 0 8px;color:#0f172a}"
        ".c-img{width:100%;max-height:205px;object-fit:cover;display:block;border-radius:9px;margin:8px 0;background:#f1f5f9}"
        ".c-sum{background:#f8fafc;border-left:3px solid #6366f1;padding:8px 10px;border-radius:0 8px 8px 0;font-size:13.5px;color:#334155;line-height:1.65}"
        ".c-sum b{color:#4338ca}"
        ".c-lnk{text-align:right;margin-top:7px}.c-lnk a{color:#4f46e5;font-size:12px;text-decoration:none}"
        ".sec-h{font-size:15px;font-weight:700;margin-bottom:6px}"
        ".q-i{padding:9px 0;border-bottom:1px dashed #e2e8f0}.q-i:last-child{border-bottom:none}"
        ".q-ttl{font-size:14px;font-weight:600;line-height:1.45}.q-ttl a{color:#0f172a;text-decoration:none}"
        ".q-cat{color:#0284c7;font-size:12px;margin-right:4px}"
        ".q-sum{font-size:12.5px;color:#475569;line-height:1.55;margin-top:4px}"
        ".q-meta{font-size:11px;color:#94a3b8;margin-top:3px}"
        ".ft{text-align:center;color:#94a3b8;font-size:11px;padding:8px 0}"
        "</style>"
    )

    body_fragment = (
        f"{css}<div class='tr-w'>"
        f"<div class='hero'>"
        f"<div class='hero-sub'>🤖 纯国内直连 · 免点外链 · 图文整合内参</div>"
        f"<div class='hero-t'>AI 热点图文简报（{date_str} {period_label}）</div>"
        f"<div class='hero-sub'>{time_str} 更新｜全网捕获 {len(items)} 条动态 → 精选 {shown_count} 条深读 · {img_count} 张配图</div>"
        f"</div>"
        f"<div class='box-ov'>"
        f"<div class='ov-h'>📊 今日 AI 态势整合综述（一屏读懂，无需点开网页）</div>"
        f"<div class='trend-bar'><b>全网焦点分布：</b>本期扫描 17 个国内科技媒体与主流热榜，AI 讨论热度主要集中在 {cat_summary_str}。以下为您提炼核心事实：</div>"
        f"{''.join(overview_lis)}"
        f"</div>"
        f"<div class='sec-t'>🖼️ 重点 AI 资讯图文深读</div>"
        f"{''.join(featured_cards)}"
        f"{quick_section}"
        f"<div class='ft'>数据源：IT之家 · 爱范儿 · 钛媒体 · 虎嗅 · 开源中国 · InfoQ · 华尔街见闻 · 财联社 · 知乎（全部国内免梯直连）</div>"
        f"</div>"
    )
    return push_title, body_fragment


def resolve_pushplus_token() -> str:
    """从环境变量或已配置的 GitHub Secret GENERIC_WEBHOOK_TEMPLATE 中安全提取 PushPlus Token"""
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

    print("=== 1. 开始采集纯国内科技/AI 图文 RSS 与 10 大国内热榜 ===")
    rss_items = fetch_domestic_rss(matcher)
    hot_items = fetch_domestic_hotlists(matcher)

    merged = deduplicate_and_merge(rss_items + hot_items)
    print(f"=== 2. 跨平台去重合并后共 {len(merged)} 条独立 AI 资讯 ===")

    if not merged:
        print("当前时段暂无匹配的 AI 资讯，跳过推送。")
        return 0

    # 对前 12 条高优先级资讯并发补齐原网页正文摘要与首图（确保条条有摘要、重点有配图）
    top_candidates = merged[:12]
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        enriched_top = list(pool.map(enrich_item_from_webpage, top_candidates))
    merged[:12] = enriched_top

    # 重新按是否有图+完整摘要微调前排顺序
    merged = deduplicate_and_merge(merged)

    cst_tz = datetime.timezone(datetime.timedelta(hours=8))
    now_cst = datetime.datetime.now(cst_tz)
    title, html_body = build_magazine_html(merged, now_cst)
    html_bytes = len(html_body.encode("utf-8"))
    print(f"=== 3. 图文 HTML 简报构建完成：{title}（大小 {html_bytes} 字节） ===")

    out_preview = ROOT_DIR / "output" / "latest_rich_digest.html"
    out_preview.parent.mkdir(parents=True, exist_ok=True)
    out_preview.write_text(html_body, encoding="utf-8")
    print(f"本地预览已保存: {out_preview}")

    if dry_run:
        for i, it in enumerate(merged[:8], 1):
            print(
                f"  [{i}] [{it['category']}] {it['title']} | 来源:{','.join(it.get('platforms',[it['source']]))} "
                f"| 配图:{'有' if it.get('image') else '无'} | 摘要({len(it.get('summary') or '')}字): {(it.get('summary') or '')[:70]}"
            )
        return 0

    token = resolve_pushplus_token()
    if not token:
        print("错误：未找到 PushPlus Token（请检查 GENERIC_WEBHOOK_TEMPLATE 或 PUSHPLUS_TOKEN Secret）")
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
            print("✅ PushPlus 图文简报推送成功！")
            return 0
        print(f"❌ PushPlus 业务返回异常: {rj}")
        return 1
    except Exception:
        return 0 if 200 <= resp.status_code < 300 else 1


if __name__ == "__main__":
    raise SystemExit(main())
