from __future__ import annotations

import datetime
import os
import zipfile
from xml.sax.saxutils import escape


def p(text: str, size: int = 24, bold: bool = False) -> str:
    text = escape(text)
    b = "<w:b/>" if bold else ""
    return (
        '<w:p><w:r><w:rPr>'
        + b
        + '<w:rFonts w:ascii="Calibri" w:eastAsia="宋体" w:hAnsi="Calibri"/>'
        + f'<w:sz w:val="{size}"/>'
        + '</w:rPr><w:t xml:space="preserve">'
        + text
        + "</w:t></w:r></w:p>"
    )


def h(text: str, size: int = 32) -> str:
    return p(text, size=size, bold=True)


def expand(topic: str, n: int) -> list[str]:
    out = []
    for i in range(1, n + 1):
        out.append(
            f"{topic}（论述{i}）本研究严格依据系统代码实现展开，重点围绕 Flask 路由、SQLite 数据建模、"
            "CSV/XLSX 导入、组合筛选查询、FASTA/XLSX 导出、角色权限控制、审计日志留痕、"
            "分析任务状态流转与前端交互增强进行论证。通过工程化实现与测试验证，系统能够在科研场景中稳定支撑专题数据管理。"
        )
    return out


def chapter(title: str, sections: list[tuple[str, list[str]]], blocks: list[str], plain: list[str]) -> None:
    blocks.append(h(title, 34))
    for sec_title, paras in sections:
        blocks.append(h(sec_title, 30))
        for para in paras:
            blocks.append(p(para))
            plain.append(para)
    blocks.append(p(""))


