# 植物 U-box 蛋白综合信息数据库的构建和网站开发

这是一个可直接运行的植物 U-box 蛋白综合信息数据库网站，包含：

- SQLite 数据库（`ubox.db`）
- 数据表结构（`schema.sql`）
- 示例数据导入脚本（`init_db.py`）
- Flask 网站与 API（`app.py`）
- CSV 在线上传入库（`/upload`）
- FASTA 导出（DNA/蛋白）
- 统计图页面（`/stats`）
- 管理员登录（上传权限控制）
- Excel（`.xlsx`）批量导入
- 高级筛选（序列存在性、蛋白长度范围）
- 可部署配置（Waitress + Docker）
- 用户管理（多账号）
- 删除记录与审计日志
- 首页分页与 Excel 导出
- BLAST/InterPro 预留入口（`/integrations`）
- 角色权限（readonly/editor/admin）
- 审计日志筛选与 CSV 导出
- BLAST/InterPro 任务队列（提交+状态）

## 上传到 GitHub

本目录已包含 `.gitignore` 与说明文件 `GITHUB.md`。在**本目录**执行 `git init` 后推送即可；不要包含 `ubox.db`、`.env`、`.venv`。

## 1. 安装依赖

```bash
pip install -r requirements.txt
```

## 2. 初始化数据库

```bash
python init_db.py
```

执行后会在当前目录生成 `ubox.db` 并导入 `seed_data.csv` 示例数据。

## 3. 启动网站

```bash
python app.py
```

默认访问地址：

- 网站首页: http://127.0.0.1:5000/
- 统计页面: http://127.0.0.1:5000/stats
- API 示例: http://127.0.0.1:5000/api/genes?q=PUB&species=Arabidopsis%20thaliana

## 4. 管理员登录与上传

- 登录地址：`http://127.0.0.1:5000/login`
- 默认账号：`admin / admin123`（生产环境务必修改）
- 仅管理员可上传数据（CSV 或 XLSX）

可通过环境变量修改管理员凭据：

```bash
set ADMIN_USERNAME=your_admin
set ADMIN_PASSWORD=your_password
set SECRET_KEY=your_secret
python app.py
```

## 5. 自定义你的真实数据

你可以把 `seed_data.csv` 替换为你自己的 U-box 数据，字段如下：

- `gene_id`（唯一）
- `gene_name`
- `species`
- `chromosome`
- `start_pos`
- `end_pos`
- `strand`
- `protein_length`
- `subcellular_location`
- `description`
- `pubmed_id`
- `dna_sequence`（可选）
- `protein_sequence`（可选）

然后重新运行：

```bash
python init_db.py
```

你也可以直接在首页上传 CSV 自动入库（gene_id 会自动去重更新）。

## 6. FASTA 导出

- 蛋白序列: `http://127.0.0.1:5000/export/fasta?type=protein`
- DNA 序列: `http://127.0.0.1:5000/export/fasta?type=dna`
- 指定物种示例:
  - `http://127.0.0.1:5000/export/fasta?type=protein&species=Arabidopsis%20thaliana`

## 7. 高级筛选

首页支持：

- 物种、染色体
- 蛋白长度最小值/最大值
- 是否存在蛋白序列
- 是否存在 DNA 序列

API 也支持同参数：

- `chromosome`
- `min_len`
- `max_len`
- `has_protein_seq=1`
- `has_dna_seq=1`

## 8. 一键部署（推荐）

### 方案A：Waitress（Windows 服务器）

```bash
pip install -r requirements.txt
python init_db.py
waitress-serve --host=0.0.0.0 --port=8000 wsgi:app
```

### 方案B：Docker（Linux/云主机）

```bash
docker build -t uboxdb .
docker run -d -p 8000:8000 --name uboxdb \
  -e SECRET_KEY=your_secret \
  -e ADMIN_USERNAME=your_admin \
  -e ADMIN_PASSWORD=your_password \
  uboxdb
```

## 9. 第三阶段新增功能

- 用户管理：`/admin/users`（管理员可创建用户和重置密码）
- 审计日志：`/admin/audit`（记录上传、删库、用户更新）
- 数据删除：基因详情页管理员可删除记录
- 首页分页：每页 20 条
- Excel 导出：`/export/xlsx?species=...`
- 集成预留：`/integrations`

## 10. 第四阶段新增功能

- 角色权限：
  - `readonly`：仅查看
  - `editor`：可上传/删除/提交分析任务
  - `admin`：全部权限（含用户管理、审计日志）
- 用户管理升级：可设置用户角色（`/admin/users`）
- 审计日志升级：
  - 支持按 `action`、`actor`、关键词筛选（`/admin/audit`）
  - 支持导出 CSV（`/admin/audit/export.csv`）
- BLAST/InterPro 任务队列：
  - 提交任务：`POST /integrations/submit`
  - 状态查询：`GET /api/jobs/<job_id>`
  - 任务页：`/integrations`
