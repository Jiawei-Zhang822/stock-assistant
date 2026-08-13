from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import hashlib
import json
import os
from pathlib import Path
import re
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from tavily import TavilyClient


@dataclass
class Event:
    title: str
    published_at: str
    source: str
    source_type: str
    url: str
    asset_ticker: str
    event_type: str
    summary: str
    primary_source: str = ""
    supporting_sources: list[str] | None = None
    relevance_level: str = ""
    relevance_reason: str = ""
    importance_score: int = 0
    raw_content: str = ""
    cleaned_content: str = ""
    cleaning_warning: str = ""


@dataclass
class EventSourceConfig:
    name: str
    source_type: str
    asset_ticker: str
    url: str
    parser: str
    optional: bool = False


@dataclass
class EventSourceStatus:
    name: str
    success: bool
    message: str


@dataclass
class EventFetchResult:
    events: list[Event]
    source_statuses: list[EventSourceStatus]


EVENT_SOURCE_CONFIGS = {
    "601899": [
        EventSourceConfig(
            name="紫金矿业官网 A股公告",
            source_type="company",
            asset_ticker="601899",
            url="https://www.zjky.cn/investor/Agu.jsp",
            parser="zijin_official",
        ),
        EventSourceConfig(
            name="紫金矿业官网 H股公告",
            source_type="company",
            asset_ticker="02899",
            url="https://www.zjky.cn/investor/Hgu.jsp",
            parser="zijin_official",
        ),
        EventSourceConfig(
            name="上海证券交易所公告",
            source_type="exchange",
            asset_ticker="601899",
            url="",
            parser="not_available_yet",
            optional=True,
        ),
        EventSourceConfig(
            name="港交所披露易公告",
            source_type="exchange",
            asset_ticker="02899",
            url="",
            parser="not_available_yet",
            optional=True,
        ),
        EventSourceConfig(
            name="高质量新闻发现层（白名单媒体搜索）",
            source_type="news",
            asset_ticker="601899/02899",
            url="",
            parser="tavily_news",
            optional=True,
        ),
    ]
}


NEWS_SOURCE_WHITELIST = {
    "reuters.com": "Reuters",
    "cls.cn": "财联社",
    "stcn.com": "证券时报",
    "cnstock.com": "上海证券报",
    "yicai.com": "第一财经",
}


NEWS_DISCOVERY_QUERIES = [
    (
        "紫金矿业 OR Zijin Mining OR (紫金 铜) OR (紫金 黄金) OR "
        "(紫金 矿山) OR (紫金 并购) OR (紫金 刚果)"
    ),
]


NEWS_DISCOVERY_DAYS = 7
NEWS_MAX_RAW_RESULTS = 8
MIN_COMPANY_EVENT_SCORE = 70
MIN_CORE_DRIVER_EVENT_SCORE = 50
EVENT_CACHE_PATH = Path(".cache/events_cache.json")
CONTENT_CLEANING_VERSION = 2
EVENT_PROCESSING_VERSION = 2
LAST_TAVILY_USAGE = None
LAST_EVENT_PIPELINE_AUDIT = []


EVENT_TYPE_KEYWORDS = {
    "country_policy": ["刚果", "税收", "出口", "监管", "许可证", "政策", "congo", "tax", "export", "permit", "policy"],
    "acquisition_asset": ["收购", "并购", "项目权益", "增持", "出售资产", "acquisition", "stake"],
    "dividend_financing": ["分红", "股息", "利润分配", "权益分派", "增发", "发债", "债券"],
    "production_cost": ["产量", "销量", "成本", "单位成本", "production", "cost"],
    "mine_operation": ["投产", "扩产", "停产", "事故", "运营变化", "mine", "accident", "halt", "restart"],
    "earnings": ["业绩", "利润", "财报", "现金流", "预增", "预减", "盈利", "profit", "earnings", "cash flow"],
    "regulatory_legal": ["诉讼", "处罚", "监管", "法律意见", "律师", "lawsuit", "fine", "regulator"],
}


IMPORTANT_KEYWORDS = [
    "业绩",
    "利润",
    "预增",
    "现金流",
    "收购",
    "并购",
    "矿山",
    "项目权益",
    "增持",
    "出售资产",
    "投产",
    "扩产",
    "停产",
    "事故",
    "刚果",
    "税收",
    "出口",
    "许可证",
    "分红",
    "股息",
    "利润分配",
    "权益分派",
    "增发",
    "发债",
    "债券",
    "诉讼",
    "处罚",
]


LOW_IMPORTANCE_KEYWORDS = [
    "月报表",
    "董事会临时会议决议",
    "股东会决议",
    "制度",
    "自然相关财务披露工作报告",
    "法律意见书",
    "暂停办理H股股份过户登记手续",
    "暂停办理H股股份过户登记",
    "派付",
    "利润分配方案",
    "中期利润分配方案",
    "中期股息",
    "股息（更新）",
    "中期股息（更新）",
    "可换股债券转换价调整",
    "转换价调整",
]


HIGH_IMPORTANCE_PATTERNS = [
    ["业绩", "预增"],
    ["业绩", "预减"],
    ["利润", "增长"],
    ["收购"],
    ["终止收购"],
    ["认购", "股权"],
    ["取得", "股权"],
    ["出售资产"],
    ["矿山", "投产"],
    ["矿山", "停产"],
    ["扩产"],
    ["事故"],
    ["刚果", "政策"],
    ["刚果", "税收"],
    ["刚果", "出口"],
    ["铜矿", "禁止出口"],
    ["钴", "出口"],
    ["精矿", "出口"],
    ["许可证"],
    ["增发", "融资"],
    ["发债", "融资"],
    ["zijin", "acquisition"],
    ["zijin", "stake"],
    ["zijin", "profit"],
    ["zijin", "production"],
    ["congo", "mining", "tax"],
    ["congo", "mining", "export"],
    ["congo", "copper", "policy"],
    ["congo", "copper", "export"],
    ["copper", "concentrate"],
    ["cobalt", "concentrate"],
    ["copper", "cobalt", "ban"],
    ["copper", "mine", "accident"],
    ["gold", "supply"],
    ["copper", "supply"],
]


