"""업로드 파일(원본)과 spotv.net 편성표를 비교해요.

사용법: py compare.py 업로드파일.xlsx   (CSV도 가능)
"""
import csv
import datetime as dt
import json
import re
import sys
from pathlib import Path

import openpyxl
import requests
from openpyxl.styles import Alignment, Font, PatternFill

URL = "https://spotv.net/schedule/schedule_01.asp"
FLAGS = {"cc": "자막", "ad": "화면해설", "sl": "수어"}


def clean(text):
    return " ".join(("" if text is None else str(text)).split())


def channel_of(filename):
    """파일 이름으로 채널을 고른다."""
    name = filename.upper().replace(" ", "").replace("_", "")
    if "GOLF" in name or "골프" in name:
        return "spotvP"
    if "SPOTVPLUS" in name or "SPOTV플러스" in name:
        return "spotvG"
    if "SPOTV2" in name and "SPOTV2026" not in name:
        return "spotv2"
    return "spotv"


def read_table(path):
    if path.suffix.lower() == ".csv":
        for enc in ("utf-8-sig", "cp949"):
            try:
                with open(path, newline="", encoding=enc) as f:
                    return list(csv.reader(f))
            except UnicodeDecodeError:
                continue
        raise ValueError("CSV 글자 형식을 읽을 수 없어요.")
    wb = openpyxl.load_workbook(path, data_only=True)
    return [list(r) for r in wb.worksheets[0].iter_rows(values_only=True)]


def read_original(path):
    """열 순서: 번호, 연, 월, 일, 시, 분, 프로그램명, 구분, 자막, 화면해설, 수어"""
    items, skipped = [], []
    for no, row in enumerate(read_table(path), start=1):
        if no == 1 or not any(clean(v) for v in row):
            continue
        row = list(row) + [None] * 11
        try:
            y, m, d, hh, mm = (int(float(clean(v))) for v in row[1:6])
            date = dt.date(y, m, d)
        except ValueError:
            skipped.append(no)
            continue
        kind = clean(row[7])
        items.append({
            "row": no,
            "date": date,
            "time": f"{hh:02d}:{mm:02d}",
            "title": clean(row[6]),
            "kind": "생방송" if kind.upper() == "LIVE" else kind,
            "flags": {label for label, v in zip(FLAGS.values(), row[8:11]) if clean(v).upper() == "Y"},
        })
    return items, skipped


def parse_page(html, channel, date):
    """페이지 안에 들어 있는 편성 데이터(scheduleData)를 꺼낸다."""
    chunks = re.findall(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)', html)
    payload = "".join(json.loads(chunk) for chunk in chunks)
    start = payload.find('"scheduleData":')
    if start < 0:
        raise ValueError("홈페이지 구조가 바뀌어 편성 데이터를 찾지 못했어요.")
    head = payload[max(0, start - 100):start]
    if f'"year":{date.year},"month":{date.month},"date":{date.day},' not in head:
        raise ValueError("홈페이지가 다른 날짜의 편성표를 보여줬어요.")
    if f'"li","{channel}",{{"style":{{"opacity":1}}' not in payload:
        raise ValueError("홈페이지가 다른 채널의 편성표를 보여줬어요.")
    data, _ = json.JSONDecoder().raw_decode(payload, start + len('"scheduleData":'))
    if not isinstance(data, list):
        raise ValueError("편성 데이터 형식이 달라요.")
    keys = {"자막": "isClosedCaption", "화면해설": "isAudioDescription", "수어": "isSignLanguage"}
    return [{
        "time": f"{int(p['scheduleHour']):02d}:{int(p['scheduleMin']):02d}",
        "title": clean(p.get("title")),
        "kind": "생방송" if clean(p.get("kind")).upper() == "LIVE" else clean(p.get("kind")),
        "flags": {label for label, key in keys.items() if p.get(key)},
    } for p in data]


