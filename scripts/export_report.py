#!/usr/bin/env python3
"""Export workflow plans and structured analysis reports to HTML, PDF, DOCX and PPTX.

Pure Python 3 standard library for HTML, DOCX (OOXML) and PPTX (OOXML).
PDF is produced by printing the generated HTML with Microsoft Edge headless,
which keeps Chinese fonts and print layout intact. Use --edge to override the
Edge executable path.
"""

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

FORMATS = ("html", "pdf", "docx", "pptx")
FONT = "Microsoft YaHei"
ACCENT = "C0392B"
INK = "1F2937"
MUTED = "5B6472"
LIGHT = "F5F6F8"
LINE = "D7DCE3"

EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/usr/bin/microsoft-edge",
    "/usr/bin/microsoft-edge-stable",
]


def load_json(path):
    with Path(path).open("r", encoding="utf-8") as fh:
        return json.load(fh)


def txt(value):
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return " / ".join(txt(v) for v in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def normalize_report(data):
    """Accept either a structured report JSON or run_workflow.py --json output."""
    if not isinstance(data, dict):
        raise ValueError("报告输入必须是 JSON 对象")
    if "sections" in data:
        title = txt(data.get("title") or "餐饮与零售经营分析报告")
        subtitle = txt(data.get("subtitle") or "")
        sections = data.get("sections") or []
        if not isinstance(sections, list) or not sections:
            raise ValueError("报告 sections 不能为空")
        return {
            "title": title,
            "subtitle": subtitle,
            "workflow": txt(data.get("workflow") or ""),
            "format": txt(data.get("format") or ""),
            "calibration_status": txt(data.get("calibration_status") or ""),
            "disclaimer": txt(data.get("disclaimer") or (
                "未校准示意基线仅用于流程验证，真实经营决策前须按校准指南完成样本校准。"
            )),
            "sections": sections,
        }

    if "nodes" in data and "workflow" in data:
        plan = data
        wf_name = txt(plan.get("workflow_name") or plan.get("workflow"))
        fmt = txt(plan.get("format") or "")
        calib = txt(plan.get("calibration_status") or "")
        enforcement = txt(plan.get("enforcement") or "")
        nodes = plan.get("nodes") or []
        gates = plan.get("human_gates") or []
        outputs = plan.get("workflow_outputs") or []
        overview = [
            "工作流 ID：%s" % txt(plan.get("workflow")),
            "适用业态：%s" % fmt,
            "触发条件：%s" % txt(plan.get("trigger")),
            "参数校准状态：%s" % calib,
        ]
        if enforcement:
            overview.append("执行约束：%s" % enforcement)
        if plan.get("missing_skills"):
            overview.append("未安装技能：%s" % ", ".join(plan["missing_skills"]))
        node_rows = [
            [txt(n.get("step")), txt(n.get("skill")), txt(n.get("role")),
             txt(n.get("depends_on") or "-"), txt(n.get("condition") or "-"),
             txt(n.get("command"))]
            for n in nodes
        ]
        sections = [
            {
                "title": "工作流概览",
                "bullets": overview,
                "table": {
                    "headers": ["项目", "内容"],
                    "rows": [
                        ["技能集", txt(plan.get("pack"))],
                        ["版本", txt(plan.get("version"))],
                        ["工作流", wf_name],
                        ["业态", fmt],
                        ["DAG 校验", "通过" if plan.get("dag_valid") else "未通过"],
                    ],
                },
            },
            {
                "title": "执行节点与命令",
                "table": {
                    "headers": ["步骤", "技能", "职责", "依赖", "条件", "节点命令"],
                    "rows": node_rows,
                },
                "notes": ["编排器只输出已注入参数的节点命令，不直接执行业务脚本。"],
            },
            {
                "title": "人工门禁与输出清单",
                "bullets": [txt(g.get("desc") if isinstance(g, dict) else g) for g in gates]
                + ["交付产出：%s" % txt(outputs)] if (gates or outputs) else ["本工作流未配置额外人工门禁。"],
            },
        ]
        return {
            "title": "%s · 执行计划" % wf_name,
            "subtitle": "业态 %s | 参数状态 %s | 生成时间 %s" % (
                fmt, calib, datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")
            ),
            "workflow": txt(plan.get("workflow")),
            "format": fmt,
            "calibration_status": calib,
            "disclaimer": enforcement or (
                "参数状态 %s，输出仅用于流程验证，禁止直接用于门店考核或经营决策红线。" % calib
            ),
            "sections": sections,
        }
    raise ValueError("无法识别输入结构：需为报告 JSON 或 run_workflow.py --json 计划 JSON")


def section_kpis(sec):
    kpis = sec.get("kpis") or []
    return [k for k in kpis if isinstance(k, dict)]


def section_table(sec):
    table = sec.get("table")
    if not isinstance(table, dict):
        return None
    headers = [txt(h) for h in (table.get("headers") or [])]
    rows = [[txt(c) for c in row] for row in (table.get("rows") or []) if isinstance(row, (list, tuple))]
    if not headers and not rows:
        return None
    return {"headers": headers, "rows": rows}


def section_bullets(sec):
    items = sec.get("bullets") or []
    return [txt(x) for x in items if txt(x)]


def section_notes(sec):
    items = sec.get("notes") or []
    return [txt(x) for x in items if txt(x)]


def section_paragraphs(sec):
    items = sec.get("paragraphs") or []
    return [txt(x) for x in items if txt(x)]


# ------------------------------- HTML --------------------------------

def render_html(report):
    e = html.escape
    parts = [
        "<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width, initial-scale=1'>",
        "<title>%s</title>" % e(report["title"]),
        "<style>",
        "*{box-sizing:border-box}body{margin:0;background:#eef1f5;color:#1f2937;",
        "font-family:'Microsoft YaHei','PingFang SC','Noto Sans CJK SC',sans-serif;line-height:1.6}",
        ".page{max-width:960px;margin:28px auto;background:#fff;padding:44px 52px;",
        "box-shadow:0 4px 24px rgba(15,23,42,.08);border-radius:8px}",
        ".bar{height:6px;background:#C0392B;border-radius:3px;margin-bottom:24px}",
        "h1{font-size:27px;margin:0 0 8px;color:#1f2937}",
        ".sub{color:#5B6472;font-size:13px;margin:0 0 18px}",
        ".disclaimer{background:#fdf2f0;border-left:4px solid #C0392B;padding:10px 14px;",
        "font-size:12px;color:#7f2b20;margin:0 0 28px;border-radius:0 4px 4px 0}",
        "section{margin:0 0 30px;page-break-inside:avoid}",
        "h2{font-size:17px;color:#C0392B;margin:0 0 12px;padding-bottom:6px;",
        "border-bottom:1px solid #D7DCE3}",
        ".kpis{display:flex;flex-wrap:wrap;gap:10px;margin:0 0 14px}",
        ".kpi{flex:1 1 150px;background:#F5F6F8;border:1px solid #D7DCE3;",
        "border-radius:6px;padding:10px 12px}",
        ".kpi .k{font-size:11px;color:#5B6472}.kpi .v{font-size:20px;font-weight:700;color:#1f2937}",
        ".kpi .n{font-size:11px;color:#5B6472}",
        "ul{margin:0 0 12px;padding-left:20px}li{margin:4px 0;font-size:14px}",
        "p{margin:0 0 10px;font-size:14px}",
        "table{width:100%;border-collapse:collapse;font-size:12px;table-layout:fixed}",
        "th,td{border:1px solid #D7DCE3;padding:7px 9px;text-align:left;word-break:break-word;",
        "vertical-align:top}th{background:#1F2937;color:#fff;font-weight:600}",
        "tbody tr:nth-child(even){background:#F5F6F8}",
        ".foot{border-top:1px solid #D7DCE3;padding-top:12px;font-size:11px;color:#5B6472}",
        "@media print{body{background:#fff}.page{margin:0;max-width:none;padding:14mm 12mm;",
        "box-shadow:none;border-radius:0}section{page-break-inside:avoid}}",
        "</style></head><body><div class='page'><div class='bar'></div>",
        "<h1>%s</h1>" % e(report["title"]),
    ]
    if report["subtitle"]:
        parts.append("<p class='sub'>%s</p>" % e(report["subtitle"]))
    if report["disclaimer"]:
        parts.append("<div class='disclaimer'><strong>口径与边界：</strong>%s</div>" % e(report["disclaimer"]))
    for sec in report["sections"]:
        parts.append("<section><h2>%s</h2>" % e(txt(sec.get("title") or "未命名章节")))
        kpis = section_kpis(sec)
        if kpis:
            parts.append("<div class='kpis'>")
            for k in kpis[:4]:
                parts.append("<div class='kpi'><div class='k'>%s</div><div class='v'>%s</div><div class='n'>%s</div></div>" % (
                    e(txt(k.get("label"))), e(txt(k.get("value"))), e(txt(k.get("note")))))
            parts.append("</div>")
        bullets = section_bullets(sec)
        if bullets:
            parts.append("<ul>" + "".join("<li>%s</li>" % e(b) for b in bullets) + "</ul>")
        for para in section_paragraphs(sec):
            parts.append("<p>%s</p>" % e(para))
        table = section_table(sec)
        if table:
            parts.append("<table><thead><tr>")
            if table["headers"]:
                parts.extend("<th>%s</th>" % e(h) for h in table["headers"])
            parts.append("</tr></thead><tbody>")
            for row in table["rows"]:
                parts.append("<tr>" + "".join("<td>%s</td>" % e(c) for c in row) + "</tr>")
            parts.append("</tbody></table>")
        notes = section_notes(sec)
        if notes:
            parts.append("<p style='font-size:12px;color:#5B6472'>" + "；".join(e(n) for n in notes) + "</p>")
        parts.append("</section>")
    foot = report.get("footer") or "餐饮与零售经营管理工作流技能集 · 结构化交付报告"
    parts.append("<div class='foot'>%s · %s</div>" % (
        foot, datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")))
    parts.append("</div></body></html>")
    return "\n".join(parts)


def find_edge(override=""):
    if override:
        return override
    for cand in EDGE_CANDIDATES:
        if Path(cand).exists():
            return cand
    found = shutil.which("msedge") or shutil.which("microsoft-edge")
    return found or ""


def write_pdf(html_path, pdf_path, edge_override=""):
    edge = find_edge(edge_override)
    if not edge:
        raise RuntimeError("未找到 Microsoft Edge，无法导出 PDF；已保留 HTML，可安装 Edge 或使用 --edge 指定路径")
    profile_dir = tempfile.mkdtemp(prefix="fnb_pdf_")
    try:
        cmd = [
            edge, "--headless=new", "--disable-gpu", "--no-first-run",
            "--no-pdf-header-footer", "--disable-extensions",
            "--user-data-dir=" + profile_dir,
            "--print-to-pdf=" + str(pdf_path),
            Path(html_path).resolve().as_uri(),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if proc.returncode != 0 or not Path(pdf_path).exists() or Path(pdf_path).stat().st_size < 100:
            raise RuntimeError("Edge PDF 导出失败：%s" % (proc.stderr.strip()[-600:] or proc.stdout.strip()[-600:]))
    finally:
        shutil.rmtree(profile_dir, ignore_errors=True)
    return str(pdf_path)


# ------------------------------- DOCX --------------------------------

def xesc(value):
    return xml_escape(txt(value))


def w_run(text, *, bold=False, size=21, color=INK):
    props = "<w:rFonts w:ascii='%s' w:hAnsi='%s' w:eastAsia='%s'/>" % (FONT, FONT, FONT)
    if bold:
        props += "<w:b/>"
    props += "<w:color w:val='%s'/><w:sz w:val='%d'/><w:szCs w:val='%d'/>" % (color, size, size)
    return "<w:r><w:rPr>%s</w:rPr><w:t xml:space='preserve'>%s</w:t></w:r>" % (props, xesc(text))


def w_para(text, *, bold=False, size=21, color=INK, style="", space_after=120, bullet=False):
    prefix = "<w:numPr><w:ilvl w:val='0'/><w:numId w:val='1'/></w:numPr>" if bullet else ""
    ppr = "<w:pPr>%s%s<w:spacing w:after='%d' w:line='300' w:lineRule='auto'/></w:pPr>" % (
        ("<w:pStyle w:val='%s'/>" % style) if style else "", prefix, space_after)
    return "<w:p>%s%s</w:p>" % (ppr, w_run(text, bold=bold, size=size, color=color))


def w_table(headers, rows):
    cols = len(headers) if headers else (len(rows[0]) if rows else 1)
    widths = [int(9360 / max(cols, 1))] * cols
    grid = "".join("<w:gridCol w:w='%d'/>" % w for w in widths)
    borders = "".join(
        "<w:%s w:val='single' w:sz='4' w:space='0' w:color='%s'/>" % (side, LINE)
        for side in ("top", "left", "bottom", "right", "insideH", "insideV")
    )
    out = ["<w:tbl><w:tblPr><w:tblW w:w='9360' w:type='dxa'/><w:tblBorders>%s</w:tblBorders>"
           "<w:tblCellMar><w:top w:w='80' w:type='dxa'/><w:left w:w='100' w:type='dxa'/>"
           "<w:bottom w:w='80' w:type='dxa'/><w:right w:w='100' w:type='dxa'/></w:tblCellMar></w:tblPr>"
           "<w:tblGrid>%s</w:tblGrid>" % (borders, grid)]
    all_rows = ([headers] if headers else []) + rows[:24]
    for idx, row in enumerate(all_rows):
        is_head = headers and idx == 0
        cells = []
        for ci in range(cols):
            val = row[ci] if ci < len(row) else ""
            shd = "<w:shd w:val='clear' w:fill='%s'/>" % (INK if is_head else (LIGHT if idx % 2 == 0 else "FFFFFF"))
            cell = "<w:tc><w:tcPr><w:tcW w:w='%d' w:type='dxa'/>%s</w:tcPr>%s</w:tc>" % (
                widths[ci], shd,
                w_para(val, bold=bool(is_head), size=18, color="FFFFFF" if is_head else INK, space_after=0),
            )
            cells.append(cell)
        out.append("<w:tr>" + "".join(cells) + "</w:tr>")
    out.append("</w:tbl>")
    return "".join(out)


def build_docx(report):
    body = [w_para(report["title"], bold=True, size=36, color=ACCENT, style="Title", space_after=100)]
    if report["subtitle"]:
        body.append(w_para(report["subtitle"], size=19, color=MUTED, space_after=160))
    if report["disclaimer"]:
        body.append(w_para("口径与边界：" + report["disclaimer"], size=18, color=ACCENT, space_after=220))
    for sec in report["sections"]:
        body.append(w_para(txt(sec.get("title") or "未命名章节"), bold=True, size=28, color=ACCENT,
                           style="Heading1", space_after=140))
        kpis = section_kpis(sec)
        if kpis:
            kp_rows = [[txt(k.get("label")), txt(k.get("value")), txt(k.get("note"))] for k in kpis[:4]]
            body.append(w_table(["指标", "数值", "说明"], kp_rows))
            body.append(w_para("", size=12, space_after=60))
        for b in section_bullets(sec):
            body.append(w_para(b, size=20, bullet=True, space_after=60))
        for p in section_paragraphs(sec):
            body.append(w_para(p, size=20, space_after=100))
        table = section_table(sec)
        if table:
            body.append(w_table(table["headers"], table["rows"]))
            body.append(w_para("", size=12, space_after=80))
        for n in section_notes(sec):
            body.append(w_para("说明：" + n, size=17, color=MUTED, space_after=80))
    body.append(w_para("餐饮与零售经营管理工作流技能集 · 结构化交付报告", size=16, color=MUTED, space_after=0))

    document_xml = (
        "<?xml version='1.0' encoding='UTF-8' standalone='yes'?>"
        "<w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'>"
        "<w:body>" + "".join(body) +
        "<w:sectPr><w:pgSz w:w='11906' w:h='16838'/>"
        "<w:pgMar w:top='1134' w:right='1134' w:bottom='1134' w:left='1134' w:header='720' w:footer='720'/>"
        "</w:sectPr></w:body></w:document>"
    )
    styles_xml = (
        "<?xml version='1.0' encoding='UTF-8' standalone='yes'?>"
        "<w:styles xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'>"
        "<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii='%s' w:hAnsi='%s' w:eastAsia='%s'/>"
        "<w:sz w:val='21'/></w:rPr></w:rPrDefault></w:docDefaults>" % (FONT, FONT, FONT) +
        "<w:style w:type='paragraph' w:default='1' w:styleId='Normal'><w:name w:val='Normal'/></w:style>"
        "<w:style w:type='paragraph' w:styleId='Title'><w:name w:val='Title'/></w:style>"
        "<w:style w:type='paragraph' w:styleId='Heading1'><w:name w:val='heading 1'/></w:style>"
        "</w:styles>"
    )
    numbering_xml = (
        "<?xml version='1.0' encoding='UTF-8' standalone='yes'?>"
        "<w:numbering xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'>"
        "<w:abstractNum w:abstractNumId='0'><w:lvl w:ilvl='0'><w:start w:val='1'/>"
        "<w:numFmt w:val='bullet'/><w:lvlText w:val='•'/><w:lvlJc w:val='left'/></w:lvl></w:abstractNum>"
        "<w:num w:numId='1'><w:abstractNumId w:val='0'/></w:num></w:numbering>"
    )
    content_types = (
        "<?xml version='1.0' encoding='UTF-8' standalone='yes'?>"
        "<Types xmlns='http://schemas.openxmlformats.org/package/2006/content-types'>"
        "<Default Extension='rels' ContentType='application/vnd.openxmlformats-package.relationships+xml'/>"
        "<Default Extension='xml' ContentType='application/xml'/>"
        "<Override PartName='/word/document.xml' ContentType='application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml'/>"
        "<Override PartName='/word/styles.xml' ContentType='application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml'/>"
        "<Override PartName='/word/numbering.xml' ContentType='application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml'/>"
        "<Override PartName='/docProps/core.xml' ContentType='application/vnd.openxmlformats-package.core-properties+xml'/>"
        "<Override PartName='/docProps/app.xml' ContentType='application/vnd.openxmlformats-officedocument.extended-properties+xml'/>"
        "</Types>"
    )
    root_rels = (
        "<?xml version='1.0' encoding='UTF-8' standalone='yes'?>"
        "<Relationships xmlns='http://schemas.openxmlformats.org/package/2006/relationships'>"
        "<Relationship Id='rId1' Type='http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument' Target='word/document.xml'/>"
        "<Relationship Id='rId2' Type='http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties' Target='docProps/core.xml'/>"
        "<Relationship Id='rId3' Type='http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties' Target='docProps/app.xml'/>"
        "</Relationships>"
    )
    doc_rels = (
        "<?xml version='1.0' encoding='UTF-8' standalone='yes'?>"
        "<Relationships xmlns='http://schemas.openxmlformats.org/package/2006/relationships'>"
        "<Relationship Id='rId1' Type='http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles' Target='styles.xml'/>"
        "<Relationship Id='rId2' Type='http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering' Target='numbering.xml'/>"
        "</Relationships>"
    )
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    core = (
        "<?xml version='1.0' encoding='UTF-8' standalone='yes'?>"
        "<cp:coreProperties xmlns:cp='http://schemas.openxmlformats.org/package/2006/metadata/core-properties' "
        "xmlns:dc='http://purl.org/dc/elements/1.1/' xmlns:dcterms='http://purl.org/dc/terms/' "
        "xmlns:xsi='http://www.w3.org/2001/XMLSchema-instance'>"
        "<dc:title>%s</dc:title><dc:creator>fnb-retail-ops-skill-pack</dc:creator>"
        "<dcterms:created xsi:type='dcterms:W3CDTF'>%s</dcterms:created>"
        "<dcterms:modified xsi:type='dcterms:W3CDTF'>%s</dcterms:modified></cp:coreProperties>"
    ) % (xesc(report["title"]), now, now)
    app = (
        "<?xml version='1.0' encoding='UTF-8' standalone='yes'?>"
        "<Properties xmlns='http://schemas.openxmlformats.org/officeDocument/2006/extended-properties'>"
        "<Application>fnb-retail-ops-skill-pack</Application></Properties>"
    )
    buf = tempfile.SpooledTemporaryFile()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in [
            ("[Content_Types].xml", content_types),
            ("_rels/.rels", root_rels),
            ("word/document.xml", document_xml),
            ("word/styles.xml", styles_xml),
            ("word/numbering.xml", numbering_xml),
            ("word/_rels/document.xml.rels", doc_rels),
            ("docProps/core.xml", core),
            ("docProps/app.xml", app),
        ]:
            zf.writestr(name, content.encode("utf-8"))
    buf.seek(0)
    return buf.read()


# ------------------------------- PPTX --------------------------------

P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_SHAPE_ID = [10]


def next_shape_id():
    _SHAPE_ID[0] += 1
    return _SHAPE_ID[0]


def p_textbox(x, y, cx, cy, text, *, size=18, bold=False, color=INK, fill="", align="l"):
    """Return a p:sp shape with a single text paragraph."""
    fill_xml = ("<a:solidFill><a:srgbClr val='%s'/></a:solidFill>" % fill) if fill else "<a:noFill/>"
    body_pr = "<a:bodyPr wrap='square' lIns='91440' tIns='45720' rIns='91440' bIns='45720' anchor='ctr'/>"
    rpr = "<a:rPr lang='zh-CN' sz='%d' b='%d' dirty='0'><a:solidFill><a:srgbClr val='%s'/></a:solidFill>" \
          "<a:latin typeface='%s'/><a:ea typeface='%s'/></a:rPr>" % (
              int(size * 100), 1 if bold else 0, color, FONT, FONT)
    para = "<a:p><a:pPr algn='%s'/><a:r>%s<a:t>%s</a:t></a:r></a:p>" % (align, rpr, xesc(text))
    return (
        "<p:sp><p:nvSpPr><p:cNvPr id='%d' name='TextBox'/><p:cNvSpPr txBox='1'/><p:nvPr/></p:nvSpPr>"
        "<p:spPr><a:xfrm><a:off x='%d' y='%d'/><a:ext cx='%d' cy='%d'/></a:xfrm>"
        "<a:prstGeom prst='rect'><a:avLst/></a:prstGeom>%s</p:spPr>"
        "<p:txBody>%s<a:lstStyle/>%s</p:txBody></p:sp>"
    ) % (next_shape_id(), x, y, cx, cy, fill_xml, body_pr, para)


def p_multiline(x, y, cx, cy, lines, *, size=14, color=INK, fill="", bullet=False):
    fill_xml = ("<a:solidFill><a:srgbClr val='%s'/></a:solidFill>" % fill) if fill else "<a:noFill/>"
    paras = []
    for line in lines[:8]:
        rpr = "<a:rPr lang='zh-CN' sz='%d' dirty='0'><a:solidFill><a:srgbClr val='%s'/></a:solidFill>" \
              "<a:latin typeface='%s'/><a:ea typeface='%s'/></a:rPr>" % (
                  int(size * 100), color, FONT, FONT)
        ppr = "<a:pPr marL='%d' indent='%d'><a:buChar char='•'/></a:pPr>" % (228600, -171450) if bullet else "<a:pPr/>"
        paras.append("<a:p>%s<a:r>%s<a:t>%s</a:t></a:r></a:p>" % (ppr, rpr, xesc(line)))
    return (
        "<p:sp><p:nvSpPr><p:cNvPr id='%d' name='BodyBox'/><p:cNvSpPr txBox='1'/><p:nvPr/></p:nvSpPr>"
        "<p:spPr><a:xfrm><a:off x='%d' y='%d'/><a:ext cx='%d' cy='%d'/></a:xfrm>"
        "<a:prstGeom prst='rect'><a:avLst/></a:prstGeom>%s</p:spPr>"
        "<p:txBody><a:bodyPr wrap='square' lIns='91440' tIns='45720' rIns='91440' bIns='45720'/>"
        "<a:lstStyle/>%s</p:txBody></p:sp>"
    ) % (next_shape_id(), x, y, cx, cy, fill_xml, "".join(paras))


def p_table(x, y, cx, cy, headers, rows, *, max_rows=7):
    cols = len(headers) if headers else (len(rows[0]) if rows else 1)
    if cols == 0:
        return ""
    col_w = int(cx / cols)
    grid = "".join("<a:gridCol w='%d'/>" % col_w for _ in range(cols))
    cell_borders = "".join(
        "<a:ln%s w='6350'><a:solidFill><a:srgbClr val='%s'/></a:solidFill></a:ln%s>" % (side, LINE, side)
        for side in ("L", "R", "T", "B")
    )
    cell_pr = "<a:tcPr marL='68580' marR='68580' marT='34290' marB='34290'>%s</a:tcPr>" % cell_borders

    def make_cell(text, is_head, shade):
        rpr = "<a:rPr lang='zh-CN' sz='1050' b='%d' dirty='0'><a:solidFill><a:srgbClr val='%s'/></a:solidFill>" \
              "<a:latin typeface='%s'/><a:ea typeface='%s'/></a:rPr>" % (
                  1 if is_head else 0, "FFFFFF" if is_head else INK, FONT, FONT)
        return "<a:tc>%s<a:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r>%s<a:t>%s</a:t></a:r></a:p></a:txBody>" \
               "<a:solidFill><a:srgbClr val='%s'/></a:solidFill></a:tc>" % (
                   cell_pr, rpr, xesc(text)[:180], INK if is_head else shade)

    trs = []
    if headers:
        trs.append("<a:tr h='360000'>" + "".join(
            make_cell(headers[i] if i < len(headers) else "", True, LIGHT) for i in range(cols)) + "</a:tr>")
    for ri, row in enumerate(rows[:max_rows]):
        shade = LIGHT if ri % 2 == 0 else "FFFFFF"
        trs.append("<a:tr h='320000'>" + "".join(
            make_cell(row[i] if i < len(row) else "", False, shade) for i in range(cols)) + "</a:tr>")
    return (
        "<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id='%d' name='ReportTable'/>"
        "<p:cNvGraphicFramePr/><p:nvPr/></p:nvGraphicFramePr>"
        "<p:xfrm><a:off x='%d' y='%d'/><a:ext cx='%d' cy='%d'/></p:xfrm>"
        "<a:graphic><a:graphicData uri='http://schemas.openxmlformats.org/drawingml/2006/table'>"
        "<a:tbl><a:tblPr firstRow='1' bandRow='1'/><a:tblGrid>%s</a:tblGrid>%s</a:tbl>"
        "</a:graphicData></a:graphic></p:graphicFrame>"
    ) % (next_shape_id(), x, y, cx, cy, grid, "".join(trs))


def build_pptx(report):
    _SHAPE_ID[0] = 10
    slides = []
    # Cover
    cover = [
        p_textbox(0, 0, 12192000, 140000, "", fill=ACCENT),
        p_textbox(820000, 1500000, 10500000, 1300000, report["title"], size=34, bold=True, color=INK),
        p_textbox(820000, 2900000, 10500000, 700000, report["subtitle"], size=16, color=MUTED),
        p_textbox(820000, 3900000, 10500000, 1100000,
                  "口径与边界：" + report["disclaimer"], size=12, color=ACCENT, fill="FDF2F0"),
        p_textbox(820000, 6200000, 10500000, 400000,
                  "餐饮与零售经营管理工作流技能集 · 结构化交付报告", size=11, color=MUTED),
    ]
    slides.append("".join(cover))

    for sec in report["sections"]:
        title = txt(sec.get("title") or "未命名章节")
        shapes = [
            p_textbox(0, 0, 12192000, 1100000, title, size=24, bold=True, color="FFFFFF", fill=INK),
            p_textbox(0, 1100000, 12192000, 60000, "", fill=ACCENT),
        ]
        y = 1320000
        kpis = section_kpis(sec)
        if kpis:
            kw = int(10500000 / min(len(kpis[:4]), 4))
            for i, k in enumerate(kpis[:4]):
                kx = 820000 + i * kw
                shapes.append(p_textbox(kx, y, kw - 120000, 380000,
                                        txt(k.get("label")), size=11, color=MUTED, fill=LIGHT))
                shapes.append(p_textbox(kx, y + 380000, kw - 120000, 520000,
                                        txt(k.get("value")), size=18, bold=True, color=ACCENT, fill=LIGHT))
            y += 1050000
        bullets = section_bullets(sec)
        if bullets:
            bh = min(1900000, 380000 * len(bullets[:5]) + 200000)
            shapes.append(p_multiline(820000, y, 10500000, bh, bullets[:5], size=14, bullet=True))
            y += bh + 120000
        for para in section_paragraphs(sec)[:2]:
            shapes.append(p_multiline(820000, y, 10500000, 620000, [para], size=13))
            y += 700000
        table = section_table(sec)
        if table and y < 5600000:
            shapes.append(p_table(820000, y, 10500000, 6300000 - y,
                                  table["headers"], table["rows"], max_rows=7))
            y += min(6300000 - y, 380000 * (min(len(table["rows"]), 7) + 1) + 100000)
        notes = section_notes(sec)
        if notes and y < 6200000:
            shapes.append(p_multiline(820000, y, 10500000, 300000,
                                      ["说明：" + n for n in notes[:2]], size=10, color=MUTED))
        shapes.append(p_textbox(820000, 6400000, 10500000, 300000,
                                "参数状态：%s | 仅按口径边界使用" % (report["calibration_status"] or "未声明"),
                                size=10, color=MUTED))
        slides.append("".join(shapes))

    ns = "xmlns:p='%s' xmlns:a='%s' xmlns:r='%s'" % (P_NS, A_NS, R_NS)
    slide_xmls = [
        "<?xml version='1.0' encoding='UTF-8' standalone='yes'?>"
        "<p:sld %s><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id='1' name=''/>"
        "<p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm>"
        "<a:off x='0' y='0'/><a:ext cx='0' cy='0'/><a:chOff x='0' y='0'/><a:chExt cx='0' cy='0'/>"
        "</a:xfrm></p:grpSpPr>%s</p:spTree></p:cSld>"
        "<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>" % (ns, content)
        for content in slides
    ]
    sld_id_lst = "".join(
        "<p:sldId id='%d' r:id='rId%d'/>" % (255 + i + 1, 10 + i)
        for i in range(len(slide_xmls))
    )
    presentation_xml = (
        "<?xml version='1.0' encoding='UTF-8' standalone='yes'?>"
        "<p:presentation %s><p:sldMasterIdLst><p:sldMasterId id='2147483648' r:id='rId1'/></p:sldMasterIdLst>"
        "<p:sldIdLst>%s</p:sldIdLst><p:sldSz cx='12192000' cy='6858000' type='screen16x9'/>"
        "<p:notesSz cx='6858000' cy='9144000'/></p:presentation>" % (ns, sld_id_lst)
    )
    pres_rels = [
        "<Relationship Id='rId1' Type='%s/slideMaster' Target='slideMasters/slideMaster1.xml'/>" % R_NS,
        "<Relationship Id='rId2' Type='%s/presProps' Target='presProps.xml'/>" % R_NS,
        "<Relationship Id='rId3' Type='%s/tableStyles' Target='tableStyles.xml'/>" % R_NS,
        "<Relationship Id='rId4' Type='%s/theme' Target='theme/theme1.xml'/>" % R_NS,
    ]
    pres_rels.extend(
        "<Relationship Id='rId%d' Type='%s/slide' Target='slides/slide%d.xml'/>" % (10 + i, R_NS, i + 1)
        for i in range(len(slide_xmls))
    )
    rels_xml = "<?xml version='1.0' encoding='UTF-8' standalone='yes'?>" \
               "<Relationships xmlns='http://schemas.openxmlformats.org/package/2006/relationships'>%s</Relationships>"
    slide_layout_xml = (
        "<?xml version='1.0' encoding='UTF-8' standalone='yes'?>"
        "<p:sldLayout %s type='blank' preserve='1'><p:cSld name='Blank'><p:spTree>"
        "<p:nvGrpSpPr><p:cNvPr id='1' name=''/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>"
        "<p:grpSpPr><a:xfrm><a:off x='0' y='0'/><a:ext cx='0' cy='0'/>"
        "<a:chOff x='0' y='0'/><a:chExt cx='0' cy='0'/></a:xfrm></p:grpSpPr></p:spTree></p:cSld>"
        "<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>" % ns
    )
    clr_map = "<p:clrMap bg1='lt1' tx1='dk1' bg2='lt2' tx2='dk2' accent1='accent1' accent2='accent2' " \
              "accent3='accent3' accent4='accent4' accent5='accent5' accent6='accent6' " \
              "hlink='hlink' folHlink='folHlink'/>"
    tx_styles = "<p:txStyles><p:titleStyle><a:lvl1pPr><a:defRPr/></a:lvl1pPr></p:titleStyle>" \
                "<p:bodyStyle><a:lvl1pPr><a:defRPr/></a:lvl1pPr></p:bodyStyle>" \
                "<p:otherStyle><a:lvl1pPr><a:defRPr/></a:lvl1pPr></p:otherStyle></p:txStyles>"
    slide_master_xml = (
        "<?xml version='1.0' encoding='UTF-8' standalone='yes'?>"
        "<p:sldMaster %s><p:cSld><p:spTree>"
        "<p:nvGrpSpPr><p:cNvPr id='1' name=''/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>"
        "<p:grpSpPr><a:xfrm><a:off x='0' y='0'/><a:ext cx='0' cy='0'/>"
        "<a:chOff x='0' y='0'/><a:chExt cx='0' cy='0'/></a:xfrm></p:grpSpPr>"
        "</p:spTree></p:cSld>%s<p:sldLayoutIdLst><p:sldLayoutId id='2147483649' r:id='rId1'/></p:sldLayoutIdLst>"
        "%s</p:sldMaster>" % (ns, clr_map, tx_styles)
    )
    theme_colors = [
        ("dk1", INK), ("lt1", "FFFFFF"), ("dk2", "374151"), ("lt2", LIGHT),
        ("accent1", ACCENT), ("accent2", "2E7D32"), ("accent3", "E65100"),
        ("accent4", "87CEEB"), ("accent5", "7C3AED"), ("accent6", "0F766E"),
        ("hlink", "1D4ED8"), ("folHlink", "6D28D9"),
    ]
    clr_scheme = "<a:clrScheme name='FnbRetail'>" + "".join(
        "<a:%s><a:srgbClr val='%s'/></a:%s>" % (k, v, k) for k, v in theme_colors) + "</a:clrScheme>"
    font_scheme = "<a:fontScheme name='FnbRetailFonts'><a:majorFont><a:latin typeface='%s'/>" \
                  "<a:ea typeface='%s'/><a:cs typeface='%s'/></a:majorFont>" \
                  "<a:minorFont><a:latin typeface='%s'/><a:ea typeface='%s'/><a:cs typeface='%s'/></a:minorFont>" \
                  "</a:fontScheme>" % (FONT, FONT, FONT, FONT, FONT, FONT)
    fill_list = ("<a:solidFill><a:schemeClr val='phClr'/></a:solidFill>" * 3)
    ln_list = ("<a:ln w='9525'><a:solidFill><a:schemeClr val='phClr'/></a:solidFill></a:ln>" * 3)
    effect_list = ("<a:effectStyle><a:effectLst/></a:effectStyle>" * 3)
    theme_xml = (
        "<?xml version='1.0' encoding='UTF-8' standalone='yes'?>"
        "<a:theme xmlns:a='%s' name='FnbRetailTheme'><a:themeElements>%s%s"
        "<a:fmtScheme name='FnbRetailFmt'><a:fillStyleLst>%s</a:fillStyleLst>"
        "<a:lnStyleLst>%s</a:lnStyleLst><a:effectStyleLst>%s</a:effectStyleLst>"
        "<a:bgFillStyleLst>%s</a:bgFillStyleLst></a:fmtScheme>"
        "</a:themeElements></a:theme>"
    ) % (A_NS, clr_scheme, font_scheme, fill_list, ln_list, effect_list, fill_list)
    pres_props = "<?xml version='1.0' encoding='UTF-8' standalone='yes'?><p:presentationPr %s/>" % ns
    table_styles = "<?xml version='1.0' encoding='UTF-8' standalone='yes'?><a:tblStyleLst xmlns:a='%s' def='{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}'/>" % A_NS
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    core = (
        "<?xml version='1.0' encoding='UTF-8' standalone='yes'?>"
        "<cp:coreProperties xmlns:cp='http://schemas.openxmlformats.org/package/2006/metadata/core-properties' "
        "xmlns:dc='http://purl.org/dc/elements/1.1/' xmlns:dcterms='http://purl.org/dc/terms/' "
        "xmlns:xsi='http://www.w3.org/2001/XMLSchema-instance'>"
        "<dc:title>%s</dc:title><dc:creator>fnb-retail-ops-skill-pack</dc:creator>"
        "<dcterms:created xsi:type='dcterms:W3CDTF'>%s</dcterms:created></cp:coreProperties>"
    ) % (xesc(report["title"]), now)
    app = (
        "<?xml version='1.0' encoding='UTF-8' standalone='yes'?>"
        "<Properties xmlns='http://schemas.openxmlformats.org/officeDocument/2006/extended-properties'>"
        "<Application>fnb-retail-ops-skill-pack</Application><Slides>%d</Slides></Properties>" % len(slide_xmls)
    )
    overrides = [
        "<Override PartName='/ppt/presentation.xml' ContentType='application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml'/>",
        "<Override PartName='/ppt/slideMasters/slideMaster1.xml' ContentType='application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml'/>",
        "<Override PartName='/ppt/slideLayouts/slideLayout1.xml' ContentType='application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml'/>",
        "<Override PartName='/ppt/theme/theme1.xml' ContentType='application/vnd.openxmlformats-officedocument.theme+xml'/>",
        "<Override PartName='/ppt/presProps.xml' ContentType='application/vnd.openxmlformats-officedocument.presentationml.presProps+xml'/>",
        "<Override PartName='/ppt/tableStyles.xml' ContentType='application/vnd.openxmlformats-officedocument.presentationml.tableStyles+xml'/>",
        "<Override PartName='/docProps/core.xml' ContentType='application/vnd.openxmlformats-package.core-properties+xml'/>",
        "<Override PartName='/docProps/app.xml' ContentType='application/vnd.openxmlformats-officedocument.extended-properties+xml'/>",
    ]
    overrides.extend(
        "<Override PartName='/ppt/slides/slide%d.xml' ContentType='application/vnd.openxmlformats-officedocument.presentationml.slide+xml'/>" % (i + 1)
        for i in range(len(slide_xmls))
    )
    content_types = (
        "<?xml version='1.0' encoding='UTF-8' standalone='yes'?>"
        "<Types xmlns='http://schemas.openxmlformats.org/package/2006/content-types'>"
        "<Default Extension='rels' ContentType='application/vnd.openxmlformats-package.relationships+xml'/>"
        "<Default Extension='xml' ContentType='application/xml'/>%s</Types>" % "".join(overrides)
    )
    root_rels = rels_xml % (
        "<Relationship Id='rId1' Type='%s/officeDocument' Target='ppt/presentation.xml'/>" % R_NS +
        "<Relationship Id='rId2' Type='http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties' Target='docProps/core.xml'/>" +
        "<Relationship Id='rId3' Type='%s/extended-properties' Target='docProps/app.xml'/>" % R_NS
    )
    master_rels = rels_xml % (
        "<Relationship Id='rId1' Type='%s/slideLayout' Target='../slideLayouts/slideLayout1.xml'/>" % R_NS +
        "<Relationship Id='rId2' Type='%s/theme' Target='../theme/theme1.xml'/>" % R_NS
    )
    layout_rels = rels_xml % (
        "<Relationship Id='rId1' Type='%s/slideMaster' Target='../slideMasters/slideMaster1.xml'/>" % R_NS
    )
    slide_rels = rels_xml % (
        "<Relationship Id='rId1' Type='%s/slideLayout' Target='../slideLayouts/slideLayout1.xml'/>" % R_NS
    )
    buf = tempfile.SpooledTemporaryFile()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        files = [
            ("[Content_Types].xml", content_types),
            ("_rels/.rels", root_rels),
            ("ppt/presentation.xml", presentation_xml),
            ("ppt/_rels/presentation.xml.rels", rels_xml % "".join(pres_rels)),
            ("ppt/slideMasters/slideMaster1.xml", slide_master_xml),
            ("ppt/slideMasters/_rels/slideMaster1.xml.rels", master_rels),
            ("ppt/slideLayouts/slideLayout1.xml", slide_layout_xml),
            ("ppt/slideLayouts/_rels/slideLayout1.xml.rels", layout_rels),
            ("ppt/theme/theme1.xml", theme_xml),
            ("ppt/presProps.xml", pres_props),
            ("ppt/tableStyles.xml", table_styles),
            ("docProps/core.xml", core),
            ("docProps/app.xml", app),
        ]
        for i, sx in enumerate(slide_xmls):
            files.append(("ppt/slides/slide%d.xml" % (i + 1), sx))
            files.append(("ppt/slides/_rels/slide%d.xml.rels" % (i + 1), slide_rels))
        for name, content in files:
            zf.writestr(name, content.encode("utf-8"))
    buf.seek(0)
    return buf.read()


# ------------------------------- CLI ---------------------------------

def main():
    parser = argparse.ArgumentParser(description="Export reports to HTML, PDF, DOCX and PPTX")
    parser.add_argument("--input", help="Structured report JSON path")
    parser.add_argument("--plan", help="run_workflow.py --json plan path (auto converted)")
    parser.add_argument("--formats", default="all", help="Comma list of html,pdf,docx,pptx or all")
    parser.add_argument("--out-dir", default=".", help="Output directory")
    parser.add_argument("--basename", default="", help="Output file stem")
    parser.add_argument("--edge", default="", help="Override Microsoft Edge executable path")
    args = parser.parse_args()

    if bool(args.input) == bool(args.plan):
        print("Error: specify exactly one of --input or --plan", file=sys.stderr)
        return 2
    src = Path(args.input or args.plan).resolve()
    if not src.exists():
        print("Error: input not found: %s" % src, file=sys.stderr)
        return 2
    report = normalize_report(load_json(src))

    if args.formats.strip().lower() == "all":
        fmts = list(FORMATS)
    else:
        fmts = [f.strip().lower() for f in args.formats.split(",") if f.strip()]
    invalid = [f for f in fmts if f not in FORMATS]
    if invalid:
        print("Error: unsupported formats: %s" % ", ".join(invalid), file=sys.stderr)
        return 2

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = args.basename or re.sub(r"[^\w\u4e00-\u9fff-]+", "_", report["title"])[:48] or "report"
    results = {}
    html_path = out_dir / (stem + ".html")
    for fmt in fmts:
        try:
            if fmt == "html":
                html_path.write_text(render_html(report), encoding="utf-8")
                results[fmt] = str(html_path)
            elif fmt == "pdf":
                if not html_path.exists():
                    html_path.write_text(render_html(report), encoding="utf-8")
                    results["html"] = str(html_path)
                results[fmt] = write_pdf(html_path, out_dir / (stem + ".pdf"), args.edge)
            elif fmt == "docx":
                target = out_dir / (stem + ".docx")
                target.write_bytes(build_docx(report))
                results[fmt] = str(target)
            elif fmt == "pptx":
                target = out_dir / (stem + ".pptx")
                target.write_bytes(build_pptx(report))
                results[fmt] = str(target)
        except Exception as exc:
            print("Error exporting %s: %s" % (fmt, exc), file=sys.stderr)
            if results:
                print("Partial outputs: %s" % json.dumps(results, ensure_ascii=False))
            return 1
    print(json.dumps({"title": report["title"], "outputs": results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
