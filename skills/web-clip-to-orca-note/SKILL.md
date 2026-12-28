---
name: web-clip-to-orca-note
description: 把一个网页按原文结构摘要后剪藏进 Orca Note（虎鲸笔记）：保留正文图片并转成 AVIF 存进目标库的 assets/<标题>_<年月日小时>/，在今日日记里插入带「剪藏」标签（分类/网址/剪藏时间/关键词/封面五个属性）的文章标题块并把摘要挂在下面。当用户说「剪藏这篇网页」「把这个链接收藏到虎鲸笔记/Orca Note」「clip this page to my notes」或要给日记做网页剪藏时使用。
---

# 网页剪藏 → Orca Note

把 `URL` 变成：目标库 `assets/<文章标题>_<年月日小时>/` 下的 AVIF 图片 + 当天日记末尾的一个 H2 标题块（挂 `剪藏` 标签和 5 个属性）+ 挂在标题块下的结构化摘要。

确定性动作都在 `scripts/clip.py`（提取/下载/转 AVIF/写库/读回自检），模型只负责两件事：**抓渲染后的页面**（用你手头的浏览器能力）和**写摘要**。

## 硬性规则（每次都要守）

1. **目标笔记库（repoId）必须由用户指定或确认**。用户没说就问，**绝不猜**，也不用默认值。还要知道这个库的**本地目录**（库数据库和 `assets/` 所在目录）——脚本不猜默认位置（不同平台、不同安装方式不一样），只认三种显式来源，按顺序：
   - `--repo-dir <目录>`；
   - 环境变量 `ORCA_REPO_DIR`（直接指向库目录）；
   - 环境变量 `ORCA_REPOS_DIR`（指向存放各库目录的父目录）配合 `--repo <repoId>`，拼出 `<ORCA_REPOS_DIR>/<repoId>`。

   文档里的例子不代表固定位置，实际以 Orca Note 的设置/数据目录为准：macOS/Linux 常见 `~/Documents/orca/repos/<repoId>`（即 `$HOME/...`），Windows 常见 `%USERPROFILE%\Documents\orca\repos\<repoId>`。
2. **「分类」属性的值优先引用目标库里已存在的标签块或页面块**（块引用）。先 `orcanote get_tags_and_pages --repo <repoId>`（或 `orcanote query_blocks`）看已有标签/页面，挑最贴切的；**找不到贴切的就停下来问用户**（不要自作主张新造标签，也不要拿站点名充数）。用户同意新建时，用 `orcanote create_tags --repo <repoId> --input '{"tags":[{"name":"<新标签名>"}]}' --json` 建好标签，再把新标签名传给 `--category`。用户认可时也可以直接传已有块 ID（纯数字）。
3. 图片一律转 **AVIF** 再入库；目标库里 `assets/` 下的引用路径写成 `./<文件夹>/<文件>.avif`（相对 assets 目录，**不要**带 `assets/` 前缀）。
4. 视频**不下载、不落地**，只插入**视频块**：用 Markdown `![video](URL)` 写法（在 Orca Note 里落成 `type: video` 的块，`_repr.src` 是那个 URL），**不要**用普通链接 `[文字](URL)`。
5. 摘要里的标题层级必须比文章标题块**更深**（标题块默认 H2，摘要小节用 H3、条目用 H4），否则会把日记结构打散。图片用上一步产出的本地路径、留在原文位置。
6. 写入后在**今日日记**（用户指定的日期则用 `--date`）里，别新建页面。
7. **「封面」属性（图片类型）**：优先取网页自带的封面 `og:image` / `twitter:image`；没有就用正文第一张已落盘的图（直接复用它的 AVIF，不重复存）；封面自己的图也要转 AVIF 存进该篇的 assets 目录（文件名 `00-<原名或hash>.avif`）；网页**完全没有图片资源时封面属性不设（留空），不报错**。值写成 `./<文件夹>/<文件>.avif`（和图片块、Orca 自己的图片属性编辑器一致）。

### 「剪藏」标签的属性（5 个）

