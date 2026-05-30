# ExRecommend

基于 ExHentai Favorites 收藏内容的标签推荐爬虫。

从你的 ExHentai 收藏中抓取所有 Gallery 的标签信息，通过 TF-IDF 余弦相似度和 Jaccard 标签共现两种算法，推荐与你喜好相似的 Gallery。

## 技术栈

| 组件   | 技术                                      |
| ------ | ----------------------------------------- |
| 包管理 | uv + pyproject.toml                       |
| WebUI  | Streamlit                                 |
| HTTP   | httpx (Cookie 认证)                       |
| 解析   | BeautifulSoup4 + lxml                     |
| 存储   | SQLite + SQLAlchemy                       |
| 推荐   | scikit-learn (TF-IDF + Cosine Similarity) |
| 日志   | loguru                                    |

## 快速开始

### 1. 安装依赖

```bash
uv sync
```

### 2. 获取 ExHentai Cookies

1. 在浏览器中登录 [exhentai.org](https://exhentai.org)
2. 打开 DevTools (F12) → Application → Cookies
3. 复制 `ipb_member_id` 和 `ipb_pass_hash` 的值
4. 可选：复制 `igneous` 的值

### 3. 配置

方式一：编辑 `config.yaml`

```yaml
cookies:
  ipb_member_id: "your_id"
  ipb_pass_hash: "your_hash"
rate_limit: 2.0
```

方式二：启动后在 WebUI 的 Config 页面填入。

### 4. 启动

```bash
uv run streamlit run src/main.py
```

浏览器访问 `http://localhost:8501`

### 5. 使用

1. **Config 页** → 填入 Cookie，点击 Save
2. **Crawl 页** → 点击 Start Crawl，等待抓取完成
3. **Recommend 页** → 选择 1-3 个种子 Gallery，选择推荐算法，查看结果

## 项目结构

```
ExRecommend/
├── pyproject.toml              # 依赖与项目配置
├── config.yaml                 # Cookie + 爬取参数
├── README.md
├── src/
│   ├── main.py                 # Streamlit 入口
│   ├── crawler/
│   │   ├── client.py           # HTTP 客户端 (httpx + Cookie)
│   │   ├── parser.py           # HTML 解析器 (BeautifulSoup)
│   │   └── pipeline.py         # 爬取流程编排
│   ├── storage/
│   │   ├── models.py           # ORM 数据模型
│   │   └── database.py         # 数据库 CRUD 操作
│   ├── recommender/
│   │   ├── tag_stats.py        # Jaccard 标签共现推荐
│   │   └── tfidf.py            # TF-IDF 余弦相似度推荐
│   └── ui/
│       ├── components.py       # 通用 UI 组件
│       └── pages/
│           ├── config.py       # Cookie 配置页
│           ├── crawl.py        # 爬取控制页
│           └── recommend.py    # 推荐浏览页
```

## 数据模型

```
GalleryItem              Tag
┌─────────────┐         ┌─────────────┐
│ id          │         │ id          │
│ gid         │◄────────│ name        │
│ token       │  M:N    │ namespace   │
│ title       │────────►└─────────────┘
│ category    │  GalleryTag
│ thumbnail   │  ┌───────────┐
│ url         │  │ gallery_id│
│ posted_date │  │ tag_id    │
│ favorited_at│  │ vote      │
│ crawled_at  │  └───────────┘
└─────────────┘
```

## 推荐算法

- **TF-IDF Cosine Similarity**：将所有 Gallery 的标签作为文档，使用 TF-IDF 向量化后计算余弦相似度
- **Jaccard Tag Overlap**：基于种子 Gallery 与候选 Gallery 的标签集合 Jaccard 系数，可加权

## 配置项

| 参数                    | 默认值     | 说明                        |
| ----------------------- | ---------- | --------------------------- |
| `cookies.ipb_member_id` | —          | ExHentai 登录 token（必填） |
| `cookies.ipb_pass_hash` | —          | ExHentai 密码哈希（必填）   |
| `cookies.igneous`       | —          | 可选附加 cookie             |
| `rate_limit`            | 2.0        | 请求间隔（秒）              |
| `user_agent`            | Chrome 125 | 自定义 UA                   |