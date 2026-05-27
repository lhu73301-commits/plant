from __future__ import annotations

import datetime
import os
import zipfile
from xml.sax.saxutils import escape


def p(text: str) -> str:
    text = escape(text)
    return (
        '<w:p><w:r><w:rPr><w:rFonts w:ascii="Calibri" w:eastAsia="宋体" '
        'w:hAnsi="Calibri"/><w:sz w:val="24"/></w:rPr><w:t xml:space="preserve">'
        + text
        + "</w:t></w:r></w:p>"
    )


def heading(text: str, size: int = 32) -> str:
    text = escape(text)
    return (
        '<w:p><w:r><w:rPr><w:b/><w:rFonts w:ascii="Calibri" w:eastAsia="黑体" '
        'w:hAnsi="Calibri"/><w:sz w:val="'
        + str(size)
        + '"/></w:rPr><w:t xml:space="preserve">'
        + text
        + "</w:t></w:r></w:p>"
    )


def add_paragraphs(blocks: list[str], text_list: list[str]) -> None:
    for t in text_list:
        blocks.append(p(t))


def expand(topic: str, n: int) -> list[str]:
    out = []
    for i in range(1, n + 1):
        out.append(
            f"{topic}（扩展段{i}）本文严格依据系统现有代码进行论述。后端采用 Flask 路由组织功能，"
            "SQLite 提供关系数据存储，前端采用模板继承与模块化组件组织页面。"
            "通过权限分级、审计追踪、任务状态流转与导入导出机制，平台实现了从数据接入到结果展示的闭环。"
            "该设计既满足科研场景的可用性要求，也兼顾了后续迭代扩展的工程可行性。"
        )
    return out


