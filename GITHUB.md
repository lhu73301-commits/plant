# 上传到 GitHub

仓库根目录应为**本文件夹**（`植物2`），不要上传上级 `d:\pl` 中的 `.venv`、`.idea` 等。

## 已配置 `.gitignore`

以下内容**不会**进入版本库：

- `.venv/`、`__pycache__/`
- `.env`（仅保留 `.env.example`）
- `ubox.db` 及本地 SQLite 日志
- `data/literature_rag/` 向量索引
- `.idea/`、`.vscode/`
- `*.docx`、`*.pptx`
- `reports/*.json`、黑盒 SVG 图表

## 首次推送

在 PowerShell 或 Git Bash 中（需已安装 [Git](https://git-scm.com/download/win)）：

```powershell
cd "你的路径\植物2"
git init
git add .
git status
git commit -m "Initial commit: plant U-box database web application"
git remote add origin https://github.com/<用户名>/<仓库名>.git
git branch -M main
git push -u origin main
```

推送前请确认 `git status` 中**没有** `ubox.db`、`.env`、`.venv`。

## 克隆后运行

```bash
pip install -r requirements.txt
# 可选：文献向量 RAG
# pip install -r requirements-rag.txt
cp .env.example .env
# 编辑 .env 设置 SECRET_KEY、ADMIN_PASSWORD
python init_db.py
python app.py
```

## 环境变量

复制 `.env.example` 为 `.env` 并修改，切勿将 `.env` 提交到 GitHub。