def fetch_recent_important_events(
    core_ticker: str = "601899",
    days: int = 30,
    limit: int = 3,
    profile=None,
) -> EventFetchResult:
    global LAST_EVENT_PIPELINE_AUDIT
    LAST_EVENT_PIPELINE_AUDIT = []
    configs = profile.event_sources if profile is not None else EVENT_SOURCE_CONFIGS[core_ticker]
    news_queries = profile.news_queries if profile is not None else NEWS_DISCOVERY_QUERIES
    news_days = profile.news_days if profile is not None else NEWS_DISCOVERY_DAYS
    cutoff_date = datetime.now() - timedelta(days=days)
    all_events = []
    statuses = []

    for config in configs:
        try:
            events = _fetch_events_from_source(config, cutoff_date, news_queries, news_days, profile)
            all_events.extend(events)
            message = f"获取 {len(events)} 条重要事件"
            if config.parser == "tavily_news" and LAST_TAVILY_USAGE:
                credits = LAST_TAVILY_USAGE.get("credits", "API未返回")
                message = f"{message}，Tavily credits: {credits}"
            statuses.append(EventSourceStatus(config.name, True, message))
        except Exception as error:
            statuses.append(EventSourceStatus(config.name, False, str(error)))

    live_events = _filter_events_by_relevance(all_events, profile)
    _update_event_cache(live_events)
    cached_events = _load_cached_events(cutoff_date, profile)
    important_events = _dedupe_events(live_events + cached_events)
    important_events.sort(key=_event_sort_key, reverse=True)
    final_events = important_events[:limit]
    _mark_final_event_audit(final_events, important_events)

    return EventFetchResult(
        events=final_events,
        source_statuses=statuses,
    )


def fetch_recent_important_events_cache_first(
    core_ticker: str = "601899",
    days: int = 30,
    limit: int = 3,
    profile=None,
) -> EventFetchResult:
    global LAST_EVENT_PIPELINE_AUDIT
    LAST_EVENT_PIPELINE_AUDIT = []
    cutoff_date = datetime.now() - timedelta(days=days)
    cached_events = _load_cached_events(cutoff_date, profile)
    cached_events = _filter_events_by_relevance(cached_events, profile)
    cached_events = _dedupe_events(cached_events)
    cached_events.sort(key=_event_sort_key, reverse=True)
    final_events = cached_events[:limit]
    if final_events:
        _mark_final_event_audit(final_events, cached_events)
        return EventFetchResult(
            events=final_events,
            source_statuses=[
                EventSourceStatus("本地已验证事件缓存", True, f"使用 {len(final_events)} 条已验证事件缓存")
            ],
        )

    return fetch_recent_important_events(
        core_ticker=core_ticker,
        days=days,
        limit=limit,
        profile=profile,
    )


def _event_sort_key(event: Event) -> tuple[int, int, str]:
    return (
        _relevance_priority(event.relevance_level),
        event.importance_score,
        event.published_at,
    )


def _relevance_priority(relevance_level: str) -> int:
    if relevance_level == "company_direct":
        return 3
    if relevance_level == "core_driver":
        return 2
    return 1


def _fetch_events_from_source(
    config: EventSourceConfig,
    cutoff_date: datetime,
    news_queries: list[str],
    news_days: int,
    profile=None,
) -> list[Event]:
    if config.parser == "zijin_official":
        return _fetch_zijin_official_events(config, cutoff_date)

    if config.parser == "tavily_news":
        return _fetch_tavily_news_events(config, cutoff_date, news_queries, news_days, profile)

    if config.parser == "not_available_yet":
        raise RuntimeError("可选备用来源暂未接入稳定免登录直连接口，已跳过")

    raise ValueError(f"未知事件来源解析器: {config.parser}")