| 属性 | 类别 | MCP `create_tags` 的 type | Orca 内部存储 |
|---|---|---|---|
| 分类 | 块引用 | `block-ref` | `PropType.BlockRefs(2)`，值 = `[块ID]` |
| 网址 | 链接 | `link` | `PropType.Text(1)` + `typeArgs.subType="link"` |
| 剪藏时间 | 日期时间 | `datetime` | `PropType.DateTime(5)` + `subType="datetime"`，Unix 秒 |
| 关键词 | 文本 | `text` | `PropType.Text(1)`，1~5 个逗号分隔 |
| 封面 | 图片 | `image` | `PropType.Text(1)` + `typeArgs.subType="image"`，值 = `./<文件夹>/<文件>.avif` |

## 前置条件

- `orcanote` CLI 在 PATH 上（或 `ORCANOTE_BIN` 指定可执行文件路径；Windows 上 `orcanote` 这个命令名由 PATH/PATHEXT 解析），且已 `orcanote config set-token <token>`；Orca Note 正在运行并打开目标库。
- Python 3.8+（macOS/Linux 上一般是 `python3`，Windows 上一般是 `python` 或 `py`）；静态提取需要 `lxml`（`pip install lxml`）。
- 至少一个 AVIF 编码器：`avifenc`（libavif）／`ffmpeg`（带 `libsvtav1` 或 `libaom-av1`）／`magick`（带 AVIF）；macOS 上系统自带的 `sips` 也会被识别，但**不是必需**（脚本在非 macOS 上不会调用它）。脚本按 `avifenc → ffmpeg → (macOS) sips → magick` 自动挑，`--encoder` 可指定。
- 浏览器（推荐）：任何能打开页面并执行 JS 的浏览器自动化能力均可（如 ego-browser、Playwright、CDP）；没有浏览器时网页必须是静态 HTML 才能走静态兜底。
- 跨平台：脚本内部统一用 `pathlib`/`os.path` 拼路径、`tempfile` 建临时目录、命令用 argv 列表运行，不依赖 shell、`~` 展开或分隔符假设。文档里的命令示例用 POSIX 风格（多行续行用 `\`），Windows 下按你的 shell（PowerShell/cmd）相应调整。

## 步骤

下面 `<skill>` = 本技能目录，`WORK` = 任意临时工作目录（用你平台的方式建，比如 `mktemp -d`、PowerShell 的 `New-Item -ItemType Directory`，或让 Python `tempfile.mkdtemp()` 给一个；下文用 `<WORK>` 占位，不限定平台路径）。

### 1. 取页面（优先浏览器渲染后提取）

用你的浏览器自动化打开 URL，等正文渲染出来，然后在页面里求值 `<skill>/scripts/extract_in_page.js`（自包含纯 DOM，不依赖特定框架），把返回值存成 JSON 文件：

```bash
# 以 ego-browser 为例（其它工具等价：page.evaluate(文件内容)）。
# 这是 POSIX shell 的 stdin 写法；其它平台/终端可把中间那段 JS 存成文件再 `ego-browser nodejs < script.js`，
# 或在任何支持 `page.evaluate(js字符串)` 的浏览器工具里直接求值 <skill>/scripts/extract_in_page.js 的内容。
ego-browser nodejs <<'EOF'
const task = await createTaskSpace("clip");
const page = task.page("p1");
await page.goto("URL");
const fs = await import("node:fs/promises");
const code = await fs.readFile("<skill>/scripts/extract_in_page.js", "utf8");
const data = await page.evaluate(code);
await fs.writeFile("<WORK>/page.json", JSON.stringify(data));
console.log(data.title, data.content.length);
EOF
```

自动选的正文容器不对时：先在页面执行 `globalThis.__CLIP_SELECTOR__ = "<主内容 CSS 选择器>"` 再求值提取脚本。

静态页面可直接 HTTP 存下 HTML 走静态提取：`clip.py extract --html <WORK>/page.html --url URL --out <WORK>/article.json`（脚本如果几乎提取不到正文会报错提示改走浏览器）。

### 2. 结构化：→ article.json

```bash
python <skill>/scripts/clip.py extract --json <WORK>/page.json --url URL --out <WORK>/article.json
```

### 3. 图片 → AVIF → 落进 assets，并产出可读草稿

```bash
python <skill>/scripts/clip.py assets --article <WORK>/article.json --repo-dir <目标库本地目录>
# 也可以用环境变量代替 --repo-dir：ORCA_REPO_DIR=<目标库本地目录>，或 ORCA_REPOS_DIR=<放各库目录的父目录> 加 --repo <repoId>
```

- 在 `<repo>/assets/<文章标题>_<YYYYMMDDHH>/` 建目录（已存在则复用，同名文件也复用）；**当前时间的小时可以 `--date YYYYMMDDHH` 固定**。
- 图片：非 AVIF 转 AVIF；文件名用 `<序号>-<原名或 hash>.avif`，路径安全（无空格、无非法字符）。
- 产出 `<WORK>/article.final.json`（含 `cover`：选好的封面相对路径 `./<文件夹>/<文件>.avif`，网页无图时为 `null`）和 `<WORK>/article.final.md`（给你读的完整正文，图片已写成 `![](./<文件夹>/<文件>.avif)`，视频已写成 `![video](URL)`）。
- 封面规则见规则 7：`og:image`/`twitter:image` 优先（与正文某图同 URL 时复用那张的 AVIF），否则正文第一张图；都没有则 `cover: null`。
- stdout 是 JSON 统计（每张图转换前后字节、encoder、是否失败）。有图片失败退出码 3（已经成功的仍保留）；把失败项如实告知用户。

### 4. 写摘要 → <WORK>/summary.md

读 `WORK/article.final.md` 自己写摘要，要求：

- 保持原文的小节结构（小节标题用 `###`，作品/条目标题用 `####`，最多 4 级）；在不丢信息量的前提下简明复述每节核心（每节 2~4 句要点）。
- 正文图片原位保留：直接沿用 `article.final.md` 里的 `![](./<文件夹>/<文件>.avif)`；视频直接用 `article.final.md` 里的 `![video](URL)`（会落成视频块，不要改成普通 `[文字](URL)` 链接）。
- 不要用 `**加粗**`（中文标点后紧跟 `**` 会解析不出来）；不要写 `#标题` 一级标题；`---` 避免出现。
- 正文里**不要出现裸的 `#词`**（如 `#本周看什么` 这种话题标签）：Orca 会把它解析成标签并自动新建一个别名块污染库。需要原文的 `#词` 时写成行内代码 `` `#词` `` 或全角 `＃`（实测 `\#` 转义会把 `#` 吃掉，不推荐）。`publish` 会就此给出 warning。
- 从文章内容提取 **1~5 个关键词**（逗号分隔），供下一步用。

