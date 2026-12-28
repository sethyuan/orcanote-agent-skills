/**
 * extract_in_page.js — 在已渲染的网页里提取正文结构，输出 article JSON。
 *
 * 自包含、纯 DOM、不依赖任何浏览器自动化框架：把它当作一段表达式在页面里求值即可。
 *
 * 用法（任选一种）：
 *   - 浏览器自动化工具的 page.evaluate 里传入本文件内容（字符串）求值；
 *   - 或者先 `globalThis.__CLIP_SELECTOR__ = "<主内容 CSS 选择器>"`（可选，手动指定正文容器）。
 *
 * 返回：
 *   { url, title, site, description, image, content: [ ...blocks ] }
 *   image = 网页自带的封面候选（og:image / twitter:image，绝对 URL），没有就是空串
 * block 类型：heading(level,text) / paragraph(text) / list(ordered,items) /
 *            quote(text) / code(text) / image(src,alt) / video(src) /
 *            table(rows) / hr
 */
(() => {
  const userSelector = globalThis.__CLIP_SELECTOR__ || null;

  const NOISE_TAGS = new Set([
    "SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "SVG", "CANVAS", "FORM", "BUTTON",
    "INPUT", "SELECT", "TEXTAREA", "NAV", "ASIDE", "FOOTER", "HEADER", "DIALOG",
    "METER", "PROGRESS", "LINK", "META",
  ]);
  // class / id 里出现这些词的块一般是页面噪音（评论、分享、相关推荐、广告、订阅等）
  const NOISE_RE = /(^|[-_\s])(comment|comments|share|social|related|recommend|advert|advertisement|ads?|subscribe|newsletter|breadcrumb|toolbar|sidebar|popup|cookie|banner|login|signup|qrcode|pagination|pager|footer|header|nav|menu)([-_\s]|$)/i;

  const abs = (u) => {
    try { return new URL(u, location.href).href; } catch (e) { return u; }
  };
  const clean = (s) =>
    (s || "")
      .replace(/\u00a0/g, " ")
      .replace(/[ \t]+/g, " ")
      .replace(/ ?\n ?/g, "\n")
      .replace(/\n{3,}/g, "\n\n")
      .trim();

  const meta = (sel) => {
    const el = document.querySelector(sel);
    return el ? (el.getAttribute("content") || "").trim() : "";
  };

  // ---------- title ----------
  let title = "";
  for (const h1 of document.querySelectorAll("h1")) {
    const t = clean(h1.innerText || h1.textContent);
    if (t.length > 1) { title = t; break; }
  }
  if (!title) title = clean(meta('meta[property="og:title"]') || document.title);
  const siteName = clean(meta('meta[property="og:site_name"]'));
  if (siteName && title.endsWith(" - " + siteName)) title = title.slice(0, -(siteName.length + 3)).trim();
  if (!title) title = clean(document.title).replace(/\s+[-–|]\s+[^-–|]+$/, "").trim();
  const description = clean(meta('meta[name="description"]') || meta('meta[property="og:description"]'));
  const ogImageRaw = meta('meta[property="og:image"]') || meta('meta[name="twitter:image"]') || meta('meta[property="og:image:url"]');
  const ogImage = ogImageRaw ? abs(ogImageRaw) : "";

  // ---------- container ----------
  const blockScore = (el) => {
    let t = 0;
    for (const p of el.querySelectorAll("p,h1,h2,h3,h4,h5,h6,li,blockquote,pre")) {
      t += (p.innerText || "").length;
    }
    return t;
  };
  const descend = (el) => {
    // 往「唯一/主要子容器」里下沉，避免选中包着侧栏的大 wrapper
    let cur = el;
    for (let i = 0; i < 20; i++) {
      const curScore = blockScore(cur);
      if (curScore <= 0) break;
      let best = null, bestScore = 0;
      for (const ch of cur.children) {
        const s = blockScore(ch);
        if (s > bestScore) { bestScore = s; best = ch; }
      }
      if (!best || bestScore < curScore * 0.9) break;
      cur = best;
    }
    return cur;
  };
  const pickContainer = () => {
    if (userSelector) {
      const el = document.querySelector(userSelector);
      if (el) return el;
    }
    const primary = [...document.querySelectorAll("article, main, [role=main]")];
    if (primary.length) {
      const best = primary.map((el) => [blockScore(el), el]).sort((a, b) => b[0] - a[0])[0];
      if (best[0] > 150) return descend(best[1]);
    }
    let best = document.body, bestScore = 0;
    for (const el of document.querySelectorAll("div, section, td, body")) {
      const s = blockScore(el);
      if (s > bestScore) { bestScore = s; best = el; }
    }
    return descend(best);
  };
  const root = pickContainer();

  // ---------- walk ----------
  const blocks = [];
  const consumed = new WeakSet();

  const isHidden = (el) => {
    if (!(el instanceof HTMLElement)) return false;
    if (el.hidden || el.getAttribute("aria-hidden") === "true") return true;
    const st = getComputedStyle(el);
    return st.display === "none" || st.visibility === "hidden";
  };
  const isNoise = (el) => {
    if (NOISE_TAGS.has(el.tagName)) return true;
    if (isHidden(el)) return true;
    const sig = (el.getAttribute("class") || "") + " " + (el.id || "");
    if (sig.trim() && NOISE_RE.test(sig)) return true;
    return false;
  };
  const BLOCK_TAGS = new Set([
    "P", "DIV", "SECTION", "ARTICLE", "MAIN", "UL", "OL", "LI", "H1", "H2", "H3", "H4",
    "H5", "H6", "BLOCKQUOTE", "PRE", "FIGURE", "TABLE", "HR", "IMG", "IFRAME", "VIDEO",
  ]);
  const hasBlockChild = (el) => {
    for (const ch of el.children) {
      if (BLOCK_TAGS.has(ch.tagName)) return true;
    }
    return false;
  };

  const imgSrc = (img) => {
    const s =
      img.currentSrc ||
      img.getAttribute("src") ||
      img.getAttribute("data-src") ||
      img.getAttribute("data-original") ||
      img.getAttribute("data-lazy-src") ||
      "";
    return s && s.startsWith("data:image/gif") ? "" : s; // 懒加载占位 gif 丢弃
  };
  const addImage = (img, altHint) => {
    if (consumed.has(img)) return;
    consumed.add(img);
    const src = imgSrc(img);
    if (!src) return;
    const w = img.naturalWidth || parseInt(img.getAttribute("width") || "0", 10) || 0;
    const h = img.naturalHeight || parseInt(img.getAttribute("height") || "0", 10) || 0;
    if ((w && w < 80) || (h && h < 80)) return; // 图标/头像/像素点
    blocks.push({
      type: "image",
      src: abs(src),
      alt: clean(img.getAttribute("alt") || altHint || ""),
      width: w || undefined,
      height: h || undefined,
    });
  };
  const addVideo = (el) => {
    let src = "";
    if (el.tagName === "IFRAME") {
      src = el.getAttribute("src") || el.getAttribute("data-src") || "";
    } else {
      src = el.currentSrc || el.getAttribute("src") || "";
      if (!src) {
        const so = el.querySelector("source");
        if (so) src = so.getAttribute("src") || "";
      }
      if (!src) {
        for (const so of el.querySelectorAll("source")) {
          const s = so.getAttribute("src");
          if (s) { src = s; break; }
        }
      }
    }
    if (!src) return;
    blocks.push({ type: "video", src: abs(src) });
  };

  const walk = (el) => {
    if (el.nodeType === Node.TEXT_NODE) return;
    if (el.nodeType !== Node.ELEMENT_NODE) return;
    if (isNoise(el)) return;

    const tag = el.tagName;

    if (tag === "IMG") { addImage(el, ""); return; }
    if (tag === "IFRAME" || tag === "VIDEO") { addVideo(el); return; }
    if (tag === "HR") { blocks.push({ type: "hr" }); return; }

    if (/^H[1-6]$/.test(tag)) {
      const text = clean(el.innerText || el.textContent);
      if (text && !(tag === "H1" && text === title)) {
        blocks.push({ type: "heading", level: Math.min(4, parseInt(tag[1], 10)), text });
      }
      for (const img of el.querySelectorAll("img")) addImage(img, "");
      return;
    }

    if (tag === "PRE") {
      const code = el.innerText || el.textContent || "";
      if (clean(code)) blocks.push({ type: "code", text: code.replace(/\s+$/, "") });
      return;
    }

    if (tag === "BLOCKQUOTE") {
      const text = clean(el.innerText || el.textContent);
      for (const img of el.querySelectorAll("img")) addImage(img, "");
      if (text) blocks.push({ type: "quote", text });
      return;
    }

    if (tag === "FIGURE") {
      const cap = clean(el.querySelector("figcaption")?.innerText || "");
      const imgs = [...el.querySelectorAll("img")];
      if (imgs.length) {
        for (const img of imgs) addImage(img, cap);
      } else {
        const t = clean(el.innerText || "");
        if (t) blocks.push({ type: "paragraph", text: t });
      }
      return;
    }

    if (tag === "UL" || tag === "OL") {
      const items = [];
      for (const li of el.children) {
        if (li.tagName !== "LI") continue;
        const t = clean(li.innerText || "");
        if (t) items.push(t);
      }
      if (items.length) blocks.push({ type: "list", ordered: tag === "OL", items });
      for (const img of el.querySelectorAll("img")) addImage(img, "");
      return;
    }

    if (tag === "TABLE") {
      const rows = [];
      for (const tr of el.querySelectorAll("tr")) {
        const cells = [...tr.children].map((c) => clean(c.innerText || "")).filter(Boolean);
        if (cells.length) rows.push(cells.join(" | "));
      }
      if (rows.length) blocks.push({ type: "table", rows });
      return;
    }

    if (tag === "P" || tag === "LI") {
      const text = clean(el.innerText || el.textContent);
      const imgs = [...el.querySelectorAll("img")];
      if (text) blocks.push({ type: "paragraph", text });
      for (const img of imgs) addImage(img, "");
      return;
    }

    if (!hasBlockChild(el)) {
      // 纯内联内容的容器：整块当段落，里面的图片另外收
      const text = clean(el.innerText || el.textContent);
      const imgs = [...el.querySelectorAll("img")];
      if (text) blocks.push({ type: "paragraph", text });
      for (const img of imgs) addImage(img, "");
      return;
    }

    for (const ch of el.children) walk(ch);
  };

  if (root.tagName === "IMG") addImage(root, "");
  else walk(root);

  return {
    url: location.href,
    title,
    site: location.hostname,
    description,
    image: ogImage,
    content: blocks,
  };
})()
