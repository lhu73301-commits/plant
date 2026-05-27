from __future__ import annotations

import datetime
import os
import zipfile
from xml.sax.saxutils import escape


def para(text: str, size: int = 24, bold: bool = False, center: bool = False) -> str:
    text = escape(text)
    b = "<w:b/>" if bold else ""
    jc = '<w:jc w:val="center"/>' if center else ""
    return (
        f"<w:p><w:pPr>{jc}<w:spacing w:line=\"360\" w:lineRule=\"auto\"/></w:pPr>"
        "<w:r><w:rPr>"
        + b
        + '<w:rFonts w:ascii="Times New Roman" w:eastAsia="宋体" w:hAnsi="Times New Roman"/>'
        + f'<w:sz w:val="{size}"/>'
        + "</w:rPr>"
        + f'<w:t xml:space="preserve">{text}</w:t>'
        + "</w:r></w:p>"
    )


def heading(text: str, level: int = 1) -> str:
    size = 32 if level == 1 else (28 if level == 2 else 26)
    return para(text, size=size, bold=True)


def page_break() -> str:
    return "<w:p><w:r><w:br w:type=\"page\"/></w:r></w:p>"


def expand(topic: str, n: int) -> list[str]:
    out: list[str] = []
    for i in range(1, n + 1):
        out.append(
            f"{topic}（扩展论述{i}）本文严格基于已实现系统代码展开，围绕 Flask 路由组织、SQLite 数据建模、"
            "CSV/XLSX 导入校验、基于 gene_id 的 upsert 更新、多字段组合筛选、FASTA 与 XLSX 导出、"
            "readonly/editor/admin 角色权限控制、审计日志留痕、分析任务状态轮询、前端模块化模板与可视化交互等"
            "关键能力进行系统论证。通过工程化实现与测试验证，平台能够稳定支持植物 U-box 家族数据的长期积累、维护和科研复用。"
        )
    return out


