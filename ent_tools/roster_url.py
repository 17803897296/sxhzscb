"""企业端：从公开参会名单网页提取企业名称列。"""
from html.parser import HTMLParser
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from webtext import UA

# 表头里认哪些词。高校就业网的表头五花八门：公司名称 / 企业名称 / 单位名称 /
# 参会单位 / 用人单位 / 招聘单位 都见过，只认前两种实测会漏掉一整批名单页
# （2026-11-29 抽 4 个真实双选会名单页，只认「公司/企业/单位名称」时命中 1/4）。
_HEADER_HINTS = ("公司名称", "企业名称", "单位名称", "公司全称", "企业全称",
                 "参会单位", "参会企业", "用人单位", "招聘单位", "参展单位")
# 表头就写「单位」「企业」「公司」一个词的也很常见，但只认整格相等：
# 认包含会把「单位性质」这类列抢走，然后把性质当公司名抓出来。
_HEADER_EXACT = ("单位", "企业", "公司")


def _name_column(row):
    """在一行里找「名称」列的下标；找不到返回 None。"""
    for index, cell in enumerate(row):
        text = " ".join(cell.split())
        if not text or len(text) > 12:      # 表头都很短，长的是标题/说明
            continue
        if any(key in text for key in _HEADER_HINTS) or text in _HEADER_EXACT:
            return index
    return None


class _Tables(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables = []
        self.table = None
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "table" and self.table is None:
            self.table = []
        elif tag == "tr" and self.table is not None:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None:
            self.row.append("".join(self.cell).strip())
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.table.append(self.row)
            self.row = None
        elif tag == "table" and self.table is not None:
            self.tables.append(self.table)
            self.table = None


def names_from_html(html):
    parser = _Tables()
    parser.feed(html)
    names = []
    for rows in parser.tables:
        for index, row in enumerate(rows[:8]):
            # 名单页第一行常是 colspan 合并成一格的标题（「…双选会参会单位名录」），
            # 那种行不是表头：按它取列会把「序号」列当公司名。少于两格直接跳过。
            if sum(1 for cell in row if cell.strip()) < 2:
                continue
            column = _name_column(row)
            if column is None:
                continue
            for cells in rows[index + 1:]:
                if column < len(cells):
                    name = " ".join(cells[column].split())
                    # 已明确定位到“公司名称”列，短名也是真实参会单位。
                    if 2 <= len(name) <= 100 and name not in names:
                        names.append(name)
            break
    return names


def api_roster_url(payload):
    url = str(payload.get("url") or "").strip()
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.hostname.lower() in ("localhost", "127.0.0.1", "::1"):
        return {"ok": False, "error": "请输入公开网页的 http(s) 地址"}
    try:
        with urlopen(Request(url, headers=UA), timeout=15) as response:
            raw = response.read(4 * 1024 * 1024 + 1)
        if len(raw) > 4 * 1024 * 1024:
            return {"ok": False, "error": "网页超过 4 MB，请下载名单文件后上传"}
        html = None
        for encoding in ("utf-8-sig", "gb18030"):
            try:
                html = raw.decode(encoding)
                break
            except UnicodeDecodeError:
                pass
        names = names_from_html(html or raw.decode("utf-8", "replace"))
    except Exception as exc:
        return {"ok": False, "error": "读取网址失败：" + str(exc)[:120]}
    if not names:
        return {"ok": False, "error": "网页中没有找到“公司名称/企业名称/单位名称”表格列；请粘贴名单或上传文件"}
    return {"ok": True, "names": names, "count": len(names)}
