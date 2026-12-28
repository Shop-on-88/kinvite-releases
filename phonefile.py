import csv
import os
import re

PHONE_CELL = re.compile(r"^[+\d\s\-().]+$")
PHONE_IN_TEXT = re.compile(r"\+?\d[\d\-\s().]{6,}\d")


def _cell(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def _digits(s):
    return re.sub(r"\D", "", s)


def read_rows(path):
    """csv / txt / xlsx 파일을 '셀 문자열 리스트의 리스트' 로 읽는다."""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        import openpyxl  # 없으면 호출한 쪽에서 설치 안내
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        rows = []
        for ws in wb.worksheets:
            for r in ws.iter_rows(values_only=True):
                cells = [_cell(v) for v in r]
                if any(cells):
                    rows.append(cells)
        wb.close()
        return rows
    data = open(path, "rb").read()
    text = None
    for enc in ("utf-8-sig", "cp949", "utf-16"):
        try:
            text = data.decode(enc)
            break
        except Exception:
            continue
    if text is None:
        text = data.decode("utf-8", "ignore")
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if "\t" in line:
            cells = line.split("\t")
        elif "," in line:
            cells = next(csv.reader([line], delimiter=","))
        elif ";" in line:
            cells = next(csv.reader([line], delimiter=";"))
        else:
            cells = [line]
        rows.append([c.strip() for c in cells])
    return rows


def normalize(raw, cc):
    """전화번호를 +국가번호... 형식으로. 잘못된 번호면 None"""
    s = (raw or "").strip()
    d = _digits(s)
    if not d:
        return None
    cc = _digits(cc or "")
    if s.startswith("+"):
        num = d
    elif d.startswith("00"):
        num = d[2:]
    elif d.startswith("0"):
        if not cc:
            return None
        num = cc + d[1:]
    elif cc and d.startswith(cc) and len(d) >= len(cc) + 8:
        num = d
    else:
        num = cc + d
    return "+" + num if 9 <= len(num) <= 15 else None


def parse_numbers(rows, cc):
    """-> (items, invalid, dup)   items: [{'phone','first','last'}]"""
    items, seen = [], set()
    invalid, dup = [], 0
    for cells in rows:
        raw_phone, idx = None, -1
        for i, c in enumerate(cells):
            digits = len(_digits(c))
            if c and PHONE_CELL.match(c) and 7 <= digits <= 16:
                raw_phone, idx = c, i
                break
        text_cells = [c for i, c in enumerate(cells) if i != idx]
        if raw_phone is None and len(cells) == 1:
            m = PHONE_IN_TEXT.search(cells[0])
            if m:
                raw_phone = m.group(0)
                text_cells = [cells[0].replace(raw_phone, " ").strip()]
        if raw_phone is None:
            continue  # 제목 줄 등 번호가 없는 줄
        phone = normalize(raw_phone, cc)
        if not phone:
            invalid.append(raw_phone)
            continue
        if phone in seen:
            dup += 1
            continue
        seen.add(phone)
        names = [c for c in text_cells
                 if c and not c.startswith("@") and not c.lower().startswith("id:") and not c.isdigit()]
        first = names[0] if names else ""
        last = names[1] if len(names) > 1 else ""
        items.append({"phone": phone, "first": first, "last": last})
    return items, invalid, dup


def write_items(path, items, fmt="csv"):
    """items 를 csv / xlsx / txt(번호만) 로 저장"""
    if fmt == "txt":
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            f.write("\r\n".join(it["phone"] for it in items))
        return
    head = ["전화번호", "이름", "성"]
    if fmt == "xlsx":
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(head)
        for it in items:
            ws.append([it["phone"], it["first"], it["last"]])  # 문자열이라 +가 유지됨
        ws.column_dimensions["A"].width = 20
        wb.save(path)
        return
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(head)
        for it in items:
            w.writerow([it["phone"], it["first"], it["last"]])


COUNTRIES = [("한국", "82"), ("필리핀", "63"), ("미국·캐나다", "1"), ("일본", "81"), ("중국", "86"),
             ("대만", "886"), ("홍콩", "852"), ("베트남", "84"), ("태국", "66"), ("인도네시아", "62"),
             ("말레이시아", "60"), ("싱가포르", "65"), ("캄보디아", "855"), ("몽골", "976"),
             ("우즈베키스탄", "998"), ("러시아·카자흐스탄", "7"), ("인도", "91"), ("호주", "61"),
             ("영국", "44"), ("독일", "49"), ("프랑스", "33"), ("아랍에미리트", "971")]


def country_labels():
    return ["%s  +%s" % (n, c) for n, c in COUNTRIES]


def country_label(code):
    code = _digits(code or "")
    for n, c in COUNTRIES:
        if c == code:
            return "%s  +%s" % (n, c)
    return code  # 목록에 없는 국가는 숫자 그대로 (직접 입력)


def country_code(label):
    """콤보박스 글자(예: '필리핀  +63' 또는 직접 입력한 '65') -> 숫자만"""
    return _digits(label or "")