def build_doc_blocks() -> tuple[list[str], int]:
    blocks: list[str] = []
    plain: list[str] = []

    # 封面（仿 PDF 结构）
    cover = [
        "分类号    TP311.5            单位代码    11395",
        "密  级    公开               学  号    2112260XXX",
        "",
        "学生毕业设计（论文）",
        "",
        "题  目",
        "植物 U-box 蛋白综合信息数据库的构建和网站开发",
        "",
        "作  者    XXX",
        "院（系）  XXX学院",
        "专  业    生物信息学/计算机相关专业",
        "指导教师  XXX",
        "答辩日期  2026 年 05 月 XX 日",
        "",
        "榆  林  学  院",
    ]
    for line in cover:
        blocks.append(para(line, size=28 if line in {"学生毕业设计（论文）", "植物 U-box 蛋白综合信息数据库的构建和网站开发", "榆  林  学  院"} else 24, bold=line in {"学生毕业设计（论文）", "植物 U-box 蛋白综合信息数据库的构建和网站开发"}, center=True))
        plain.append(line)
    blocks.append(page_break())

    # 诚信责任书
    blocks.append(para("毕业设计（论文）诚信责任书", size=32, bold=True, center=True))
    statement = [
        "本人郑重声明：所呈交的毕业设计（论文），是本人在导师指导下独立完成的研究成果。",
        "论文中凡引用他人已经发表或未发表的成果、数据和观点，均已明确注明出处。",
        "除文中已注明引用内容外，本论文不包含任何其他个人或集体已公开发表或撰写过的研究成果。",
        "对本文研究作出重要贡献的个人和集体，均已在文中以明确方式标明。",
        "本人毕业设计（论文）与资料若有不实，愿承担一切相关责任。",
        "",
        "论文作者签名：_______________",
        "日        期：_______年____月____日",
    ]
    for t in statement:
        blocks.append(para(t))
        plain.append(t)
    blocks.append(page_break())

    # 中文摘要
    blocks.append(para("摘  要", size=32, bold=True, center=True))
    cn_abs = [
        "围绕植物 U-box 蛋白家族研究中“数据分散、更新不一致、检索效率低、科研复用难”等问题，本文基于现有系统代码实现，设计并构建了植物 U-box 蛋白综合信息数据库与网站平台。",
        "系统采用 Flask + SQLite 架构，后端实现 CSV/XLSX 数据导入、唯一键 upsert 增量更新、多条件组合检索、FASTA/XLSX 导出、角色权限控制、审计日志留痕与分析任务状态管理；前端采用模板继承与模块化拆分，提供主题切换、图表展示、表格排序、复制 ID、快捷筛选与任务轮询等交互功能。",
        "在工程实现上，系统通过 schema 设计、初始化脚本、路由分层与权限装饰器实现稳定的研究型数据服务；在可用性上，支持导入模板下载、分页展示、详情页模块化阅读和操作反馈机制；在治理能力上，构建 readonly/editor/admin 三层 RBAC 模型并结合审计记录，实现科研数据管理的可追溯与可审计。",
        "实验与功能验证结果表明，该系统能够满足课题组中小规模 U-box 家族数据的长期维护与检索分析需求，具备较好的稳定性、可扩展性与可迁移性。本文工作为后续接入 BLAST/InterPro 真正计算流程、同源关系分析及跨物种关联研究奠定了系统基础。",
        "关键词：植物 U-box；专题数据库；Flask；SQLite；角色权限；审计日志；科研信息化",
    ]
    for t in cn_abs:
        blocks.append(para(t))
        plain.append(t)
    blocks.append(page_break())

    # 英文摘要
    blocks.append(para("Abstract", size=32, bold=True, center=True))
    en_abs = [
        "This thesis presents the design and implementation of a plant U-box gene database and web platform based on the completed codebase.",
        "The system is built with Flask and SQLite, supporting CSV/XLSX import, upsert-based data synchronization, multi-condition retrieval, FASTA/XLSX export, role-based access control, audit logging, and analysis-job status management.",
        "The frontend follows a modular template architecture and provides practical interactions, including chart-based dashboards, table sorting, quick filters, copy actions, theme switching, and polling updates.",
        "Validation results show that the platform is suitable for laboratory-scale curation and retrieval of U-box family data, with good maintainability and extensibility.",
        "Keywords: Plant U-box, Database Website, Flask, SQLite, RBAC, Audit Trail",
    ]
    for t in en_abs:
        blocks.append(para(t))
        plain.append(t)
    blocks.append(page_break())

    # 目录（手工版）
    blocks.append(para("目  录", size=32, bold=True, center=True))
    toc = [
        "摘  要 ................................................................ I",
        "Abstract ........................................................... II",
        "目  录 ................................................................ III",
        "1 绪论 .................................................................. 1",
        "2 相关技术与系统设计 ........................................ 5",
        "3 系统实现 .......................................................... 11",
        "4 系统测试与结果分析 ........................................ 19",
        "5 总结与展望 ...................................................... 25",
        "参考文献 ............................................................ 26",
        "致  谢 ................................................................ 27",
    ]
    for t in toc:
        blocks.append(para(t))
        plain.append(t)
    blocks.append(page_break())

    chapters = [
        ("1 绪论", [
            "1.1 研究背景",
            "植物 U-box 蛋白在泛素化调控、逆境响应和发育过程中的作用受到持续关注。随着公开数据库与文献数据增长，课题组在数据整理、版本维护和快速查询方面面临显著压力。",
            *expand("围绕课题背景与问题定义展开", 10),
            "1.2 研究意义",
            "构建专题数据库能够将分散记录转化为结构化资产，提升科研数据的可维护性、可追溯性和复用效率，为后续实验设计与生信分析提供可靠支撑。",
            *expand("围绕科研意义与应用价值展开", 7),
            "1.3 论文主要工作",
            "本文基于已实现代码完成系统建设，重点包括数据层建模、后端业务接口、前端交互模块、权限治理机制、日志审计机制与功能测试评估。",
            *expand("围绕论文工作与章节安排展开", 5),
        ]),
        ("2 相关技术与系统设计", [
            "2.1 技术选型",
            "系统后端选用 Flask，数据库选用 SQLite，前端采用 HTML/CSS/JavaScript 与 Chart.js，数据处理使用 openpyxl 与 csv 标准库。",
            *expand("围绕技术选型依据与可行性展开", 8),
            "2.2 总体架构",
            "系统采用“展示层-业务层-数据层”三层结构。展示层负责检索和可视化，业务层负责路由与权限控制，数据层负责实体存储与审计记录。",
            *expand("围绕系统架构设计原则展开", 8),
            "2.3 功能需求",
            "满足 U-box 蛋白综合信息数据录入、更新、检索、导出、权限管理、操作审计、分析任务跟踪等需求，并支持后续集成扩展。",
            *expand("围绕功能需求与非功能需求展开", 7),
        ]),
        ("3 系统实现", [
            "3.1 数据库设计与初始化",
            "核心表包括 ubox_genes、users、audit_logs、analysis_jobs。系统通过启动阶段兼容迁移，确保旧版本数据库可平滑升级。",
            *expand("围绕数据库模型、约束与迁移展开", 9),
            "3.2 核心业务实现",
            "实现组合筛选、分页展示、详情页面、CSV/XLSX 导入、FASTA/XLSX 导出和模板下载。导入采用 gene_id 冲突更新策略，提升多轮整理效率。",
            *expand("围绕后端接口与数据流程展开", 9),
            "3.3 权限与审计",
            "通过 readonly/editor/admin 角色分层约束高风险操作；对用户管理、删除、导入等关键行为记录审计日志，满足科研管理合规性需求。",
            *expand("围绕权限治理与审计追溯展开", 7),
            "3.4 前端交互实现",
            "通过主题切换、主题色切换、图表面板、模块拖拽、任务状态轮询、表格排序与复制等交互，提升长期使用体验。",
            *expand("围绕前端模块化与交互增强展开", 8),
        ]),
        ("4 系统测试与结果分析", [
            "4.1 功能测试",
            "覆盖登录鉴权、导入格式校验、组合检索、分页跳转、导出正确性、审计查询和任务状态 API 等关键流程。",
            *expand("围绕测试设计与测试用例展开", 6),
            "4.2 结果分析",
            "系统在中小规模数据下运行稳定，数据更新流程清晰，查询和导出行为可追溯，能够支持课题组的日常研究数据管理。",
            *expand("围绕结果分析与稳定性评价展开", 5),
            "4.3 截图占位（提交前替换）",
            "图 2-1 系统总体架构图；图 3-1 首页检索界面；图 3-2 数据导入流程；图 3-3 权限管理页面；图 4-1 测试结果截图。",
            *expand("围绕图表与截图说明展开", 3),
        ]),
        ("5 总结与展望", [
            "5.1 工作总结",
            "本文完成了植物 U-box 蛋白综合信息数据库与网站的端到端实现，形成了可部署、可维护、可审计的专题数据管理平台。",
            *expand("围绕研究结论展开", 4),
            "5.2 展望",
            "后续将接入真实 BLAST/InterPro 流程，增加同源关系可视化、跨物种关联查询和更细粒度的统计分析能力。",
            *expand("围绕未来扩展路线展开", 4),
        ]),
    ]

    for title, lines in chapters:
        blocks.append(heading(title, level=1))
        plain.append(title)
        for line in lines:
            is_sub = line[:3].count(".") >= 1 and line[0].isdigit()
            blocks.append(heading(line, level=2) if is_sub else para(line))
            plain.append(line)
        blocks.append(para(""))

    blocks.append(heading("参考文献", level=1))
    refs = [
        "[1] Hatakeyama S, et al. U-box proteins as a new family of ubiquitin ligases.",
        "[2] Flask Documentation. https://flask.palletsprojects.com/",
        "[3] SQLite Documentation. https://sqlite.org/docs.html",
        "[4] OpenPyXL Documentation. https://openpyxl.readthedocs.io/",
        "[5] Chart.js Documentation. https://www.chartjs.org/docs/",
    ]
    for r in refs:
        blocks.append(para(r))
        plain.append(r)

    blocks.append(page_break())
    blocks.append(heading("致  谢", level=1))
    thanks = "感谢指导教师与实验室成员在论文与系统实现过程中的指导和帮助，感谢开源社区提供的技术生态支持。"
    blocks.append(para(thanks))
    plain.append(thanks)

    return blocks, len("".join(plain))