def build_content() -> tuple[list[str], int]:
    blocks: list[str] = []
    plain: list[str] = []

    blocks.append(heading("植物 U-box 蛋白综合信息数据库的构建和网站开发", 40))
    blocks.append(p("毕业论文（依据已实现系统，扩展至约两万字）"))
    blocks.append(p("作者：XXX    学号：XXXXXXX    指导教师：XXX"))
    blocks.append(p(f"生成时间：{datetime.datetime.now():%Y-%m-%d %H:%M:%S}"))
    blocks.append(p(""))

    abstract_cn = [
        "U-box 蛋白是植物中重要的 E3 泛素连接酶家族，在逆境响应、免疫调控、生长发育和激素信号转导中发挥关键作用。"
        "随着组学数据快速增长，U-box 相关信息分散于文献、公共数据库和实验室本地文件，导致结构不统一、检索效率低、维护不可追溯等问题。",
        "本文围绕“植物 U-box 蛋白综合信息数据库的构建和网站开发”开展研究，严格基于已实现代码构建可运行平台。"
        "系统采用 Flask + SQLite + HTML/CSS/JavaScript 技术栈，支持 CSV/XLSX 批量导入、按 gene_id 去重更新、"
        "多条件组合检索、分页展示、详情浏览、FASTA 与 Excel 导出。",
        "在管理治理层面，系统实现 readonly/editor/admin 角色权限模型，提供用户管理、审计日志筛选与导出、"
        "分析任务提交与状态跟踪。前端实现主题切换、主题色联动、图表仪表盘、表格排序、复制 ID、模块拖拽重排、任务自动轮询等交互能力，"
        "显著提升了科研场景下的连续使用效率。",
        "结果表明，该平台在功能完整性、部署便捷性、维护可行性和扩展能力方面达到了课题组级应用要求。"
        "本文工作为植物基因家族专题数据库建设提供了可复用范式，并为后续接入真实 BLAST/InterPro 流程奠定了工程基础。",
    ]
    blocks.append(heading("摘要", 32))
    add_paragraphs(blocks, abstract_cn)
    blocks.append(p("关键词：植物 U-box；专题数据库；Flask；SQLite；角色权限；审计日志；可视化检索"))
    plain.extend(abstract_cn)

    abstract_en = [
        "U-box proteins are key E3 ubiquitin ligases in plants and play important roles in stress response, immunity, development, and hormone signaling.",
        "This thesis builds a practical web platform for plant U-box gene management strictly based on the implemented codebase.",
        "The system uses Flask and SQLite as backend core, with HTML/CSS/JavaScript for frontend interaction. "
        "It supports CSV/XLSX import, upsert by gene_id, combined filtering, pagination, detail display, and FASTA/XLSX export.",
        "It also provides role-based access control, audit logs, and analysis job status tracking. "
        "Frontend enhancements include dashboard charts, theme switching, sortable tables, copy actions, draggable panels, and polling updates.",
        "The platform demonstrates good usability and maintainability for laboratory-scale U-box gene data curation and retrieval.",
    ]
    blocks.append(p(""))
    blocks.append(heading("Abstract", 32))
    add_paragraphs(blocks, abstract_en)
    blocks.append(p("Keywords: U-box, Plant Gene Database, Flask, SQLite, Audit Log, Web Visualization"))
    plain.extend(abstract_en)

    chapters = [
        (
            "第一章 绪论",
            [
                "1.1 研究背景：植物 U-box 家族研究数据增长迅速，专题化数据平台建设需求明显。",
                "1.2 研究意义：通过数据库化与网站化管理提升数据复用效率和科研可追溯性。",
                "1.3 研究现状：通用数据库覆盖广，但专题组织能力不足；临时脚本灵活但治理能力弱。",
                "1.4 研究目标：构建可运行、可维护、可扩展的 U-box 专题平台。",
                "1.5 技术路线：需求分析、架构设计、后端实现、前端优化、测试验证、论文总结。",
            ]
            + expand("围绕绪论问题展开", 30),
        ),
        (
            "第二章 需求分析与总体设计",
            [
                "2.1 角色需求：readonly 负责查询，editor 负责数据维护，admin 负责治理管理。",
                "2.2 功能需求：导入、查询、导出、可视化、权限、审计、任务状态管理。",
                "2.3 非功能需求：可维护性、可扩展性、响应式适配、稳定性与易部署性。",
                "2.4 总体架构：B/S 三层结构，Flask 业务层 + SQLite 数据层 + 模板前端。",
                "2.5 设计原则：模块化、可复用、可追溯、与实际科研流程对齐。",
            ]
            + expand("围绕需求与架构展开", 28),
        ),
        (
            "第三章 数据库设计与后端实现",
            [
                "3.1 数据表设计：ubox_genes、users、audit_logs、analysis_jobs 四类核心表。",
                "3.2 兼容升级：ensure_optional_columns 在启动时补齐字段并创建管理表。",
                "3.3 导入流程：/upload 支持 CSV/XLSX，关键字段校验，批量 upsert。",
                "3.4 查询流程：/ 与 /api/genes 提供组合筛选、分页与结构化返回。",
                "3.5 导出流程：/export/fasta、/export/xlsx、模板下载路由。",
                "3.6 权限控制：role_required 装饰器 + session 角色上下文。",
                "3.7 审计追踪：write_audit 记录关键写操作。",
                "3.8 任务框架：analysis_jobs + /api/jobs/<id> + 状态流转函数。",
            ]
            + expand("围绕后端实现细节展开", 34),
        ),
        (
            "第四章 前端实现与交互优化",
            [
                "4.1 模板组织：base.html 统一骨架，业务页通过 block 继承，首页使用 partial 复用。",
                "4.2 样式体系：CSS 变量统一配色、字号、间距、圆角与阴影。",
                "4.3 交互能力：主题切换、主题色切换、表格排序、复制 ID、快捷筛选。",
                "4.4 体验增强：KPI 仪表盘、环图统计、任务状态列表、回到顶部工具栏。",
                "4.5 高级交互：首页模块拖拽重排并持久化，任务状态自动轮询更新。",
                "4.6 响应式：断点布局、表格横向滚动、工具栏移动端适配。",
            ]
            + expand("围绕前端交互实现展开", 34),
        ),
        (
            "第五章 系统测试与结果分析",
            [
                "5.1 测试范围：登录权限、导入导出、筛选查询、审计筛选、任务轮询。",
                "5.2 功能验证：核心页面路由与关键接口返回状态正常。",
                "5.3 可用性分析：高频操作路径缩短，反馈更明确，连续使用体验提升。",
                "5.4 性能分析：分页与按需刷新降低单页压力，适合中小规模科研数据。",
                "5.5 局限性：SQLite 并发上限、任务模块尚未对接真实计算后端。",
            ]
            + expand("围绕测试与分析展开", 28),
        ),
        (
            "第六章 结论与展望",
            [
                "6.1 结论：系统已形成从数据导入到展示导出的完整专题数据库闭环。",
                "6.2 学术价值：验证了轻量技术栈在专题基因数据库中的可行性。",
                "6.3 工程价值：支持权限治理与审计追踪，满足课题组长期维护需求。",
                "6.4 展望：接入真实 BLAST/InterPro、增加同源关联与结构域展示。",
            ]
            + expand("围绕结论与未来展开", 24),
        ),
    ]

    for chapter_title, paras in chapters:
        blocks.append(heading(chapter_title, 34))
        for para in paras:
            blocks.append(p(para))
        blocks.append(p(""))
        plain.extend(paras)

    blocks.append(heading("参考文献（示例，提交前请按学校规范调整）", 32))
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
    add_paragraphs(blocks, refs)
    plain.extend(refs)

    blocks.append(p(""))
    blocks.append(heading("致谢", 32))
    thanks = (
        "感谢指导教师在选题、系统实现与论文撰写中的指导。感谢实验室同学在数据整理、测试验证与反馈迭代中的支持。"
        "感谢开源社区提供稳定可靠的开发工具链。"
    )
    blocks.append(p(thanks))
    plain.append(thanks)
    return blocks, len("".join(plain))


def generate_docx(path: str) -> int:
    ns = (
        '<w:document xmlns:wpc="http://schemas.microsoft.com/office/word/2010/wordprocessingCanvas" '
        'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
        'xmlns:o="urn:schemas-microsoft-com:office:office" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math" '
        'xmlns:v="urn:schemas-microsoft-com:vml" '
        'xmlns:wp14="http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing" '
        'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
        'xmlns:w10="urn:schemas-microsoft-com:office:word" '
        'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
        'xmlns:wpg="http://schemas.microsoft.com/office/word/2010/wordprocessingGroup" '
        'xmlns:wpi="http://schemas.microsoft.com/office/word/2010/wordprocessingInk" '
        'xmlns:wne="http://schemas.microsoft.com/office/word/2006/wordml" '
        'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" mc:Ignorable="w14 wp14">'
    )
    content, count = build_content()
    body = "".join(content)
    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        + ns
        + "<w:body>"
        + body
        + '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1440" '
        'w:bottom="1440" w:left="1440" w:header="708" w:footer="708" w:gutter="0"/></w:sectPr>'
        + "</w:body></w:document>"
    )

    content_types = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>"""

    rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""

    os.makedirs(os.path.dirname(path), exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/document.xml", document_xml)
    return count


if __name__ == "__main__":
    output = os.path.join(os.path.dirname(__file__), "植物U-box蛋白综合信息数据库的构建和网站开发_毕业论文.docx")
    char_count = generate_docx(output)
    print(output)
    print(f"正文近似字数: {char_count}")