### 5. 选「分类」并写入日记

```bash
orcanote get_tags_and_pages --repo <repoId> --json   # 看已有标签/页面，选分类
python <skill>/scripts/clip.py publish \
  --repo <repoId> --repo-dir <目标库本地目录> \
  --article <WORK>/article.final.json --summary <WORK>/summary.md \
  --category <已有标签名或页面名，或块ID> --keywords "关键词1,关键词2" \
  [--title-level 2] [--position lastChild] [--date YYYY-MM-DD] [--url URL]
```

`publish` 会用 `article.final.json` 里的 `cover` 写 `封面` 属性（没有就不写）；单独核对时可用 `verify --expect-cover './<文件夹>/<文件>.avif'`（或 `--expect-cover ''` 表示期望无封面）。

`publish` 做的事（都可重跑）：`create_tags` 确保 `剪藏` 标签存在且有 5 个属性（**分类=block-ref、网址=link（链接类型）、剪藏时间=datetime、关键词=text、封面=image（图片类型）**）→ 再用 `core.editor.setProperties` 把这 5 个属性定义规范化到期望类型（含补上旧库缺的 `封面`）（**兼容旧库**：`create_tags` 对已存在的属性只会跳过、不会改类型，旧库里 网址 若被建成了 Text 就靠这一步改成链接类型；链接类型在 Orca 内部是 `PropType.Text + typeArgs.subType="link"`，`create_tags` 里写 `"link"`）→ 解析分类为块 ID → `get_journal` 拿今日日记 → 若日记里已有同标题同级的「剪藏」标题块则跳过（`already_clipped: true`）→ 插入标题块 → 在标题块下插入摘要 → `insert_tags` 挂标签和属性 → 读回自检，输出 JSON 报告（`success` / `issues` / `warnings`）。退出码：0 成功；3 写库或自检失败；4 分类找不到；5 摘要格式不合规。

