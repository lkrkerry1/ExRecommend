# ExRecommend

基于 ExHentai Favorites 收藏内容的标签推荐系统。

从你的 ExHentai 收藏中抓取所有 Gallery 的标签信息，通过 TF-IDF 余弦相似度（支持全局 IDF）和 Jaccard 标签共现两种算法推荐相似 Gallery。
还支持基于**全站标签别名关系**的 Tag 语义发现，帮你找到值得探索的新标签。

## 技术栈

| 组件   | 技术                                      |
| ------ | ----------------------------------------- |
| 包管理 | uv + pyproject.toml                       |
| WebUI  | Streamlit                                 |
| HTTP   | httpx (Cookie 认证)                       |
| 解析   | BeautifulSoup4 + lxml                     |
| 存储   | SQLite + SQLAlchemy                       |
| 推荐   | NumPy + scikit-learn (TF-IDF + Cosine Similarity) |
| 测试   | pytest                                     |
| 日志   | loguru                                    |

## 快速开始

### 1. 安装依赖

```bash
uv sync

# 代码检查
uv run ruff check src/

# 单元测试
uv run pytest tests/ -v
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

### 4. （可选）抓取全站标签目录

标签目录用于全局 IDF 加权和别名语义匹配，提升推荐质量：

```bash
# 阶段 1：抓取标签元数据（~12 次请求，约 30s）
uv run python -m src.crawler.taggroup_scraper

# 阶段 2：抓取每个标签的全站搜索结果数（按需，约 18min）
uv run python -m src.crawler.taggroup_scraper --counts
```

输出文件：`data/tag_catalog.json`（约 5000+ 标签及别名）

### 5. 启动

```bash
uv run streamlit run src/main.py
```

浏览器访问 `http://localhost:8501`

### 6. 使用

1. **Config 页** → 填入 Cookie，点击 Save
2. **Crawl 页** → 点击 Start Crawl，等待收藏抓取完成
3. **Trending 页** → 抓取 Popular / Toplist 热门画廊，自动与你收藏的相似度评分
4. **Recommend 页** →
   - **Gallery Recommendations** Tab：选择 1-3 个种子 Gallery，选算法，查看相似推荐
   - **Tag Discovery** Tab：点击 Discover Tags，发现值得探索的标签

## 项目结构

```
ExRecommend/
├── pyproject.toml              # 依赖与项目配置
├── config.yaml                 # Cookie + 爬取参数
├── README.md
├── src/
│   ├── main.py                 # Streamlit 入口
│   ├── crawler/
│   │   ├── api.py              # ExApi: api.php 批量查询接口
│   │   ├── client.py           # HTTP 客户端 (httpx + Cookie)
│   │   ├── parser.py           # HTML 解析器 (收藏/详情/排行榜)
│   │   ├── pipeline.py         # 收藏爬取流程编排
│   │   ├── search.py           # 搜索 + 持久化存储
│   │   ├── trending.py         # 热门/排行榜爬取 (Popular + Toplist)
│   │   └── taggroup_scraper.py # 全站标签目录爬虫 (taggroup + 搜索频次)
│   ├── storage/
│   │   ├── models.py           # ORM 数据模型 (GalleryItem, Tag)
│   │   └── database.py         # 数据库 CRUD 操作
│   ├── recommender/
│   │   ├── tag_catalog.py      # TagIndex: 别名索引 + 全局 IDF + 语义匹配
│   │   ├── tag_discovery.py    # Tag 共现探索 + 别名发现
│   │   ├── tag_stats.py        # Jaccard 标签共现推荐
│   │   └── tfidf.py            # TF-IDF 余弦相似度 + Hybrid IDF
│   └── ui/
│       ├── components.py       # 通用 UI 组件
│       └── pages/
│           ├── config.py       # Cookie 配置页
│           ├── crawl.py        # 爬取控制页
│           ├── recommend.py    # 推荐浏览页 (Gallery + Tag Discovery)
│           └── trending.py     # 热门/排行榜浏览页
└── tests/
    ├── conftest.py             # 测试夹具 (内存 SQLite)
    ├── test_database.py        # 数据库 CRUD 测试
    ├── test_tag_discovery.py   # 标签发现测试
    ├── test_tag_stats.py       # Jaccard 推荐测试
    └── test_tfidf.py           # TF-IDF 推荐测试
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
│ seed_url    │  │ tag_id    │
│ rating      │  │ vote      │
│ favcount    │  └───────────┘
│ filecount   │
│ filesize    │
│ uploader    │
│ language    │
│ posted_date │
│ favorited_at│
│ crawled_at  │
└─────────────┘

Tag Catalog (JSON)
┌──────────────────────┐
│ tags: [              │
│   {                  │
│     name,            │
│     namespace,       │
│     aliases: [...],  │
│     global_count     │
│   }                  │
│ ]                    │
│ groups: [{…}]        │
└──────────────────────┘
```

## 推荐算法

### Gallery 推荐

| 算法 | 描述 |
|------|------|
| **TF-IDF Cosine Similarity** | 将所有 Gallery 的标签作为文档，计算 TF-IDF 向量间余弦相似度。支持混合全局 IDF（α 可调） |
| **Jaccard Tag Overlap** | 基于种子 Gallery 与候选 Gallery 的标签集合 Jaccard 系数，支持加权（基于投票值） |
| **Trending Score** | 热门/排行榜 Gallery 与你的收藏进行 TF-IDF 余弦相似度评分 |

### Tag 发现

| 方法 | 描述 |
|------|------|
| **共现评分** | Score = co_occurrence_breadth × log(1 + frequency)，评分每个标签的"枢纽价值" |
| **别名链路** | 基于 taggroup 别名数据，通过共享别名发现语义相关标签（同一 namespace 内） |

### 全局 IDF

当 `data/tag_catalog.json` 可用时，TF-IDF 自动使用 **Hybrid IDF**：

```
IDF_hybrid = α × IDF_local + (1 - α) × IDF_global
IDF_global(tag) = log(total / global_search_count(tag))
```

`global_search_count` 来自 `exhentai.org/?f_search=<TAG>` 的 `"Found N results."`。默认 α = 0.5。

## 配置项

| 参数                    | 默认值     | 说明                        |
| ----------------------- | ---------- | --------------------------- |
| `cookies.ipb_member_id` | —          | ExHentai 登录 token（必填） |
| `cookies.ipb_pass_hash` | —          | ExHentai 密码哈希（必填）   |
| `cookies.igneous`       | —          | 可选附加 cookie             |
| `rate_limit`            | 2.0        | 请求间隔（秒）              |
| `user_agent`            | Chrome 125 | 自定义 UA                   |