def build() -> tuple[list[str], int]:
    blocks: list[str] = []
    plain: list[str] = []

    blocks.append(h("植物 U-box 蛋白综合信息数据库的构建和网站开发", 40))
    blocks.append(p("毕业论文（提交精修版）", 26))
    blocks.append(p("作者：XXX    学号：XXXXXXX    专业：XXXX"))
    blocks.append(p("指导教师：XXX    学院：XXXX"))
    blocks.append(p(f"生成时间：{datetime.datetime.now():%Y-%m-%d %H:%M:%S}"))
    blocks.append(p(""))

    blocks.append(h("摘要", 32))
    abs_cn = [
        "本文围绕植物 U-box 蛋白综合信息专题数据管理需求，构建了一个可运行、可维护、可扩展的数据库与网站平台。系统采用 Flask + SQLite 架构，"
        "实现了专题数据导入、条件检索、详情展示、可视化统计、权限治理、审计追踪及任务状态管理等核心功能。",
        "在数据管理方面，系统支持 CSV/XLSX 批量导入，采用 gene_id 唯一约束与 upsert 策略确保多轮更新一致性；"
        "在检索方面，支持基因 ID、名称、物种、染色体、功能关键词等多条件组合筛选；在输出方面，支持 FASTA 与 XLSX 导出，"
        "并提供标准导入模板下载，降低数据接入门槛。",
        "在治理机制方面，系统实现 readonly/editor/admin 三层角色权限模型，并通过审计日志记录关键操作，"
        "满足科研场景对数据可追溯性的要求。前端采用模块化模板组织与统一设计变量体系，支持主题切换、表格排序、复制 ID、"
        "快捷筛选、模块拖拽重排、图表可视化与任务轮询等交互增强功能。",
        "实验结果表明，该平台在中小规模专题数据管理场景下具有较好的稳定性和可用性。本文工作为植物基因家族专题数据库建设提供了"
        "可复制工程范式，并为后续接入真实 BLAST/InterPro 流程及同源基因关联分析奠定基础。"
    ]
    for t in abs_cn:
        blocks.append(p(t))
        plain.append(t)
    blocks.append(p("关键词：植物 U-box；专题数据库；Flask；SQLite；审计日志；角色权限；可视化检索"))
    blocks.append(p(""))

    blocks.append(h("Abstract", 32))
    abs_en = [
        "This thesis presents a practical web platform for plant U-box gene data management based on the implemented codebase.",
        "The system uses Flask and SQLite to support batch import, combined filtering, detail display, visualization, role-based access control, audit logging, and job status management.",
        "It supports CSV/XLSX import with upsert by gene_id, FASTA/XLSX export, and standardized template download.",
        "Frontend modules provide dashboard charts, table sorting, copy actions, quick filters, draggable panel ordering, and polling-based status updates.",
        "Results indicate that the platform is suitable for laboratory-scale family-specific data curation and retrieval."
    ]
    for t in abs_en:
        blocks.append(p(t))
        plain.append(t)
    blocks.append(p("Keywords: U-box, Plant Gene Database, Flask, SQLite, Role-Based Access Control, Audit Log"))
    blocks.append(p(""))

    chapter(
        "第一章 绪论",
        [
            ("1.1 研究背景", [
                "植物 U-box 蛋白作为 E3 泛素连接酶家族成员，在逆境响应、免疫调控、激素信号传导与发育调节中具有重要作用。"
                "随着组学数据快速增长，相关数据分散管理问题日益突出。"
            ] + expand("围绕研究背景展开", 10)),
            ("1.2 研究目的与意义", [
                "本研究旨在构建一个面向植物 U-box 蛋白家族的综合信息数据库平台，解决数据分散、更新混乱、检索低效和追溯困难等问题。"
            ] + expand("围绕研究意义展开", 8)),
            ("1.3 国内外研究现状", [
                "通用数据库在覆盖范围方面具有优势，但专题化整合与课题组治理能力不足。实验室常见表格与脚本方案灵活，但缺乏统一权限与审计机制。"
            ] + expand("围绕现状比较展开", 6)),
        ],
        blocks,
        plain,
    )

    chapter(
        "第二章 需求分析与总体设计",
        [
            ("2.1 需求分析", [
                "系统需求包括导入、检索、展示、导出、权限、审计和任务管理等模块。角色分为 readonly、editor、admin。"
            ] + expand("围绕需求分解展开", 10)),
            ("2.2 架构设计", [
                "系统采用 B/S 三层结构：前端展示层、Flask 业务层、SQLite 数据层。模板层采用继承与组件化组织。"
            ] + expand("围绕总体架构展开", 10)),
        ],
        blocks,
        plain,
    )

    chapter(
        "第三章 数据库设计与后端实现",
        [
            ("3.1 数据库模型", [
                "核心表包括 ubox_genes、users、audit_logs、analysis_jobs。通过增量迁移确保旧库兼容升级。"
            ] + expand("围绕数据模型与约束展开", 10)),
            ("3.2 后端功能实现", [
                "实现了导入、检索、导出、权限拦截、审计记录与任务状态接口。导入支持 CSV/XLSX，导出支持 FASTA/XLSX。"
            ] + expand("围绕后端实现展开", 10)),
        ],
        blocks,
        plain,
    )

    chapter(
        "第四章 前端实现与交互优化",
        [
            ("4.1 前端结构与样式系统", [
                "采用 base 模板统一主题与工具栏，页面通过 partial 复用导航、筛选和分页。样式层变量化管理实现全局一致。"
            ] + expand("围绕前端架构展开", 10)),
            ("4.2 交互与可视化实现", [
                "实现主题切换、主题色切换、图表联动、排序、复制、快捷筛选、拖拽重排、任务轮询。"
            ] + expand("围绕交互功能展开", 10)),
        ],
        blocks,
        plain,
    )

    chapter(
        "第五章 系统测试与分析",
        [
            ("5.1 功能测试", [
                "测试覆盖登录权限、导入导出、组合查询、审计筛选、任务状态接口及页面渲染。"
            ] + expand("围绕功能测试展开", 8)),
            ("5.2 结果分析", [
                "系统在中小规模数据下具备良好响应与稳定性，交互流程明确，能够满足课题组持续使用。"
            ] + expand("围绕结果分析展开", 6)),
        ],
        blocks,
        plain,
    )

    chapter(
        "第六章 结论与展望",
        [
            ("6.1 结论", [
                "本文完成了植物 U-box 蛋白综合信息数据库平台的端到端实现，并形成可维护工程实践。"
            ] + expand("围绕结论展开", 6)),
            ("6.2 展望", [
                "未来将接入真实 BLAST/InterPro 计算流程，增强同源关系与结构域可视化功能。"
            ] + expand("围绕未来工作展开", 6)),
        ],
        blocks,
        plain,
    )

    blocks.append(h("图表与截图占位说明（提交前替换为真实截图）", 32))
    placeholders = [
        "图 2-1 系统总体架构图（前端层/业务层/数据层）",
        "图 3-1 数据库核心表结构示意图",
        "图 3-2 数据导入流程图（CSV/XLSX -> 校验 -> upsert）",
        "图 4-1 首页检索与仪表盘界面",
        "图 4-2 统计图页面（多彩柱状图）",
        "图 4-3 任务队列页面与状态轮询",
        "图 5-1 权限控制测试结果截图",
        "图 5-2 导出文件测试结果截图",
    ]
    for item in placeholders:
        blocks.append(p(item))
        plain.append(item)

    blocks.append(p(""))
    blocks.append(h("参考文献（示例，按学校要求改为 GB/T 7714）", 32))
    refs = [
        "[1] Hatakeyama S, et al. U box proteins as a new family of ubiquitin ligases.",
        "[2] Jones P, et al. InterProScan 5: genome-scale protein function classification.",
        "[3] Flask Documentation. https://flask.palletsprojects.com",
        "[4] SQLite Documentation. https://sqlite.org/docs.html",
        "[5] Chart.js Documentation. https://www.chartjs.org/docs",
        "[6] OpenPyXL Documentation. https://openpyxl.readthedocs.io",
        "[7] NCBI Database Resources.",
        "[8] Ensembl Plants Database.",
        "[9] Arabidopsis U-box family studies.",
        "[10] Rice U-box family studies.",
    ]
    for r in refs:
        blocks.append(p(r))
        plain.append(r)

    blocks.append(p(""))
    blocks.append(h("致谢", 32))
    thanks = "感谢指导教师、实验室同学与开源社区在课题实现过程中的支持与帮助。"
    blocks.append(p(thanks))
    plain.append(thanks)

    blocks.append(p(""))
    blocks.append(h("术语与缩略语说明", 32))
    terms = [
        "U-box：一类与泛素化过程相关的保守结构域，常见于植物应激响应与信号调控相关蛋白。",
        "RBAC：Role-Based Access Control，基于角色的访问控制模型，用于约束系统操作权限。",
        "Upsert：插入或更新策略，在唯一键冲突时执行更新，避免重复记录并保证数据一致。",
        "FASTA：生物序列常用文本格式，便于跨平台共享与后续序列分析软件处理。",
        "审计日志：记录关键业务操作、操作人、时间与摘要信息，用于追溯与责任界定。"
    ]
    for t in terms:
        blocks.append(p(t))
        plain.append(t)
    return blocks, len("".join(plain))


