"""편성표 비교 도구 (Streamlit). compare.py와 같은 곳에 두세요."""
import datetime as dt
import tempfile
from pathlib import Path

import streamlit as st

import compare as c

# 코드를 고칠 때 이 날짜도 함께 바꿔주세요.
UPDATED = "2026-12-30 17:49"

PRIME_URL = "https://www.spotvprime.co.kr/api/schedule/date/{date}"

# 화면에 보이는 이름: (사이트, 채널 코드)
CHANNELS = {
    "SPOTV": ("spotv.net", "spotv"),
    "SPOTV2": ("spotv.net", "spotv2"),
    "SPOTV Golf플러스": ("spotv.net", "spotvP"),
    "SPOTV Plus": ("spotv.net", "spotvG"),
    "유료 prime": ("prime", "prime"),
    "유료 prime2": ("prime", "prime2"),
    "유료 primep": ("prime", "primep"),
}

def fetch(channel, date):
    site, code = CHANNELS[channel]
    if site == "spotv.net":
        return c.fetch_site(code, date)
    r = c.requests.get(PRIME_URL.format(date=date.isoformat()), params={"ch": code},
                       headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
    r.raise_for_status()
    return [{
        "time": c.clean(p.get("time")).zfill(5),
        "title": c.clean(p.get("content")),
        "kind": "생방송" if c.clean(p.get("type")).upper() == "LIVE" else c.clean(p.get("type")),
        "flags": set(),
    } for p in r.json()]


def week_edges(dates):
    """편성 주의 시작 월요일과 끝(차주) 월요일을 구한다."""
    first, last = min(dates), max(dates)
    start = first - dt.timedelta(days=first.weekday())
    if last.weekday() == 0 and last > start:
        end = last
    else:
        end = last + dt.timedelta(days=7 - last.weekday())
    return start, end


def ignored(channel, edges, date, time):
    """spotv.net 채널의 한 주는 월요일 03:00부터 차주 월요일 03:00 전까지다."""
    if CHANNELS[channel][0] != "spotv.net":
        return False
    start, end = edges
    return (date == start and time < "03:00") or (date == end and time >= "03:00")


def check_file(channel, name, data):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        path = Path(folder) / ("input" + Path(name).suffix.lower())
        path.write_bytes(data)
        original, skipped = c.read_original(path)
        if not original:
            raise ValueError("파일에서 편성 내용을 찾지 못했어요.")
        if CHANNELS[channel][0] == "prime":
            # 유료채널 데이터에는 자막/해설/수어 표시가 없어 비교하지 않는다.
            for p in original:
                p["flags"] = set()

        edges = week_edges([p["date"] for p in original])
        original = [p for p in original if not ignored(channel, edges, p["date"], p["time"])]
        dates = {p["date"] for p in original}
        # 일요일까지 있는 파일은 차주 월요일 새벽도 확인한다.
        if CHANNELS[channel][0] == "spotv.net" and edges[1] - dt.timedelta(days=1) in dates:
            dates.add(edges[1])
        dates = sorted(dates)
        days = "월화수목금토일"

        def day_text(date):
            return f"{date:%m/%d}({days[date.weekday()]})"

        items = [{"title": f"원본 {no}행", "lines": ["날짜/시간을 읽지 못했어요. 파일을 확인해 주세요."]}
                 for no in skipped]
        count, failed = 0, 0
        for date in dates:
            try:
                site = fetch(channel, date)
                reason = "편성 내용 없음"
            except (c.requests.RequestException, ValueError) as e:
                site, reason = [], str(e)
            # 홈페이지 쪽에서도 같은 시간대를 빼야 '원본에 없는 프로그램'으로 나오지 않는다.
            found = bool(site)
            site = [p for p in site if not ignored(channel, edges, date, p["time"])]
            if not found:
                failed += 1
                items.append({"title": f"{day_text(date)} 확인 못 함", "lines": [reason]})
                continue
            for _, a, b in c.compare_day([p for p in original if p["date"] == date], site):
                count += 1
                items.append(describe_fix(day_text(date), a, b))

        summary = (f"{channel} · {day_text(dates[0])} ~ {day_text(dates[-1])}\n"
                   f"수정할 항목 {count}건, 확인 못 한 날짜 {failed}일")
        if not count and not failed and not skipped:
            summary += "\n비교한 기간에는 수정할 부분이 없어요."
        return {"summary": summary, "items": items}


def describe_fix(day, a, b):
    """원본(a)에 맞추려면 홈페이지(b)의 무엇을 고쳐야 하는지 만든다."""
    if b is None:
        return {"title": f"{day} {a['time']} 홈페이지에 추가 필요",
                "lines": [f"원본 {a['row']}행: {c.describe(a)}"]}
    if a is None:
        return {"title": f"{day} {b['time']} 원본에 없는 프로그램",
                "lines": [f"홈페이지: {c.describe(b)}", "→ 홈페이지에서 삭제할지 확인해 주세요."]}
    lines = []
    for label, key in (("시간", "time"), ("프로그램명", "title"), ("방송 구분", "kind")):
        if a[key] != b[key]:
            lines.append(f"{label}\n  홈페이지: {b[key] or '(없음)'}\n  → 수정: {a[key] or '(없음)'}")
    for flag in c.FLAGS.values():
        if (flag in a["flags"]) != (flag in b["flags"]):
            lines.append(f"{flag} 표시 → " + ("추가" if flag in a["flags"] else "삭제"))
    return {"title": f"{day} {b['time']} {b['title']} (원본 {a['row']}행)", "lines": lines}


st.set_page_config(page_title="업로드 확인", page_icon="🔍")
st.title("업로드 확인 🔍")
st.caption(f"마지막 수정: {UPDATED}")
st.write("첨부한 파일에 있는 날짜를 홈페이지 편성표와 비교해요.")

channel = st.selectbox("채널", list(CHANNELS))
uploaded = st.file_uploader("원본 파일", type=["xlsx", "csv"])

if st.button("비교하기", type="primary"):
    if uploaded is None:
        st.warning("파일을 먼저 골라주세요.")
    else:
        try:
            with st.spinner("홈페이지를 읽고 있어요..."):
                result = check_file(channel, uploaded.name, uploaded.getvalue())
        except Exception as e:  # 화면에 이유를 보여준다.
            st.error(f"실패: {e}")
        else:
            st.info(result["summary"])
            for item in result["items"]:
                with st.container(border=True):
                    # st.text는 [ ] * 같은 글자를 서식으로 바꾸지 않는다.
                    st.text("\n".join([item["title"], *item["lines"]]))