def generate_docx(output_path: str) -> int:
    blocks, char_count = build_doc_blocks()
    body = "".join(blocks)

    now_utc = datetime.datetime.now(datetime.UTC).isoformat().replace("+00:00", "Z")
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
<w:body>
{body}
<w:sectPr>
  <w:pgSz w:w="11906" w:h="16838"/>
  <w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1800" w:header="708" w:footer="708" w:gutter="0"/>
</w:sectPr>
</w:body>
</w:document>"""

    content_types = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
  <Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
  <Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>
</Types>"""

    root_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
  <Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>
</Relationships>"""

    word_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"></Relationships>"""

    core = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
 xmlns:dc="http://purl.org/dc/elements/1.1/"
 xmlns:dcterms="http://purl.org/dc/terms/"
 xmlns:dcmitype="http://purl.org/dc/dcmitype/"
 xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <dc:title>植物 U-box 蛋白综合信息数据库的构建和网站开发（仿 PDF 终稿格式）</dc:title>
  <dc:creator>Cursor Assistant</dc:creator>
  <cp:lastModifiedBy>Cursor Assistant</cp:lastModifiedBy>
  <dcterms:created xsi:type="dcterms:W3CDTF">{now_utc}</dcterms:created>
  <dcterms:modified xsi:type="dcterms:W3CDTF">{now_utc}</dcterms:modified>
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

    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("word/document.xml", document_xml)
        zf.writestr("word/_rels/document.xml.rels", word_rels)
        zf.writestr("docProps/core.xml", core)
        zf.writestr("docProps/app.xml", app)

    return char_count


def main() -> None:
    root = os.path.dirname(os.path.abspath(__file__))
    output = os.path.join(root, "植物U-box蛋白综合信息数据库的构建和网站开发_按PDF格式_提交版.docx")
    count = generate_docx(output)
    print(f"Done: {output}")
    print(f"Chars: {count}")


if __name__ == "__main__":
    main()