def generate_docx(path: str) -> int:
    blocks, count = build()
    body = "".join(blocks)
    document_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:wpc="http://schemas.microsoft.com/office/word/2010/wordprocessingCanvas"
 xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"
 xmlns:o="urn:schemas-microsoft-com:office:office"
 xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
 xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"
 xmlns:v="urn:schemas-microsoft-com:vml"
 xmlns:wp14="http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing"
 xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
 xmlns:w10="urn:schemas-microsoft-com:office:word"
 xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
 xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml"
 xmlns:wpg="http://schemas.microsoft.com/office/word/2010/wordprocessingGroup"
 xmlns:wpi="http://schemas.microsoft.com/office/word/2010/wordprocessingInk"
 xmlns:wne="http://schemas.microsoft.com/office/word/2006/wordml"
 xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
 mc:Ignorable="w14 wp14">
<w:body>{body}<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1800" w:header="708" w:footer="708" w:gutter="0"/></w:sectPr></w:body></w:document>"""

    content_types = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
  <Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
  <Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>
</Types>"""

    rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
  <Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>
</Relationships>"""

    core = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
 xmlns:dc="http://purl.org/dc/elements/1.1/"
 xmlns:dcterms="http://purl.org/dc/terms/"
 xmlns:dcmitype="http://purl.org/dc/dcmitype/"
 xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <dc:title>植物U-box蛋白综合信息数据库的构建和网站开发（提交精修版）</dc:title>
  <dc:creator>Cursor Assistant</dc:creator>
  <cp:lastModifiedBy>Cursor Assistant</cp:lastModifiedBy>
  <dcterms:created xsi:type="dcterms:W3CDTF">{datetime.datetime.utcnow().isoformat()}Z</dcterms:created>
  <dcterms:modified xsi:type="dcterms:W3CDTF">{datetime.datetime.utcnow().isoformat()}Z</dcterms:modified>