任何时候单独核对一个已剪藏的块：

```bash
python <skill>/scripts/clip.py verify --repo <repoId> --repo-dir <目标库本地目录> --block-id <id>
```

## 自检清单（publish 已自动做，人工也要看回报）

- `tags` 里有 `剪藏`；标题块文本 = 文章标题（不夹带 `#剪藏` 字面量）。
- `props` 里 4 个属性都在：`分类`（块ID）、`网址`、`剪藏时间`、`关键词`；`cover` 有封面的文章还要有 `封面`，值为 `./<文件夹>/<文件>.avif` 且文件存在（`verify` 会检查）；网页无图时 `封面` 留空。`tagDefinition` 里类型为 分类=BlockRefs、剪藏时间=DateTime、网址/关键词/封面=Text（链接/图片类型在该读接口下都只显示为 Text，见局限）。
- 标题块有子块（`childrenCount` > 0），图片块 `_repr.src` 全是 `./<文件夹>/<n>.avif` 且磁盘文件存在。
- 视频是**视频块**（`videos` 列表里每项 `_repr.type == "video"`、`src` 是 http(s) 链接），数量/地址与文章里的视频一致；不该出现普通链接块形式的视频。
- `issues` 为空；`warnings` 里的残留标记（`**`、`==`）要回改摘要再写。

## 局限与失败表现

- 正文容器靠启发式（`article/main/[role=main]` 优先，其次段落密度最大的容器，再向主容器下沉）；非常规版式可能抓进导航/评论或漏内容 → 用 `__CLIP_SELECTOR__`/`--selector` 指定容器重跑。
- 需要登录/验证码/强反爬的页面：浏览器方案用已登录的会话打开；静态请求会被拦（可能只拿到壳 HTML，extract 会报「几乎没提取到正文」）。
- 图片下载失败（防盗链、URL 过期）：该图记为 failed 并在报告里列出；`svg` 不做转换（保留原链接，报告里标 `skipped_svg`）。
- 没有可用 AVIF 编码器：assets 阶段报错退出（HTTP 下载部分可能已完成）；装好编码器后重跑即可（已落盘的会复用）。
- 找不到库的本地目录：直接用 `--repo-dir` / `ORCA_REPO_DIR` / `ORCA_REPOS_DIR`+`--repo` 传进去，脚本不会猜默认路径（Orca Note 的数据目录在各平台/安装方式下不同）。
- 属性类型：MCP 的 `get_tags_and_pages` 只能看到大类（Text/BlockRefs/DateTime…），**看不出 Text 的 subType**，所以链接类型（Text+subType `link`）和图片类型（Text+subType `image`）在那里都显示为 `Text`；要确认 subType 只能看实际存储（如只读拷贝库文件看 BlockProperty.type_args）或在 Orca 界面看。`create_tags` 不会改已存在属性的类型，publish 已用 `core.editor.setProperties` 做规范化，但它只改定义不改实例值。
- `orcanote` 写库需要 Orca Note 正在运行且打开了该库（`invoke_commands` 依赖窗口）；CLI 连接失败会报错退出。
- 封面只从 `og:image`/`twitter:image` 或正文第一张图里选：og:image 下载失败或为 svg 时封面会退回到正文第一张图（都没有就留空）；封面图不是独立节点而只是属性值，不会出现在正文块里。
- 摘要质量依赖模型；长文（如 100+ 块的周报）摘要后建议人工扫一遍。

## 可配置项（如你的库口径不同，改 `scripts/clip.py` 顶部常量）

`TAG_NAME`（默认 `剪藏`）、`TAG_PROPS`（默认 分类/网址/剪藏时间/关键词/封面）、`TAG_PROP_DEFS`（属性定义的 type/typeArgs/pos）、`DEFAULT_TITLE_LEVEL`（默认 2）。
