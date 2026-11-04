---
name: orcanote-markdown
description: Create and edit Orca Note Flavored Markdown with callouts, highlights, Excalidraw based whiteboard, mermaid, math, tables and Orca Note-specific syntax, and check how imported Markdown is turned into blocks (heading nesting, list placement, horizontal rules, Chinese-punctuation pitfalls). Use when inserting markdown into Orca Note, writing an article or note for an Orca repository, or when the user mentions callouts, highlights, Excalidraw, whiteboard, mermaid or Orca Note notes.
---

# Orca Note Flavored Markdown Skill

This skill enables skills-compatible agents to create and edit valid Orca Note Flavored Markdown, including all Orca Note-specific syntax extensions.

## Overview

Orca Note uses a combination of Markdown flavors:
- [CommonMark](https://commonmark.org/)
- [GitHub Flavored Markdown](https://github.github.com/gfm/)
- [LaTeX](https://www.latex-project.org/) for math
- Orca Note-specific extensions (auto headings, highlights, callouts, etc.)

## Basic Formatting

### Paragraphs and Line Breaks

```markdown
This is a paragraph.

This is another paragraph (blank line between creates separate paragraphs).
```

One paragraph = **one line**. A blank line starts a new block.

A soft break (two consecutive lines without a blank line) is merged into a **single** block, with
the two lines joined by a space. That no longer splits one paragraph into two blocks, but for CJK
text it inserts a space in the middle of the sentence — so still write one paragraph per line.
(Verified by reading the created block back; the earlier "two lines become two blocks" behaviour is
gone.)

### Headings

```markdown
# Heading 1
## Heading 2
### Heading 3
#### Heading 4
```

Maximum heading level is 4 (`####`).

### Text Formatting

| Style | Syntax | Example | Output |
|-------|--------|---------|--------|
| Bold | `**text**` or `__text__` | `**Bold**` | **Bold** |
| Italic | `*text*` or `_text_` | `*Italic*` | *Italic* |
| Bold + Italic | `***text***` | `***Both***` | ***Both*** |
| Strikethrough | `~~text~~` | `~~Striked~~` | ~~Striked~~ |
| Highlight | `==text==` | `==Highlighted==` | ==Highlighted== |
| Inline code | `` `code` `` | `` `code` `` | `code` |

### Escaping Formatting

Use backslash to escape special characters:
```markdown
\*This won't be italic\*
\#This won't be a heading
1\. This won't be a list item
```

Common characters to escape: `\*`, `\_`, `\#`, `` \` ``, `\|`, `\~`

## Link to Blocks

```markdown
[[BlockID]]
[[Block Alias]]
```

Block ID is a number.

## Markdown-Style Links

```markdown
[Display Text](https://example.com)
[Link used outside of Orca Note](orca-note://[repo]/block?blockId=[blockId])
```

Note: Spaces must be URL-encoded as `%20` in Markdown links.

## Images, Videos & Audios

```markdown
![video](https://example.com/video)
![audio](https://example.com/audio)
![Image alt text](https://example.com/image.png)
```

## Video/Audio Timestamps

```markdown
{01:59:59}
{59:59}
```

## Callouts

### Basic Callout

```markdown
> [!note]
> This is a notice callout.
```

### Nested Callouts

```markdown
> [!info]
> Outer callout
> > [!note]
> > Inner callout
```

### Supported Callout Types

| Type | Description |
|------|-------------|
| `info` | Blue, info icon |
| `warning` | Orange, warning icon |
| `error` | Red, exclamation icon |
| `tip` | Green, bulb icon |
| `important` | Purple, exclamation icon |
| `note` | Grey, note icon |

## Lists

### Unordered Lists

```markdown
- Item 1
- Item 2
  - Nested item
  - Another nested
- Item 3
```

### Ordered Lists

```markdown
1. First item
2. Second item
   1. Nested numbered
   2. Another nested
3. Third item
```

### Task Lists

```markdown
- [ ] Incomplete task
- [x] Completed task
- [ ] Task with sub-tasks
  - [ ] Subtask 1
  - [x] Subtask 2
```

## Quotes

```markdown
> This is a blockquote.
> It can span multiple lines.
>
> And include multiple paragraphs.
>
> > Nested quotes work too.
```

## Code

### Inline Code

```markdown
Use `backticks` for inline code.
Use double backticks for ``code with a ` backtick inside``.
```

### Code Blocks

````markdown
```
Plain code block
```

```javascript
// Syntax highlighted code block
function hello() {
  console.log("Hello, world!");
}
```

```python
# Python example
def greet(name):
    print(f"Hello, {name}!")
```
````

## Tables

```markdown
| Header 1 | Header 2 | Header 3 |
|----------|----------|----------|
| Cell 1   | Cell 2   | Cell 3   |
| Cell 4   | Cell 5   | Cell 6   |
```

## Math (LaTeX)

### Inline Math

```markdown
This is inline math: $e^{i\pi} + 1 = 0$
```

### Block Math

```markdown
$$
\begin{vmatrix}
a & b \\
c & d
\end{vmatrix} = ad - bc
$$
```

### Common Math Syntax

```markdown
$x^2$              Superscript
$x_i$              Subscript
$\frac{a}{b}$      Fraction
$\sqrt{x}$         Square root
$\sum_{i=1}^{n}$   Summation
$\int_a^b$         Integral
$\alpha, \beta$    Greek letters
```

## Diagrams (Mermaid)

````markdown
```mermaid
graph TD
    A[Start] --> B{Decision}
    B -->|Yes| C[Do this]
    B -->|No| D[Do that]
    C --> E[End]
    D --> E
```
````

## Whiteboard (Excalidraw)

````markdown
```whiteboard
{
  "elements": [...],
  "files": {}
}
```
````

## Horizontal Rules

```markdown
---
***
___
- - -
* * *
```

`---` on its own line becomes a real `hr` block — **as long as it is
surrounded by blank lines** (verified by reading the created block back).

⚠️ If `---` sits directly under a text line (no blank line between), CommonMark reads it as a
setext heading underline and turns the **previous line into an `h2`** instead of creating a
rule (verified: the preceding text block came back as `heading level 2` with the following
content as its children).

## How Orca Note parses imported Markdown

Do this read-back whenever the layout matters: the block tree is what the user sees.

### Headings swallow what follows

A heading block owns every following block until the next heading of the same or higher level.
So `#` → `##` → `###` automatically produces the article tree you want — no manual indenting, and
no way to "end" a section without starting a new heading.

### Where a list may be placed

- Right after a **heading** → the list items are siblings of each other, children of the heading. ✅
- Right after a **paragraph / quote / callout** → the items can be attached as children of that
  block instead of becoming siblings. That is a wrong-looking indent in the final page; either put
  the list under a heading, or fix it afterwards with `move_blocks`.

### Quotes and callouts

Both `> text` and `> [!tip]` become a block of type `quote2`; a callout additionally carries
`_repr.qtype` (`tip`, `note`, `warning`, …). Content that follows the quote normally stays a
sibling.

### Chinese punctuation breaks `**bold**`

Phenomenon: the closing `**` stays visible in the text, e.g.

```markdown
爱因斯坦说：**质量和能量是同一件事。**就像两本账。
```

comes back with literal `**…**` inside the paragraph text.

Why: a `**` can only close emphasis when it is *right-flanking*. When the character before it is
punctuation (a full-width `。`, `，`, `、` …) the run still closes — but only if the character
**after** it is whitespace, punctuation or the end of the line. In Chinese there is usually no
space after punctuation, so `**…。**就像…` never closes.

How to spot it: look at the character **after** the closing `**`. Letter / CJK character → it will
not close. Whitespace, punctuation, end of line → fine.

How to fix it without touching the wording — move the punctuation outside the emphasis:

```markdown
爱因斯坦说：**质量和能量是同一件事**。就像两本账。
```

A quick automated check after inserting a long text: read the blocks back and search the text for
leftover `**`, `==`, `` ` `` — a hit means the marker did not parse.

### Size limits

Headings stop at `####`; there is no `#####` / `######`.

## Complete Example

````markdown
# Project Alpha

## Overview

This project aims to improve workflow using modern techniques.

> [!important]
> The first milestone is due on ==January 30th==.

## Tasks

- [x] Initial planning
- [x] Resource allocation
- [ ] Development phase
  - [ ] Backend implementation
  - [ ] Frontend design
- [ ] Testing
- [ ] Deployment

## Technical Notes

The main algorithm uses the formula $O(n \log n)$ for sorting.

```python
def process_data(items):
    return sorted(items, key=lambda x: x.priority)
```

## Architecture

```mermaid
graph LR
    A[Input] --> B[Process]
    B --> C[Output]
    B --> D[Cache]
```
````