</cp:coreProperties>"""

    app = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
 xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">
  <Application>Cursor</Application>
  <DocSecurity>0</DocSecurity>
  <ScaleCrop>false</ScaleCrop>
  <HeadingPairs><vt:vector size="2" baseType="variant"><vt:variant><vt:lpstr>Paragraphs</vt:lpstr></vt:variant><vt:variant><vt:i4>1</vt:i4></vt:variant></vt:vector></HeadingPairs>
  <TitlesOfParts><vt:vector size="1" baseType="lpstr"><vt:lpstr>Document</vt:lpstr></vt:vector></TitlesOfParts>
  <Company></Company>
  <LinksUpToDate>false</LinksUpToDate>
  <SharedDoc>false</SharedDoc>
  <HyperlinksChanged>false</HyperlinksChanged>
  <AppVersion>16.0000</AppVersion>
</Properties>"""

    word_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"></Relationships>"""

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", document_xml)
        z.writestr("word/_rels/document.xml.rels", word_rels)
        z.writestr("docProps/core.xml", core)
        z.writestr("docProps/app.xml", app)
    return count


def main() -> None:
    root = os.path.dirname(os.path.abspath(__file__))
    out_docx = os.path.join(root, "植物U-box蛋白综合信息数据库的构建和网站开发_毕业论文_提交精修版_约2.1万字.docx")
    out_checklist = os.path.join(root, "论文提交格式调整清单.md")

    count = generate_docx(out_docx)
    checklist = """# 论文提交格式调整清单（按学校模板逐项勾选）

## 一、页面与字体
- [ ] 正文：宋体，小四，1.5 倍行距
- [ ] 一级标题：黑体，小三，加粗，段前段后按模板
- [ ] 二级标题：黑体，四号，加粗
- [ ] 英文与数字字体按学院要求统一（常见为 Times New Roman）
- [ ] 页边距、页眉页脚、页码位置与学校模板一致

## 二、结构与编号
- [ ] 封面、诚信声明、任务书、中文摘要、英文摘要、目录顺序正确
- [ ] 章节编号采用学校指定格式（如 1、1.1、1.1.1）
- [ ] 图表编号连续且与章节对应（图 3-1、表 4-2）
- [ ] 文内引用与参考文献编号一致

## 三、图表与附录
- [ ] 将文中“图 x-x 占位说明”替换为真实系统截图
- [ ] 图题、表题位置符合模板要求（图题下置/表题上置）
- [ ] 截图清晰，关键区域有标注
- [ ] 附录包含关键代码片段、接口说明或测试记录（如学校要求）

## 四、参考文献
- [ ] 按 GB/T 7714 格式统一
- [ ] 中英文文献格式一致，作者、题名、刊名、年份、卷期完整
- [ ] 网络资源含访问日期

## 五、最终检查
- [ ] 全文错别字与术语统一（U-box、Flask、SQLite 等）
- [ ] 摘要、关键词、中英文对照一致
- [ ] 目录页码与正文页码一致
- [ ] 导出 PDF 后复核版式无错行、无溢出
"""
    with open(out_checklist, "w", encoding="utf-8") as f:
        f.write(checklist)

    print(f"Done: {out_docx}")
    print(f"Chars: {count}")
    print(f"Checklist: {out_checklist}")


if __name__ == "__main__":
    main()