def fetch_site(channel, date):
    r = requests.get(
        URL,
        params={"selChannel": channel, "nowYear": date.year, "nowMonth": date.month, "nowDate": date.day},
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=20,
    )
    r.raise_for_status()
    return parse_page(r.content.decode("utf-8", errors="replace"), channel, date)


def describe(p):
    if p is None:
        return ""
    extra = ", ".join(sorted(p["flags"]))
    return f"{p['time']} {p['title']} [{p['kind']}]" + (f" ({extra})" if extra else "")


def differences(a, b):
    found = []
    if a["time"] != b["time"]:
        found.append("시간")
    if a["title"] != b["title"]:
        found.append("프로그램명")
    if a["kind"] != b["kind"]:
        found.append("방송 구분")
    for label in FLAGS.values():
        if (label in a["flags"]) != (label in b["flags"]):
            found.append(label + " 표시")
    return found


def compare_day(original, site):
    """(차이 내용, 원본, 홈페이지) 목록을 돌려준다."""
    left, right, result = list(original), list(site), []
    # 같은 시간+제목, 같은 시간, 같은 제목 순서로 짝을 짓는다.
    for keys in (("time", "title"), ("time",), ("title",)):
        for a in list(left):
            b = next((b for b in right if all(a[k] == b[k] for k in keys)), None)
            if b is None:
                continue
            left.remove(a)
            right.remove(b)
            diff = differences(a, b)
            if diff:
                result.append((", ".join(diff) + " 다름", a, b))
    result += [("홈페이지에 없음", a, None) for a in left]
    result += [("원본 파일에 없음", None, b) for b in right]
    return sorted(result, key=lambda x: (x[1] or x[2])["time"])


def save_report(path, rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "비교결과"
    ws.append(["날짜", "결과", "원본 행", "원본 파일", "홈페이지"])
    for row in rows:
        ws.append(row)
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="DDEBF7")
    for col, width in zip("ABCDE", (12, 28, 8, 70, 70)):
        ws.column_dimensions[col].width = width
    for line in ws.iter_rows(min_row=2):
        for cell in line:
            if isinstance(cell.value, str):
                cell.data_type = "s"  # '='로 시작해도 수식으로 보지 않는다.
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "A2"
    wb.save(path)


def main():
    if len(sys.argv) < 2:
        print("비교할 파일을 compare.bat 위에 끌어다 놓으세요.")
        return
    path = Path(sys.argv[1])
    original, skipped = read_original(path)
    if not original:
        print("파일에서 편성 내용을 찾지 못했어요. 열 순서를 확인해 주세요.")
        return

    channel = channel_of(path.name)
    print("비교 채널:", channel)
    rows, failed, count = [], 0, 0
    for no in skipped:
        rows.append(["", "원본 행의 날짜/시간을 읽지 못함", no, "", ""])

    for date in sorted({p["date"] for p in original}):
        day = [p for p in original if p["date"] == date]
        try:
            site = fetch_site(channel, date)
        except (requests.RequestException, ValueError) as e:
            site, error = [], str(e)
        else:
            error = "편성 내용을 찾지 못함"
        if not site:
            failed += 1
            rows.append([date.isoformat(), "확인 못 함: " + error, "", "", ""])
            print(date, "확인 못 함")
            continue
        found = compare_day(day, site)
        count += len(found)
        print(date, f"원본 {len(day)}개 / 홈페이지 {len(site)}개 / 차이 {len(found)}건")
        for what, a, b in found:
            rows.append([date.isoformat(), what, a["row"] if a else "", describe(a), describe(b)])

    if not rows:
        rows.append(["", "차이 없음", "", "", ""])
    out = path.with_name(f"비교결과_{dt.datetime.now():%m%d_%H%M%S}.xlsx")
    save_report(out, rows)
    print(f"\n차이 {count}건, 확인 못 한 날짜 {failed}일")
    print("결과 파일:", out)


if __name__ == "__main__":
    main()