def _fetch_zijin_official_events(
    config: EventSourceConfig,
    cutoff_date: datetime,
) -> list[Event]:
    session = requests.Session()
    session.trust_env = False
    response = session.get(config.url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")
    events = []

    for link in soup.find_all("a"):
        text = " ".join(link.get_text(" ", strip=True).split())
        href = link.get("href") or ""

        if not text or ".pdf" not in href.lower():
            continue

        published_at = _extract_date(text)
        if published_at is None or published_at < cutoff_date:
            continue

        title = _extract_title(text)
        if not _is_important_title(title):
            continue

        event_type = _classify_event_type(title)
        relevance_level, relevance_reason = _official_relevance(config, title, event_type)
        importance_score = _calculate_importance_score(
            source_type=config.source_type,
            event_type=event_type,
            relevance_level=relevance_level,
            source_name=config.name,
            title=title,
            summary=_build_summary(title, event_type),
            summary_reliable=True,
            is_new=True,
        )
        summary = _build_summary(title, event_type)
        events.append(
            Event(
                title=title,
                published_at=published_at.strftime("%Y-%m-%d"),
                source=config.name,
                source_type=config.source_type,
                url=urljoin(config.url, href),
                asset_ticker=config.asset_ticker,
                event_type=event_type,
                summary=summary,
                primary_source=config.name,
                supporting_sources=[],
                relevance_level=relevance_level,
                relevance_reason=relevance_reason,
                importance_score=importance_score,
            )
        )

    return events


def _fetch_tavily_news_events(
    config: EventSourceConfig,
    cutoff_date: datetime,
    news_queries: list[str],
    news_days: int,
    profile=None,
) -> list[Event]:
    global LAST_TAVILY_USAGE
    LAST_TAVILY_USAGE = None

    load_dotenv(".env")
    api_key = os.getenv("TAVILY_API_KEY")
    if not api_key or api_key == "your_api_key_here":
        raise RuntimeError("外部新闻发现暂不可用：未配置 TAVILY_API_KEY")

    client = TavilyClient(api_key=api_key)
    events = []

    for query in news_queries:
        try:
            response = client.search(
                query=query,
                topic="news",
                days=news_days,
                max_results=NEWS_MAX_RAW_RESULTS,
                include_domains=list(NEWS_SOURCE_WHITELIST.keys()),
                include_answer=False,
                include_raw_content=False,
                include_usage=True,
                search_depth="basic",
                timeout=30,
            )
        except Exception as error:
            raise RuntimeError(f"外部新闻发现暂不可用：{type(error).__name__}") from error

        LAST_TAVILY_USAGE = response.get("usage")

        for article in response.get("results", []):
            title = article.get("title", "").strip()
            original_url = article.get("url", "").strip()
            url = _canonical_news_url(original_url)
            audit_record = _new_audit_record(title, original_url, url)
            published_at = _parse_tavily_date(
                article.get("published_date") or article.get("published_at") or ""
            )
            article_domain = urlparse(url).netloc
            source_name = _news_source_name(article_domain, url)
            audit_record["source"] = source_name

            if not title or not url or published_at is None:
                audit_record["exclusion_reason"] = "missing_title_url_or_date"
                LAST_EVENT_PIPELINE_AUDIT.append(audit_record)
                continue

            if published_at < cutoff_date:
                audit_record["exclusion_reason"] = "outside_time_window"
                LAST_EVENT_PIPELINE_AUDIT.append(audit_record)
                continue

            if source_name is None:
                audit_record["exclusion_reason"] = "source_not_whitelisted"
                LAST_EVENT_PIPELINE_AUDIT.append(audit_record)
                continue

            raw_content = article.get("raw_content") or article.get("content") or ""
            cleaned_content, cleaning_warning = clean_article_content(raw_content, title)
            analysis_content = _content_for_analysis(raw_content, cleaned_content, cleaning_warning)
            audit_record["content_fetch"] = "passed" if raw_content else "failed"
            audit_record["cleaning_warning"] = cleaning_warning
            audit_record["raw_content_length"] = len(raw_content)
            audit_record["cleaned_content_length"] = len(cleaned_content)
            if not _is_important_news_title(title, analysis_content):
                audit_record["exclusion_reason"] = "importance_keywords_not_matched"
                LAST_EVENT_PIPELINE_AUDIT.append(audit_record)
                continue

            relevance_level, relevance_reason = _news_relevance_to_profile(title, analysis_content, profile)
            audit_record["relevance_level"] = relevance_level
            audit_record["relevance_reason"] = relevance_reason
            if relevance_level == "industry_generic":
                audit_record["exclusion_reason"] = "relevance_below_threshold"
                LAST_EVENT_PIPELINE_AUDIT.append(audit_record)
                continue

            event_type = _classify_event_type(f"{title} {analysis_content}")
            summary = _build_news_summary(title, analysis_content, event_type)
            audit_record["content_verified"] = (
                "failed"
                if ("正文未可靠获取" in summary or "相关性不足" in summary)
                else "passed"
            )
            if "相关性不足" in summary:
                audit_record["exclusion_reason"] = "content_unverified"
                LAST_EVENT_PIPELINE_AUDIT.append(audit_record)
                continue
            summary_reliable = "正文未可靠获取" not in summary
            importance_score = _calculate_importance_score(
                source_type=config.source_type,
                event_type=event_type,
                relevance_level=relevance_level,
                source_name=source_name,
                title=title,
                summary=summary,
                summary_reliable=summary_reliable,
                is_new=True,
            )
            audit_record["event_type"] = event_type
            audit_record["importance_score"] = importance_score
            audit_record["pipeline_status"] = "candidate_built"

            event = Event(
                title=title,
                published_at=published_at.strftime("%Y-%m-%d %H:%M"),
                source=source_name,
                source_type=config.source_type,
                url=url,
                asset_ticker=config.asset_ticker,
                event_type=event_type,
                summary=summary,
                primary_source=source_name,
                supporting_sources=[],
                relevance_level=relevance_level,
                relevance_reason=relevance_reason,
                importance_score=importance_score,
                raw_content=raw_content,
                cleaned_content=cleaned_content,
                cleaning_warning=cleaning_warning,
            )
            audit_record["stable_event_id"] = _stable_event_id(event)
            LAST_EVENT_PIPELINE_AUDIT.append(audit_record)
            events.append(event)

    return events


def _extract_date(text: str) -> datetime | None:
    import re

    match = re.search(r"(20\d{2})\s*/\s*(\d{1,2})\s*/\s*(\d{1,2})", text)
    if not match:
        return None

    year, month, day = match.groups()
    return datetime(int(year), int(month), int(day))


def _extract_title(text: str) -> str:
    import re

    title = re.sub(r"20\d{2}\s*\d{2}\s*月\s*/\s*\d{1,2}", "", text)
    title = re.sub(r"20\d{2}\s*/\s*\d{1,2}\s*/\s*\d{1,2}", "", title)
    title = title.replace("pdf", "").strip()
    return " ".join(title.split())


def _is_important_title(title: str) -> bool:
    if any(keyword in title for keyword in LOW_IMPORTANCE_KEYWORDS):
        return False

    normalized_title = title.lower()
    return any(
        all(keyword.lower() in normalized_title for keyword in pattern)
        for pattern in HIGH_IMPORTANCE_PATTERNS
    )


def _is_important_news_title(title: str, content: str = "") -> bool:
    text = f"{title} {content}"
    return _is_important_title(text)


def _classify_event_type(title: str) -> str:
    normalized_title = title.lower()
    for event_type, keywords in EVENT_TYPE_KEYWORDS.items():
        if any(keyword.lower() in normalized_title for keyword in keywords):
            return event_type

    return "other"


def _build_summary(title: str, event_type: str) -> str:
    if "Allied Gold Corporation" in title and "终止收购" in title and "9.2%" in title:
        return (
            "紫金矿业相关控股子公司终止原收购 Allied Gold Corporation 的安排，"
            "并拟改为通过认购定向增发股票方式取得 Allied Gold Corporation 9.2% 股权。"
            "该事项从控股收购转为少数股权投资，标题未披露交易金额、交割条件或对紫金利润的量化影响。"
        )

    facts = _extract_facts_from_title(title)
    if facts:
        return "；".join(facts)

    return f"标题显示该事项属于{_event_type_text(event_type)}，但标题未披露具体金额、产量、成本或权益比例。"


def _extract_facts_from_title(title: str) -> list[str]:
    import re

    facts = []

    if "Allied Gold Corporation" in title and "终止收购" in title and "9.2%" in title:
        facts.append("紫金相关控股子公司终止收购 Allied Gold Corporation")
        facts.append("拟改为通过认购定向增发股票方式取得 Allied Gold Corporation 9.2% 股权")
    elif "Allied Gold Corporation" in title:
        facts.append("交易对象为 Allied Gold Corporation")

    percent_matches = re.findall(r"\d+(?:\.\d+)?%", title)
    if percent_matches:
        facts.append(f"标题披露比例：{', '.join(percent_matches)}")

    if "终止收购" in title and not any("终止收购" in fact for fact in facts):
        facts.append("事项包含终止原收购安排")

    if "认购定向增发股票" in title and not any("定向增发" in fact for fact in facts):
        facts.append("拟通过认购定向增发股票取得权益")

    if "业绩预增" in title:
        facts.append("公司发布半年度业绩预增公告")
        facts.append("标题未披露具体利润增幅，需打开公告正文确认数值")

    normalized_title = title.lower()
    if "congo" in normalized_title:
        facts.append("标题涉及刚果（金）或相关资源国事项")

    if "copper" in normalized_title:
        facts.append("标题涉及铜相关事项")

    if "gold" in normalized_title:
        facts.append("标题涉及黄金相关事项")

    if "zijin" in normalized_title:
        facts.append("标题涉及 Zijin Mining")

    if "利润分配方案" in title:
        facts.append("公司发布中期利润分配方案")

    money_matches = re.findall(r"\d+(?:\.\d+)?\s*(?:亿元|万元|美元|港元|人民币)", title)
    if money_matches:
        facts.append(f"标题披露金额：{', '.join(money_matches)}")

    if not facts:
        facts.append(f"原始标题：{title}")

    return facts


def _event_type_text(event_type: str) -> str:
    event_type_text = {
        "earnings": "财报/业绩",
        "production_cost": "产量/成本",
        "acquisition_asset": "并购/资产",
        "mine_operation": "矿山运营",
        "country_policy": "资源国政策",
        "dividend_financing": "分红/融资",
        "regulatory_legal": "监管/法律",
        "other": "其他重大事项",
    }
    return event_type_text.get(event_type, event_type)


def _parse_tavily_date(value: str) -> datetime | None:
    if not value:
        return None

    try:
        parsed_time = parsedate_to_datetime(value)
        if parsed_time.tzinfo is not None:
            beijing_tz = timezone(timedelta(hours=8))
            return parsed_time.astimezone(beijing_tz).replace(tzinfo=None)
        return parsed_time
    except (TypeError, ValueError):
        return None


def _canonical_news_url(url: str) -> str:
    if not url:
        return url

    parsed = urlparse(url)
    if parsed.netloc.lower().endswith("google.com") and parsed.path.startswith("/goto"):
        query = parse_qs(parsed.query)
        redirect_values = query.get("url") or query.get("q")
        if redirect_values:
            embedded_url = unquote(redirect_values[0])
            if embedded_url.startswith(("http://", "https://")):
                return embedded_url

        resolved_url = _resolve_redirect_url(url)
        if resolved_url:
            return resolved_url

    return url


def _resolve_redirect_url(url: str) -> str | None:
    session = requests.Session()
    session.trust_env = False
    try:
        response = session.get(
            url,
            timeout=5,
            allow_redirects=False,
            headers={"User-Agent": "Mozilla/5.0"},
        )
    except requests.RequestException:
        return None

    location = response.headers.get("Location")
    if location:
        resolved_url = urljoin(url, location)
        if _news_source_name(urlparse(resolved_url).netloc, resolved_url):
            return resolved_url

    try:
        followed_response = session.get(
            url,
            timeout=5,
            allow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0"},
        )
    except requests.RequestException:
        return None

    resolved_url = followed_response.url
    if _news_source_name(urlparse(resolved_url).netloc, resolved_url):
        return resolved_url

    return None


def _stable_event_id(event: Event) -> str:
    canonical_url = _canonical_news_url(event.url)
    if canonical_url and _news_source_name(urlparse(canonical_url).netloc, canonical_url):
        identity = canonical_url.strip().lower()
    else:
        identity = f"{event.source}|{_normalize_title_for_id(event.title)}"

    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _normalize_title_for_id(title: str) -> str:
    return " ".join(title.lower().split())


def _update_event_cache(events: list[Event]) -> None:
    cached_records = _read_event_cache_records()
    records_by_id = {
        record["stable_event_id"]: record
        for record in cached_records
        if record.get("stable_event_id")
    }

    now_text = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for event in events:
        if not _event_content_verified(event):
            continue
        stable_id = _stable_event_id(event)
        records_by_id[stable_id] = _event_to_cache_record(event, stable_id, now_text)

    _write_event_cache_records(list(records_by_id.values()))


def _load_cached_events(cutoff_date: datetime, profile=None) -> list[Event]:
    events = []
    records = _read_event_cache_records()
    cache_changed = False
    for record in records:
        if record.get("invalidated"):
            continue
        published_at = _parse_cached_event_date(record.get("published_at", ""))
        if published_at is None or published_at < cutoff_date:
            continue
        if not record.get("content_verified"):
            continue
        if _cached_record_needs_reprocessing(record):
            cache_changed = _reprocess_cached_record(record, profile) or cache_changed
        event = _event_from_cache_record(record)
        LAST_EVENT_PIPELINE_AUDIT.append({
            "title": event.title,
            "original_url": event.url,
            "canonical_url": event.url,
            "source": event.source,
            "search": "loaded_from_cache",
            "content_fetch": "cached_verified",
            "content_verified": "passed",
            "relevance_level": event.relevance_level,
            "relevance_reason": event.relevance_reason,
            "event_type": event.event_type,
            "importance_score": event.importance_score,
            "stable_event_id": _stable_event_id(event),
            "pipeline_status": "cached_candidate_loaded",
            "exclusion_reason": None,
        })
        events.append(event)
    if cache_changed:
        _write_event_cache_records(records)
    return events


def _event_content_verified(event: Event) -> bool:
    if event.source_type in ("company", "exchange"):
        return True
    return "正文未可靠获取" not in event.summary and "相关性不足" not in event.summary


def _cached_record_needs_reprocessing(record: dict) -> bool:
    return (
        int(record.get("content_cleaning_version", 0) or 0) < CONTENT_CLEANING_VERSION
        or int(record.get("event_processing_version", 0) or 0) < EVENT_PROCESSING_VERSION
    )


def _reprocess_cached_record(record: dict, profile=None) -> bool:
    if record.get("source_type") != "news":
        record["content_cleaning_version"] = CONTENT_CLEANING_VERSION
        record["event_processing_version"] = EVENT_PROCESSING_VERSION
        return True

    raw_content = record.get("raw_content") or ""
    used_legacy_summary = False
    if not raw_content and _summary_has_cleanable_boilerplate(record.get("summary", "")):
        raw_content = record.get("summary", "")
        used_legacy_summary = True

    if not raw_content:
        record["content_cleaning_version"] = CONTENT_CLEANING_VERSION
        record["event_processing_version"] = EVENT_PROCESSING_VERSION
        record["cleaning_warning"] = record.get("cleaning_warning", "missing_raw_content")
        return True

    title = record.get("title", "")
    cleaned_content, cleaning_warning = clean_article_content(raw_content, title)
    analysis_content = _content_for_analysis(raw_content, cleaned_content, cleaning_warning)
    if not analysis_content:
        record["cleaning_warning"] = "reprocess_no_reliable_content"
        return False

    event_type = record.get("event_type", "other")
    summary = _build_news_summary(title, analysis_content, event_type)
    if "正文摘要与标题相关性不足" in summary:
        record["cleaning_warning"] = "reprocess_content_unverified"
        return False

    if profile is not None:
        relevance_level, relevance_reason = _news_relevance_to_profile(title, analysis_content, profile)
        record["relevance_level"] = relevance_level
        record["relevance_reason"] = relevance_reason

    record["raw_content"] = raw_content
    record["cleaned_content"] = cleaned_content
    warning_parts = [part for part in [cleaning_warning] if part]
    if used_legacy_summary:
        warning_parts.append("legacy_summary_used_as_raw_content")
    record["cleaning_warning"] = ";".join(warning_parts)
    record["summary"] = summary
    record["content_cleaning_version"] = CONTENT_CLEANING_VERSION
    record["event_processing_version"] = EVENT_PROCESSING_VERSION
    record["last_verified_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return True


def _summary_has_cleanable_boilerplate(summary: str) -> bool:
    return any(
        marker in summary
        for marker in [
            "如您有疑问或需要更多信息",
            "联系我们",
            "yonghu@yicai.com",
            "下载App",
            "推荐阅读",
        ]
    )


def _event_to_cache_record(event: Event, stable_id: str, last_verified_at: str) -> dict:
    canonical_url = _canonical_news_url(event.url)
    return {
        "stable_event_id": stable_id,
        "canonical_url": canonical_url,
        "title": event.title,
        "published_at": event.published_at,
        "source": event.source,
        "source_type": event.source_type,
        "asset_ticker": event.asset_ticker,
        "event_type": event.event_type,
        "summary": event.summary,
        "relevance_level": event.relevance_level,
        "relevance_reason": event.relevance_reason,
        "importance_score": event.importance_score,
        "primary_source": event.primary_source,
        "supporting_sources": event.supporting_sources or [],
        "raw_content": event.raw_content,
        "cleaned_content": event.cleaned_content,
        "cleaning_warning": event.cleaning_warning,
        "content_cleaning_version": CONTENT_CLEANING_VERSION,
        "event_processing_version": EVENT_PROCESSING_VERSION,
        "content_verified": True,
        "last_verified_at": last_verified_at,
        "invalidated": False,
    }


def _event_from_cache_record(record: dict) -> Event:
    return Event(
        title=record["title"],
        published_at=record["published_at"],
        source=record.get("source") or record.get("primary_source", ""),
        source_type=record.get("source_type", "news"),
        url=record.get("canonical_url", ""),
        asset_ticker=record.get("asset_ticker", ""),
        event_type=record.get("event_type", "other"),
        summary=record.get("summary", ""),
        primary_source=record.get("primary_source", record.get("source", "")),
        supporting_sources=record.get("supporting_sources", []),
        relevance_level=record.get("relevance_level", ""),
        relevance_reason=record.get("relevance_reason", ""),
        importance_score=int(record.get("importance_score", 0)),
        raw_content=record.get("raw_content", ""),
        cleaned_content=record.get("cleaned_content", ""),
        cleaning_warning=record.get("cleaning_warning", ""),
    )


def _parse_cached_event_date(value: str) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(value[:10], "%Y-%m-%d")
    except ValueError:
        return None


def _read_event_cache_records() -> list[dict]:
    if not EVENT_CACHE_PATH.exists():
        return []
    try:
        return json.loads(EVENT_CACHE_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []


def _write_event_cache_records(records: list[dict]) -> None:
    EVENT_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    EVENT_CACHE_PATH.write_text(
        json.dumps(records, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _new_audit_record(title: str, original_url: str, canonical_url: str) -> dict:
    return {
        "title": title,
        "original_url": original_url,
        "canonical_url": canonical_url,
        "source": None,
        "search": "passed",
        "content_fetch": None,
        "content_verified": None,
        "relevance_level": None,
        "relevance_reason": None,
        "event_type": None,
        "importance_score": None,
        "stable_event_id": None,
        "pipeline_status": "raw_search_result",
        "exclusion_reason": None,
        "final_display": None,
    }


def _mark_final_event_audit(final_events: list[Event], ranked_events: list[Event]) -> None:
    final_ids = {_stable_event_id(event) for event in final_events}
    ranked_ids = {_stable_event_id(event) for event in ranked_events}
    for record in LAST_EVENT_PIPELINE_AUDIT:
        stable_id = record.get("stable_event_id")
        if not stable_id:
            continue
        if stable_id in final_ids:
            record["final_display"] = "yes"
            record["exclusion_reason"] = None
        elif stable_id in ranked_ids:
            record["final_display"] = "no"
            record["exclusion_reason"] = "ranked_out_by_top_n"


def _build_news_summary(title: str, content: str, event_type: str) -> str:
    cleaned_content, cleaning_warning = clean_article_content(content, title)
    cleaned_content = _content_for_analysis(content, cleaned_content, cleaning_warning)
    if len(cleaned_content) < 30 or _content_looks_unreliable(cleaned_content):
        return "正文未可靠获取，仅保留标题、来源和原始链接，不补充推测性摘要。"

    if _looks_like_unrelated_snippet(title, cleaned_content):
        return "正文摘要与标题相关性不足，暂不提取事实；请打开原始链接核对。"

    if _is_congo_export_zijin_response(cleaned_content):
        return (
            "刚果（金）铜、钴精矿出口限制引发有色金属板块波动。"
            "紫金矿业对第一财经表示，公司旗下科卢韦齐铜矿产品为粗铜及电积铜，"
            "卡莫阿-卡库拉铜矿产品为阳极板及粗铜，不属于本次禁止出口产品。"
            "据当前正文，事件尚未显示对紫金上述铜矿产品出口形成直接限制，"
            "更主要影响市场对刚果（金）铜钴供给和板块情绪的预期。"
        )

    return _summarize_news_content(cleaned_content)


def _is_congo_export_zijin_response(content: str) -> bool:
    return (
        "刚果" in content
        and "出口" in content
        and "紫金矿业" in content
        and (
            "不属于本次禁止出口产品" in content
            or "不属于禁止出口的产品" in content
        )
    )


def _summarize_news_content(content: str) -> str:
    sentences = _split_sentences(content)
    useful_sentences = []
    for sentence in sentences:
        if any(
            keyword in sentence
            for keyword in ["紫金", "刚果", "铜", "钴", "黄金", "矿", "收购", "业绩"]
        ):
            useful_sentences.append(sentence)
        if len(useful_sentences) >= 3:
            break

    if not useful_sentences:
        return "正文已获取，但未提取到足够明确的公司或核心驱动事实；请打开原始链接核对。"

    return "。".join(sentence.rstrip("。") for sentence in useful_sentences) + "。"


def _split_sentences(text: str) -> list[str]:
    import re

    pieces = re.split(r"[。！？!?]\s*", text)
    return [piece.strip() for piece in pieces if piece.strip()]


def _official_relevance(config: EventSourceConfig, title: str, event_type: str) -> tuple[str, str]:
    if config.source_type in ("company", "exchange"):
        if "Allied Gold Corporation" in title and "9.2%" in title:
            return (
                "company_direct",
                (
                    "这件事首先改变的是紫金对 Allied Gold Corporation 的投资方式："
                    "从原计划收购改为取得 9.2% 少数股权。"
                    "如果该资产未来贡献资源量、利润或战略协同，可能影响紫金的资产价值和长期盈利预期，"
                    "进而影响估值和股价。"
                    "但公告标题未披露交易金额、交割条件和利润影响，且 9.2% 为少数股权，"
                    "当前传导到公司基本面的强度尚未充分确认。"
                ),
            )
        return (
            "company_direct",
            "来自公司或交易所的一手披露，直接关系当前标的自身事项。",
        )

    return "industry_generic", "无法确认与当前标的的直接关系。"


def _news_relevance_to_profile(title: str, content: str, profile) -> tuple[str, str]:
    text = f"{title} {content}".lower()
    if profile is None:
        return "core_driver", "未提供 Profile，仅按新闻重要性规则保留。"

    if profile.name.replace(" A股", "").lower() in text or "zijin" in text:
        if (
            ("刚果" in text or "congo" in text)
            and ("出口" in text or "export" in text)
            and ("紫金" in text or "zijin" in text)
        ):
            has_company_response = (
                "紫金矿业对" in text
                or "紫金回应" in text
                or "旗下相关铜矿不属于" in text
                or "zijin mining said" in text
            )
            if not has_company_response:
                return (
                    "core_driver",
                    (
                        "出口政策首先可能改变市场对铜钴可出口供应量的预期。"
                        "铜是当前 Profile 中紫金的重要盈利驱动之一，铜价预期变化会影响市场对矿企销售价格、"
                        "利润和估值的判断，从而可能影响股价。"
                        "但当前正文未可靠显示公司直接回应，也未确认对紫金自身经营的具体影响，"
                        "所以这条传导关系尚不充分。"
                    ),
                )
            return (
                "core_driver",
                (
                    "出口限制首先会影响市场对刚果（金）铜钴可出口供应量的预期。"
                    "铜是当前 Profile 中紫金的重要盈利驱动之一，如果铜价预期上升，"
                    "市场可能上调上游矿企的销售价格、利润和估值预期，进而影响股价。"
                    "但正文中的公司回应显示紫金相关铜矿主要产品目前不在限制范围内，"
                    "所以直接经营影响有限，现阶段主要通过商品价格预期和板块情绪间接传导。"
                ),
            )
        if _contains_company_direct_terms(text):
            return (
                "company_direct",
                (
                    "新闻明确涉及当前公司自身的经营、资产、项目或监管事项。"
                    "这类事项可能先影响公司的收入、成本、资产价值或经营连续性，"
                    "再影响市场对利润和估值的判断，最终传导到股价。"
                    "具体影响方向和强度仍需以正文披露的事实为准。"
                ),
            )
        return (
            "core_driver",
            (
                "新闻提到当前公司，并涉及 Profile 关注的商品、资源国或行业变量。"
                "这些变量可能先影响商品价格或行业盈利预期，再影响公司收入、利润和估值。"
                "如果正文没有说明对公司业务的直接影响，则当前主要属于间接传导。"
            ),
        )

    driver_terms = _driver_relevance_terms(profile)
    if any(all(term in text for term in terms) for terms in driver_terms):
        return (
            "core_driver",
            (
                "事件首先影响 Profile 中定义的核心驱动变量，例如商品供需、资源国政策或相关资产表现。"
                "核心变量变化可能改变市场对公司销售价格、成本、利润或估值的预期，进而影响股价。"
                "如果事件没有明确提到当前公司，则当前传导主要是间接的，需要继续观察是否落到公司经营数据上。"
            ),
        )

    return "industry_generic", "当前传导关系尚不充分：事件只属于泛行业信息，缺少从核心变量到公司基本面和股价的明确连接。"


def _contains_company_direct_terms(text: str) -> bool:
    direct_terms = [
        "业绩",
        "利润",
        "预增",
        "产量",
        "成本",
        "收购",
        "并购",
        "股权",
        "矿山",
        "项目",
        "停产",
        "事故",
        "诉讼",
        "处罚",
        "融资",
        "分红",
        "earnings",
        "profit",
        "production",
        "cost",
        "acquisition",
        "stake",
        "mine",
        "accident",
    ]
    return any(term in text for term in direct_terms)


def _filter_events_by_relevance(events: list[Event], profile) -> list[Event]:
    filtered_events = []
    for event in events:
        if event.relevance_level == "industry_generic":
            continue
        if event.source_type == "news" and "正文未可靠获取" in event.summary:
            continue
        if event.relevance_level == "company_direct" and event.importance_score < MIN_COMPANY_EVENT_SCORE:
            continue
        if event.relevance_level == "core_driver" and event.importance_score < MIN_CORE_DRIVER_EVENT_SCORE:
            continue
        filtered_events.append(event)
    return filtered_events


def _calculate_importance_score(
    source_type: str,
    event_type: str,
    relevance_level: str,
    source_name: str,
    title: str,
    summary: str,
    summary_reliable: bool,
    is_new: bool,
) -> int:
    score = 20

    if event_type in ("earnings", "production_cost", "mine_operation", "regulatory_legal"):
        score = 72
    elif event_type == "acquisition_asset":
        score = 62
    elif event_type == "country_policy":
        score = 58
    elif event_type == "dividend_financing":
        score = 48
    else:
        score = 35

    if relevance_level == "company_direct":
        score += 8
    elif relevance_level == "core_driver":
        score += 4
    else:
        score -= 15

    if source_type in ("company", "exchange"):
        score += 6
    elif source_name == "Reuters":
        score += 5
    else:
        score += 3

    if summary_reliable:
        score += 4
    else:
        score -= 20

    if is_new:
        score += 2

    if event_type == "country_policy" and source_type == "news":
        score -= 6

    if "不属于本次禁止出口产品" in summary or "不属于禁止出口" in summary:
        score -= 10

    if "9.2%" in title and "终止收购" in title:
        score -= 4

    return max(0, min(score, 100))


def _driver_relevance_terms(profile) -> list[list[str]]:
    terms = []
    driver_keys = set(profile.fundamental_drivers)
    if "copper" in driver_keys:
        terms.extend([
            ["刚果", "出口"],
            ["铜", "精矿"],
            ["铜", "矿", "事故"],
            ["copper", "congo"],
            ["copper", "mine", "accident"],
        ])
    if "gold" in driver_keys:
        terms.extend([
            ["黄金", "供应"],
            ["金矿", "事故"],
            ["gold", "supply"],
            ["gold", "mine", "accident"],
        ])
    return terms


def _looks_like_unrelated_snippet(title: str, content: str) -> bool:
    title_words = set(_tokenize_for_overlap(title))
    content_words = set(_tokenize_for_overlap(content))
    if not title_words or not content_words:
        return False
    return len(title_words & content_words) == 0


def _content_looks_unreliable(content: str) -> bool:
    markers = [
        "## Browse",
        "Image ",
        "Sign up here",
        "Our Standards",
        "Thomson Reuters",
        "Continue reading",
        "为你推荐",
        "下载\"证券时报\"",
        "下载“证券时报”",
        "官方APP",
        "微信公众号",
        "据此操作风险自担",
    ]
    return any(marker.lower() in content.lower() for marker in markers)


def clean_article_content(raw_content: str, title: str = "") -> tuple[str, str]:
    """Return cleaned article text plus a conservative warning flag."""
    normalized = _normalize_article_text(_remove_inline_boilerplate_fragments(raw_content))
    if not normalized:
        return "", "cleaned_empty"

    paragraphs = _split_article_paragraphs(normalized)
    cleaned_parts = []
    seen_parts = set()
    normalized_title = _normalize_article_text(title)

    for paragraph in paragraphs:
        paragraph = _remove_contact_email_sentence(paragraph)
        paragraph = _normalize_article_text(paragraph)
        if not paragraph:
            continue
        if normalized_title and paragraph == normalized_title:
            continue
        if _is_article_boilerplate(paragraph):
            continue

        sentences = _split_sentences_preserving_text(paragraph)
        kept_sentences = []
        for sentence in sentences:
            sentence = _remove_contact_email_sentence(sentence)
            sentence = _normalize_article_text(sentence)
            if not sentence:
                continue
            if normalized_title and sentence == normalized_title:
                continue
            if _is_article_boilerplate(sentence):
                continue
            if sentence in seen_parts:
                continue
            seen_parts.add(sentence)
            kept_sentences.append(sentence)

        if kept_sentences:
            cleaned_parts.append("".join(kept_sentences))

    cleaned = _normalize_article_text("\n".join(cleaned_parts))
    warning = _article_cleaning_warning(raw_content, cleaned)
    return cleaned, warning


def _content_for_analysis(raw_content: str, cleaned_content: str, cleaning_warning: str) -> str:
    if cleaned_content and cleaning_warning not in {"cleaned_empty", "cleaned_too_short"}:
        return cleaned_content
    return _clean_text(raw_content)


def _normalize_article_text(text: str) -> str:
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _split_article_paragraphs(text: str) -> list[str]:
    paragraphs = [part.strip() for part in re.split(r"\n+", text) if part.strip()]
    if len(paragraphs) > 1:
        return paragraphs
    return _split_sentences_preserving_text(text)


def _split_sentences_preserving_text(text: str) -> list[str]:
    pieces = re.findall(r"[^。！？!?]+[。！？!?]?", text)
    return [piece.strip() for piece in pieces if piece.strip()]


def _remove_contact_email_sentence(text: str) -> str:
    text = _remove_inline_boilerplate_fragments(text)
    email_pattern = r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"
    if not re.search(email_pattern, text):
        return text
    if any(marker in text for marker in ["联系", "客服", "疑问", "更多信息", "投稿", "邮箱"]):
        return _normalize_article_text(re.sub(email_pattern, "", text))
    return re.sub(email_pattern, "", text)


def _remove_inline_boilerplate_fragments(text: str) -> str:
    if not text:
        return ""
    patterns = [
        r"如您有疑问或需要更多信息，可以联系我们\s*[\w.+-]+@[\w-]+(?:\.[\w-]+)+\s*(?:\d{1,2}:\d{2})?",
        r"如您有疑问或需要更多信息.*?[\w.+-]+@[\w-]+(?:\.[\w-]+)+\s*(?:\d{1,2}:\d{2})?",
        r"联系我们\s*[\w.+-]+@[\w-]+(?:\.[\w-]+)+",
    ]
    cleaned = text
    for pattern in patterns:
        cleaned = re.sub(pattern, "", cleaned, flags=re.IGNORECASE)
    return cleaned


def _is_article_boilerplate(text: str) -> bool:
    lower_text = text.lower()
    boilerplate_markers = [
        "如您有疑问或需要更多信息",
        "联系我们",
        "客服",
        "投稿邮箱",
        "下载app",
        "下载 app",
        "打开app",
        "打开 app",
        "关注公众号",
        "分享到",
        "分享至",
        "推荐阅读",
        "相关阅读",
        "阅读更多",
        "版权声明",
        "版权所有",
        "未经许可",
        "广告",
        "免责声明",
        "风险自担",
        "页面按钮",
        "返回首页",
        "网站导航",
        "客户端",
        "扫一扫",
        "微信",
        "微博",
        "收藏",
        "打印",
    ]
    if any(marker.lower() in lower_text for marker in boilerplate_markers):
        return True
    if re.fullmatch(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text):
        return True
    if re.fullmatch(r"(来源|作者|责编|编辑|记者|发布时间)[:：]?.{0,20}", text):
        return True
    if re.fullmatch(r"\d{1,2}:\d{2}", text):
        return True
    return False


def _article_cleaning_warning(raw_content: str, cleaned_content: str) -> str:
    raw_text = _clean_text(raw_content)
    cleaned_text = _clean_text(cleaned_content)
    if not cleaned_text:
        return "cleaned_empty"
    if len(cleaned_text) < 30 and len(raw_text) >= 80:
        return "cleaned_too_short"
    if len(raw_text) >= 500 and len(cleaned_text) < len(raw_text) * 0.2:
        return "cleaned_much_shorter"
    if re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", cleaned_text):
        return "template_residue_email"
    if any(marker in cleaned_text for marker in ["如您有疑问或需要更多信息", "联系我们", "下载App", "推荐阅读"]):
        return "template_residue"
    return ""


def _tokenize_for_overlap(text: str) -> list[str]:
    import re

    return re.findall(r"[\u4e00-\u9fff]{2,}|[A-Za-z]{3,}", text.lower())


def _clean_text(text: str) -> str:
    return " ".join(text.replace("\n", " ").split())


def _shorten_text(text: str, max_length: int) -> str:
    if len(text) <= max_length:
        return text
    return f"{text[:max_length].rstrip()}..."


def _news_source_name(domain: str, url: str) -> str | None:
    normalized_domain = domain.lower()
    normalized_url = url.lower()

    for allowed_domain, source_name in NEWS_SOURCE_WHITELIST.items():
        if (
            normalized_domain.endswith(allowed_domain)
            or f"://{allowed_domain}" in normalized_url
            or f".{allowed_domain}" in normalized_url
        ):
            return source_name

    return None


def _dedupe_events(events: list[Event]) -> list[Event]:
    events_by_key = {}

    for event in events:
        key = _dedupe_key(event)
        if key not in events_by_key:
            if event.supporting_sources is None:
                event.supporting_sources = []
            events_by_key[key] = event
            continue

        existing_event = events_by_key[key]
        merged_event = _merge_duplicate_event(existing_event, event)
        events_by_key[key] = merged_event

    return list(events_by_key.values())


def _merge_duplicate_event(existing_event: Event, new_event: Event) -> Event:
    primary_event, supporting_event = existing_event, new_event

    if _source_priority(new_event.source_type) < _source_priority(existing_event.source_type):
        primary_event, supporting_event = new_event, existing_event

    supporting_sources = list(primary_event.supporting_sources or [])
    if supporting_event.source != primary_event.source and supporting_event.source not in supporting_sources:
        supporting_sources.append(supporting_event.source)

    if supporting_event.url and supporting_event.url != primary_event.url:
        supporting_sources = [
            source for source in supporting_sources if source != primary_event.source
        ]

    if not primary_event.raw_content and supporting_event.raw_content:
        primary_event.raw_content = supporting_event.raw_content
    if not primary_event.cleaned_content and supporting_event.cleaned_content:
        primary_event.cleaned_content = supporting_event.cleaned_content
    if not primary_event.cleaning_warning and supporting_event.cleaning_warning:
        primary_event.cleaning_warning = supporting_event.cleaning_warning

    primary_event.supporting_sources = supporting_sources
    return primary_event


def _source_priority(source_type: str) -> int:
    priorities = {
        "company": 1,
        "exchange": 2,
        "news": 3,
    }
    return priorities.get(source_type, 9)


def _dedupe_key(event: Event) -> tuple[str, str, str]:
    title = event.title
    for text in ["（H股）", "（H股)", "(H股)", "H股", "联合公告-", "公告-"]:
        title = title.replace(text, "")

    if "Allied Gold" in title:
        title = "Allied Gold transaction"

    if "中期利润分配" in title or "中期股息" in title:
        title = "interim dividend"

    normalized_title = title.lower()
    if (
        "congo" in normalized_title
        and "copper" in normalized_title
        and (
            "concentrate" in normalized_title
            or "export" in normalized_title
            or "ban" in normalized_title
        )
    ):
        title = "congo copper concentrate export ban"

    if (
        "刚果" in title
        and "出口" in title
        and ("铜" in title or "钴" in title or "精矿" in title)
    ):
        title = "congo copper cobalt concentrate export policy"

    if event.event_type == "country_policy" and "出口禁令" in title:
        title = "congo copper cobalt concentrate export policy"

    if event.event_type == "country_policy" and "禁止钴精矿出口" in title:
        title = "congo copper cobalt concentrate export policy"

    event_day = event.published_at[:10]
    return event_day, event.event_type, title.strip()
