/**
 * Self-contained CommonMark + GFM Markdown renderer for Minimalist Agent UI.
 *
 * Supports:
 * - Headings (ATX #..###### and Setext === / ---)
 * - Fenced code blocks (``` and ~~~, 3+ chars, nested fences, language header, copy button)
 * - GFM tables (alignment, escaped pipes, pipes inside inline code, horizontal scroll wrapper)
 * - Nested unordered & ordered lists, multi-line/block list items, and GFM task lists
 * - Multi-line and nested blockquotes containing arbitrary block elements
 * - Horizontal rules (---, ***, ___)
 * - Inline code (single and multi-backtick), bold, italic, bold+italic, strikethrough
 * - Links (inline, reference-style, autolinks, bare URLs) and images with strict URL sanitization
 * - Backslash escapes and safe XSS-proof HTML escaping (allowing only safe <br> breaks)
 */
(function (root, factory) {
  const api = factory();
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.renderMarkdown = api.renderMarkdown;
    root.MarkdownRenderer = api;
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const ASCII_PUNCT = new Set(
    "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~".split("")
  );

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function expandLeadingTabs(line) {
    let i = 0;
    let col = 0;
    while (i < line.length) {
      if (line[i] === " ") {
        col += 1;
        i += 1;
      } else if (line[i] === "\t") {
        col += 4 - (col % 4);
        i += 1;
      } else {
        break;
      }
    }
    return { indent: col, rest: line.slice(i) };
  }

  function stripIndent(line, count) {
    let col = 0;
    let i = 0;
    while (i < line.length && col < count) {
      if (line[i] === " ") {
        col += 1;
        i += 1;
      } else if (line[i] === "\t") {
        const nextCol = col + (4 - (col % 4));
        if (nextCol > count) {
          return " ".repeat(nextCol - count) + line.slice(i + 1);
        }
        col = nextCol;
        i += 1;
      } else {
        break;
      }
    }
    return line.slice(i);
  }

  function normalizeRefLabel(label) {
    return String(label).trim().replace(/\s+/g, " ").toLowerCase();
  }

  function sanitizeUrl(rawUrl, allowMailtoAndAnchor) {
    if (!rawUrl) return null;
    const trimmed = String(rawUrl).trim();
    if (!trimmed) return null;
    // Strip control characters and whitespace when checking protocol scheme
    const normalized = trimmed.replace(/[\u0000-\u0020]+/g, "").toLowerCase();
    if (allowMailtoAndAnchor && trimmed.startsWith("#")) {
      return trimmed;
    }
    if (
      normalized.startsWith("http://") ||
      normalized.startsWith("https://")
    ) {
      return trimmed;
    }
    if (allowMailtoAndAnchor && normalized.startsWith("mailto:")) {
      return trimmed;
    }
    // Allow relative paths (no scheme before first / ? #)
    if (
      trimmed.startsWith("/") &&
      !trimmed.startsWith("//")
    ) {
      return trimmed;
    }
    if (trimmed.startsWith("./") || trimmed.startsWith("../")) {
      return trimmed;
    }
    // Reject anything with an explicit scheme (javascript:, vbscript:, data:, etc.)
    const schemeMatch = normalized.match(/^([a-z][a-z0-9+.-]*):/);
    if (schemeMatch) {
      return null;
    }
    return trimmed;
  }

  /* ---------------- Reference Link Definitions ---------------- */

  function extractLinkDefinitions(lines) {
    const refs = new Map();
    const remaining = [];
    let inFence = false;
    let fenceChar = "";
    let fenceLen = 0;

    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      if (!inFence) {
        const openFence = matchFenceOpen(line);
        if (openFence) {
          inFence = true;
          fenceChar = openFence.char;
          fenceLen = openFence.length;
          remaining.push(line);
          continue;
        }
        const defMatch = line.match(
          /^[ ]{0,3}\[([^\]]+)\]:[ \t]*(?:<([^>\n]+)>|([^\s]+))(?:[ \t]+(?:"([^"\n]*)"|'([^'\n]*)'|\(([^)\n]*)\)))?[ \t]*$/
        );
        if (defMatch) {
          const key = normalizeRefLabel(defMatch[1]);
          const url = defMatch[2] || defMatch[3] || "";
          const title = defMatch[4] ?? defMatch[5] ?? defMatch[6] ?? "";
          if (key && !refs.has(key)) {
            refs.set(key, { url, title });
          }
          continue;
        }
      } else if (isFenceClose(line, fenceChar, fenceLen)) {
        inFence = false;
      }
      remaining.push(line);
    }

    return { lines: remaining, refs };
  }

  /* ---------------- Block Matchers ---------------- */

  function matchFenceOpen(line) {
    const m = line.match(/^([ ]{0,3})(`{3,}|~{3,})(.*)$/);
    if (!m) return null;
    const indent = m[1].length;
    const fence = m[2];
    const info = m[3];
    const char = fence[0];
    // Per CommonMark, backtick fence info strings cannot contain backticks
    if (char === "`" && info.includes("`")) {
      return null;
    }
    return {
      indent,
      char,
      length: fence.length,
      info: info.trim(),
    };
  }

  function isFenceClose(line, fenceChar, fenceLen) {
    const re = new RegExp(`^[ ]{0,3}${fenceChar}{${fenceLen},}[ \\t]*$`);
    return re.test(line);
  }

  function matchAtxHeading(line) {
    const m = line.match(/^[ ]{0,3}(#{1,6})(?:[ \t]+(.*?)|[ \t]*)$/);
    if (!m) return null;
    const level = m[1].length;
    let content = (m[2] || "").trim();
    // Strip optional closing sequence of # preceded by whitespace
    content = content.replace(/(?:^|[ \t]+)#+[ \t]*$/, "").trim();
    return { level, content };
  }

  function isHorizontalRule(line) {
    return /^[ ]{0,3}(?:(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,})$/.test(
      line
    );
  }

  function matchSetextUnderline(line) {
    const m = line.match(/^[ ]{0,3}(=+|-+)[ \t]*$/);
    if (!m) return null;
    return m[1][0] === "=" ? 1 : 2;
  }

  function isBlockquoteLine(line) {
    return /^[ ]{0,3}>/.test(line);
  }

  function stripBlockquotePrefix(line) {
    return line.replace(/^[ ]{0,3}> ?/, "");
  }

  function matchListItem(line) {
    if (isHorizontalRule(line)) return null;
    const { indent, rest } = expandLeadingTabs(line);
    const ulMatch = rest.match(/^([-*+])(?:([ \t]+)(.*)|[ \t]*)$/);
    if (ulMatch) {
      const markerLen = 1 + (ulMatch[2] ? expandLeadingTabs(ulMatch[2]).indent : 1);
      return {
        type: "ul",
        marker: ulMatch[1],
        start: 1,
        indent,
        contentIndent: indent + markerLen,
        content: ulMatch[3] || "",
      };
    }
    const olMatch = rest.match(/^(\d{1,9})([.)])(?:([ \t]+)(.*)|[ \t]*)$/);
    if (olMatch) {
      const markerWidth =
        olMatch[1].length +
        1 +
        (olMatch[3] ? expandLeadingTabs(olMatch[3]).indent : 1);
      return {
        type: "ol",
        marker: olMatch[2],
        start: parseInt(olMatch[1], 10),
        indent,
        contentIndent: indent + markerWidth,
        content: olMatch[4] || "",
      };
    }
    return null;
  }

  /* ---------------- GFM Table Helpers ---------------- */

  function splitTableRow(line) {
    let trimmed = line.trim();
    if (!trimmed) return [];
    const hasLeadingPipe = trimmed.startsWith("|");
    // Strip leading unescaped pipe
    if (hasLeadingPipe) {
      trimmed = trimmed.slice(1);
    }
    // Strip trailing unescaped pipe
    let trailingEscapes = 0;
    for (let k = trimmed.length - 2; k >= 0 && trimmed[k] === "\\"; k--) {
      trailingEscapes += 1;
    }
    if (trimmed.endsWith("|") && trailingEscapes % 2 === 0) {
      trimmed = trimmed.slice(0, -1);
    }

    const cells = [];
    let current = "";
    let i = 0;
    let codeTicks = 0;

    while (i < trimmed.length) {
      const ch = trimmed[i];
      if (ch === "\\" && i + 1 < trimmed.length && trimmed[i + 1] === "|") {
        // Unescape \| even inside backtick code spans (per GFM table spec)
        current += "|";
        i += 2;
        continue;
      }
      if (ch === "`") {
        let j = i;
        while (j < trimmed.length && trimmed[j] === "`") j++;
        const len = j - i;
        if (codeTicks === 0) {
          codeTicks = len;
        } else if (codeTicks === len) {
          codeTicks = 0;
        }
        current += trimmed.slice(i, j);
        i = j;
        continue;
      }
      if (ch === "|" && codeTicks === 0) {
        cells.push(current.trim());
        current = "";
        i += 1;
        continue;
      }
      current += ch;
      i += 1;
    }
    cells.push(current.trim());
    return cells;
  }

  function parseTableDelimiter(line) {
    const trimmed = line.trim();
    if (!trimmed || !trimmed.includes("-")) return null;
    // Must contain only pipes, dashes, colons, spaces/tabs
    if (!/^[|:\- \t]+$/.test(trimmed)) return null;
    const rawCells = splitTableRow(trimmed);
    if (rawCells.length === 0) return null;
    // A single-column table must explicitly have a pipe so `---` is not misparsed
    if (rawCells.length === 1 && !trimmed.includes("|")) return null;

    const alignments = [];
    for (const cell of rawCells) {
      if (!/^:?-{1,}:?$/.test(cell)) return null;
      const left = cell.startsWith(":");
      const right = cell.endsWith(":");
      if (left && right) {
        alignments.push("center");
      } else if (right) {
        alignments.push("right");
      } else if (left) {
        alignments.push("left");
      } else {
        alignments.push(null);
      }
    }
    return alignments;
  }

  function matchTableStart(lines, idx) {
    if (idx + 1 >= lines.length) return null;
    const headerLine = lines[idx];
    const delimLine = lines[idx + 1];
    if (!headerLine.includes("|")) return null;
    const alignments = parseTableDelimiter(delimLine);
    if (!alignments) return null;
    const headers = splitTableRow(headerLine);
    if (headers.length !== alignments.length) return null;
    return { headers, alignments };
  }

  /* ---------------- Block Parser ---------------- */

  function renderCodeBlock(langInfo, codeLines) {
    const rawLang = (langInfo || "").split(/\s+/)[0] || "";
    const displayLang = escapeHtml(rawLang || "text");
    const safeClassLang = rawLang.replace(/[^a-zA-Z0-9_+-]/g, "").toLowerCase();
    const codeClassAttr = safeClassLang
      ? ` class="language-${escapeHtml(safeClassLang)}"`
      : "";
    const codeText = escapeHtml(codeLines.join("\n"));

    return (
      `<div class="code-block-wrap">` +
        `<div class="code-block-header">` +
          `<span class="code-lang">${displayLang}</span>` +
          `<button type="button" class="copy-code-btn">Copy</button>` +
        `</div>` +
        `<pre><code${codeClassAttr}>${codeText}</code></pre>` +
      `</div>`
    );
  }

  function canInterruptParagraph(lines, idx) {
    const line = lines[idx];
    if (!line.trim()) return true;
    if (matchFenceOpen(line)) return true;
    if (matchAtxHeading(line)) return true;
    if (isHorizontalRule(line)) return true;
    if (isBlockquoteLine(line)) return true;
    if (matchTableStart(lines, idx)) return true;
    const listItem = matchListItem(line);
    if (listItem) {
      // Unordered list items with content or ordered list starting at 1 interrupt paragraphs
      if (listItem.type === "ul" && listItem.content.trim() !== "") return true;
      if (
        listItem.type === "ol" &&
        listItem.start === 1 &&
        listItem.content.trim() !== ""
      ) {
        return true;
      }
    }
    return false;
  }

  function parseParagraphLines(paraLines, refs) {
    const renderedLines = paraLines.map((line, idx) => {
      let cleaned = line;
      if (idx < paraLines.length - 1) {
        // Strip markdown hard-break markers (trailing 2+ spaces or trailing \)
        cleaned = cleaned.replace(/(?:[ ]{2,}|\\)$/, "");
      }
      return parseInline(cleaned.trimStart(), refs);
    });
    return renderedLines.join("<br>");
  }

  function parseBlocks(lines, refs) {
    const html = [];
    let i = 0;

    while (i < lines.length) {
      const line = lines[i];

      // Skip blank lines
      if (!line.trim()) {
        i += 1;
        continue;
      }

      // 1. Fenced code block
      const fence = matchFenceOpen(line);
      if (fence) {
        const codeLines = [];
        i += 1;
        while (i < lines.length && !isFenceClose(lines[i], fence.char, fence.length)) {
          codeLines.push(stripIndent(lines[i], fence.indent));
          i += 1;
        }
        if (i < lines.length) {
          i += 1; // consume closing fence
        }
        html.push(renderCodeBlock(fence.info, codeLines));
        continue;
      }

      // 2. ATX Heading
      const heading = matchAtxHeading(line);
      if (heading) {
        html.push(
          `<h${heading.level}>${parseInline(heading.content, refs)}</h${heading.level}>`
        );
        i += 1;
        continue;
      }

      // 3. Horizontal rule
      if (isHorizontalRule(line)) {
        html.push("<hr>");
        i += 1;
        continue;
      }

      // 4. Blockquote (grouped, recursive)
      if (isBlockquoteLine(line)) {
        const quoteLines = [];
        while (i < lines.length) {
          if (isBlockquoteLine(lines[i])) {
            quoteLines.push(stripBlockquotePrefix(lines[i]));
            i += 1;
          } else if (
            lines[i].trim() !== "" &&
            quoteLines.length > 0 &&
            quoteLines[quoteLines.length - 1].trim() !== "" &&
            !canInterruptParagraph(lines, i)
          ) {
            // Lazy continuation line
            quoteLines.push(lines[i]);
            i += 1;
          } else {
            break;
          }
        }
        html.push(`<blockquote>${parseBlocks(quoteLines, refs)}</blockquote>`);
        continue;
      }

      // 5. GFM Table
      const tableStart = matchTableStart(lines, i);
      if (tableStart) {
        const { headers, alignments } = tableStart;
        const rows = [];
        i += 2;
        while (i < lines.length) {
          const rowLine = lines[i];
          if (!rowLine.trim()) break;
          if (
            matchFenceOpen(rowLine) ||
            matchAtxHeading(rowLine) ||
            isHorizontalRule(rowLine) ||
            isBlockquoteLine(rowLine)
          ) {
            break;
          }
          if (!rowLine.includes("|")) break;
          const cells = splitTableRow(rowLine);
          rows.push(cells);
          i += 1;
        }

        const colCount = headers.length;
        const thHtml = headers
          .map((cell, colIdx) => {
            const align = alignments[colIdx];
            const style = align ? ` style="text-align:${align}"` : "";
            return `<th${style}>${parseInline(cell, refs)}</th>`;
          })
          .join("");

        const bodyHtml = rows
          .map((cells) => {
            const tds = [];
            for (let c = 0; c < colCount; c++) {
              const align = alignments[c];
              const style = align ? ` style="text-align:${align}"` : "";
              tds.push(`<td${style}>${parseInline(cells[c] || "", refs)}</td>`);
            }
            return `<tr>${tds.join("")}</tr>`;
          })
          .join("");

        html.push(
          `<div class="table-wrap"><table>` +
            `<thead><tr>${thHtml}</tr></thead>` +
            (bodyHtml ? `<tbody>${bodyHtml}</tbody>` : "") +
          `</table></div>`
        );
        continue;
      }

      // 6. List (unordered or ordered, with nesting & task list support)
      const firstItem = matchListItem(line);
      if (firstItem) {
        const listResult = parseList(lines, i, firstItem, refs);
        html.push(listResult.html);
        i = listResult.nextIndex;
        continue;
      }

      // 7. Paragraph (or Setext heading)
      const paraLines = [line];
      i += 1;
      let setextLevel = null;
      while (i < lines.length) {
        const nextLine = lines[i];
        const underlineLevel = matchSetextUnderline(nextLine);
        if (underlineLevel !== null) {
          setextLevel = underlineLevel;
          i += 1;
          break;
        }
        if (canInterruptParagraph(lines, i)) {
          break;
        }
        paraLines.push(nextLine);
        i += 1;
      }

      if (setextLevel !== null) {
        const headingText = paraLines.map((l) => l.trim()).join(" ");
        html.push(
          `<h${setextLevel}>${parseInline(headingText, refs)}</h${setextLevel}>`
        );
      } else {
        html.push(`<p>${parseParagraphLines(paraLines, refs)}</p>`);
      }
    }

    return html.join("\n");
  }

  function parseList(lines, startIndex, firstItem, refs) {
    const listType = firstItem.type;
    const baseIndent = firstItem.indent;
    const startNumber = firstItem.start;
    const items = [];
    let loose = false;
    let i = startIndex;

    while (i < lines.length) {
      const itemMatch = matchListItem(lines[i]);
      if (
        !itemMatch ||
        itemMatch.type !== listType ||
        itemMatch.indent !== baseIndent
      ) {
        break;
      }

      const contentIndent = itemMatch.contentIndent;
      const itemLines = [itemMatch.content];
      i += 1;

      let insideFence = false;
      let fenceChar = "";
      let fenceLen = 0;
      let fenceDedent = contentIndent;

      // Check if the first line itself starts a fence (unlikely, usually empty first line)
      const firstFence = matchFenceOpen(itemMatch.content);
      if (firstFence) {
        insideFence = true;
        fenceChar = firstFence.char;
        fenceLen = firstFence.length;
        fenceDedent = contentIndent;
      }

      let sawBlankAfterContent = false;
      let hadInternalBlank = false;

      while (i < lines.length) {
        const curLine = lines[i];

        if (insideFence) {
          const stripped = stripIndent(curLine, fenceDedent);
          itemLines.push(stripped);
          if (isFenceClose(stripped, fenceChar, fenceLen)) {
            insideFence = false;
          }
          i += 1;
          continue;
        }

        if (!curLine.trim()) {
          // Look ahead to see if this blank line is followed by continuation or another item
          let peek = i;
          while (peek < lines.length && !lines[peek].trim()) {
            peek += 1;
          }
          if (peek >= lines.length) {
            i = peek;
            break;
          }
          const nextNonBlank = lines[peek];
          const nextInfo = expandLeadingTabs(nextNonBlank);
          const nextSibling = matchListItem(nextNonBlank);

          if (
            nextSibling &&
            nextSibling.type === listType &&
            nextSibling.indent === baseIndent
          ) {
            // Blank line between sibling items -> loose list
            loose = true;
            i = peek;
            break;
          }

          if (nextInfo.indent > baseIndent) {
            // Indented continuation belonging to this item after blank line
            hadInternalBlank = true;
            for (let b = i; b < peek; b++) {
              itemLines.push("");
            }
            i = peek;
            continue;
          }

          // Blank line followed by non-indented unrelated block -> end of list
          i = peek;
          break;
        }

        const { indent: curIndent } = expandLeadingTabs(curLine);
        const maybeItem = matchListItem(curLine);

        // Sibling list item at same baseIndent
        if (maybeItem && maybeItem.indent <= baseIndent) {
          break;
        }

        // Indented line belonging to this item (sub-list, code block, blockquote, continuation)
        if (curIndent > baseIndent) {
          const dedentBy = Math.min(curIndent, contentIndent);
          const stripped = stripIndent(curLine, dedentBy);
          const openFence = matchFenceOpen(stripped);
          if (openFence) {
            insideFence = true;
            fenceChar = openFence.char;
            fenceLen = openFence.length;
            fenceDedent = dedentBy;
          }
          itemLines.push(stripped);
          i += 1;
          continue;
        }

        // Non-indented line: stops list if it starts a new block construct
        if (canInterruptParagraph(lines, i)) {
          break;
        }

        // Lazy continuation of the current item paragraph
        if (sawBlankAfterContent) {
          break;
        }
        itemLines.push(curLine);
        i += 1;
      }

      if (hadInternalBlank) {
        loose = true;
      }
      items.push(itemLines);
    }

    let hasTaskItem = false;
    const renderedItems = items.map((itemLines) => {
      let taskPrefix = "";
      const workingLines = itemLines.slice();
      const taskMatch = workingLines[0].match(/^\[([ xX])\](?:[ \t]+(.*)|[ \t]*)$/);
      if (taskMatch) {
        hasTaskItem = true;
        const checked = taskMatch[1].toLowerCase() === "x";
        taskPrefix = `<input type="checkbox" class="task-checkbox" disabled${checked ? " checked" : ""}> `;
        workingLines[0] = taskMatch[2] || "";
      }

      const innerHtml = parseBlocks(workingLines, refs);
      const liClass = taskPrefix ? ' class="task-list-item"' : "";

      if (!loose) {
        // Unwrap single-paragraph tight item so <li> doesn't get extra <p> margins
        const singleParaMatch = innerHtml.match(/^<p>([\s\S]*?)<\/p>$/);
        if (singleParaMatch) {
          return `<li${liClass}>${taskPrefix}${singleParaMatch[1]}</li>`;
        }
        // Unwrap leading <p> before nested list in tight lists
        const leadParaMatch = innerHtml.match(/^<p>([\s\S]*?)<\/p>\n([\s\S]+)$/);
        if (leadParaMatch && /^<(?:ul|ol)\b/.test(leadParaMatch[2])) {
          return `<li${liClass}>${taskPrefix}${leadParaMatch[1]}\n${leadParaMatch[2]}</li>`;
        }
      }

      if (taskPrefix) {
        if (innerHtml.startsWith("<p>")) {
          return `<li${liClass}><p>${taskPrefix}${innerHtml.slice(3)}</li>`;
        }
        return `<li${liClass}>${taskPrefix}${innerHtml}</li>`;
      }
      return `<li>${innerHtml}</li>`;
    });

    const attrs = [];
    if (listType === "ol" && startNumber !== 1) {
      attrs.push(`start="${startNumber}"`);
    }
    if (listType === "ul" && hasTaskItem) {
      attrs.push('class="task-list"');
    }
    const attrStr = attrs.length ? ` ${attrs.join(" ")}` : "";
    return {
      html: `<${listType}${attrStr}>\n${renderedItems.join("\n")}\n</${listType}>`,
      nextIndex: i,
    };
  }

  /* ---------------- Inline Parser ---------------- */

  function isWhitespaceChar(ch) {
    return !ch || /\s/.test(ch);
  }

  function isWordChar(ch) {
    return Boolean(ch && /[a-zA-Z0-9]/.test(ch));
  }

  function isPunctChar(ch) {
    return Boolean(ch && ASCII_PUNCT.has(ch));
  }

  function findClosingCodeSpan(text, openEnd, tickLen) {
    let i = openEnd;
    while (i < text.length) {
      if (text[i] === "`") {
        let j = i;
        while (j < text.length && text[j] === "`") j++;
        if (j - i === tickLen) {
          return i;
        }
        i = j;
      } else {
        i += 1;
      }
    }
    return -1;
  }

  function findMatchingBracket(text, openIdx) {
    let depth = 0;
    let i = openIdx;
    while (i < text.length) {
      const ch = text[i];
      if (ch === "\\" && i + 1 < text.length) {
        i += 2;
        continue;
      }
      if (ch === "`") {
        let j = i;
        while (j < text.length && text[j] === "`") j++;
        const close = findClosingCodeSpan(text, j, j - i);
        if (close !== -1) {
          i = close + (j - i);
          continue;
        }
        i = j;
        continue;
      }
      if (ch === "[") {
        depth += 1;
      } else if (ch === "]") {
        depth -= 1;
        if (depth === 0) return i;
      }
      i += 1;
    }
    return -1;
  }

  function parseInlineLinkDestination(text, openParenIdx) {
    let i = openParenIdx + 1;
    while (i < text.length && /[ \t\n]/.test(text[i])) i++;
    if (i >= text.length) return null;

    let url = "";
    if (text[i] === "<") {
      const closeAngle = text.indexOf(">", i + 1);
      if (closeAngle === -1 || text.slice(i + 1, closeAngle).includes("\n")) {
        return null;
      }
      url = text.slice(i + 1, closeAngle);
      i = closeAngle + 1;
    } else {
      let parenDepth = 0;
      const start = i;
      while (i < text.length) {
        const ch = text[i];
        if (ch === "\\" && i + 1 < text.length && ASCII_PUNCT.has(text[i + 1])) {
          url += text[i + 1];
          i += 2;
          continue;
        }
        if (/[ \t\n]/.test(ch)) break;
        if (ch === "(") {
          parenDepth += 1;
          url += ch;
          i += 1;
          continue;
        }
        if (ch === ")") {
          if (parenDepth === 0) break;
          parenDepth -= 1;
          url += ch;
          i += 1;
          continue;
        }
        url += ch;
        i += 1;
      }
      if (i === start && text[i] !== ")") return null;
    }

    while (i < text.length && /[ \t\n]/.test(text[i])) i++;

    let title = "";
    if (i < text.length && (text[i] === '"' || text[i] === "'")) {
      const quote = text[i];
      i += 1;
      while (i < text.length && text[i] !== quote) {
        if (text[i] === "\\" && i + 1 < text.length) {
          title += text[i + 1];
          i += 2;
        } else {
          title += text[i];
          i += 1;
        }
      }
      if (i >= text.length || text[i] !== quote) return null;
      i += 1;
      while (i < text.length && /[ \t\n]/.test(text[i])) i++;
    }

    if (i >= text.length || text[i] !== ")") return null;
    return { url, title, endIdx: i + 1 };
  }

  function findClosingDelimiter(text, startIdx, delim) {
    const ch = delim[0];
    const len = delim.length;
    let i = startIdx;

    while (i < text.length) {
      if (text[i] === "\\" && i + 1 < text.length) {
        i += 2;
        continue;
      }
      if (text[i] === "`") {
        let j = i;
        while (j < text.length && text[j] === "`") j++;
        const close = findClosingCodeSpan(text, j, j - i);
        if (close !== -1) {
          i = close + (j - i);
          continue;
        }
        i = j;
        continue;
      }
      if (text[i] === ch) {
        let runEnd = i;
        while (runEnd < text.length && text[runEnd] === ch) runEnd++;
        const runLen = runEnd - i;

        const before = i > 0 ? text[i - 1] : "";
        const after = runEnd < text.length ? text[runEnd] : "";
        const validClose =
          !isWhitespaceChar(before) &&
          (ch !== "_" || !isWordChar(after));

        if (validClose) {
          if (len === 1 && runLen === 1) {
            return i;
          }
          if (len === 1 && runLen >= 3) {
            // Can close an outer single delimiter at the end of a triple run
            return runEnd - 1;
          }
          if (len === 2 && runLen >= 2) {
            if (runLen >= 3) {
              // If inner text has an odd number of single `ch` delimiters,
              // let the first `ch` close the inner italic and the last two close bold.
              const innerSlice = text.slice(startIdx, i);
              let singleCount = 0;
              for (let k = 0; k < innerSlice.length; ) {
                if (innerSlice[k] === "\\" && k + 1 < innerSlice.length) {
                  k += 2;
                  continue;
                }
                if (innerSlice[k] === "`") {
                  let m = k;
                  while (m < innerSlice.length && innerSlice[m] === "`") m++;
                  const c = findClosingCodeSpan(innerSlice, m, m - k);
                  k = c !== -1 ? c + (m - k) : m;
                  continue;
                }
                if (innerSlice[k] === ch) {
                  let m = k;
                  while (m < innerSlice.length && innerSlice[m] === ch) m++;
                  if (m - k === 1) singleCount += 1;
                  k = m;
                  continue;
                }
                k += 1;
              }
              if (singleCount % 2 === 1) {
                return runEnd - 2;
              }
            }
            return i;
          }
          if (len === 3 && runLen >= 3) {
            return i;
          }
        }
        i = runEnd;
        continue;
      }
      i += 1;
    }
    return -1;
  }

  function trimTrailingUrlPunctuation(url) {
    let result = url;
    while (result.length > 0) {
      const last = result[result.length - 1];
      if (/[.,;:!?'"*_~]/.test(last)) {
        result = result.slice(0, -1);
        continue;
      }
      if (last === ")") {
        const opens = (result.match(/\(/g) || []).length;
        const closes = (result.match(/\)/g) || []).length;
        if (closes > opens) {
          result = result.slice(0, -1);
          continue;
        }
      }
      if (last === "]") {
        const opens = (result.match(/\[/g) || []).length;
        const closes = (result.match(/\]/g) || []).length;
        if (closes > opens) {
          result = result.slice(0, -1);
          continue;
        }
      }
      if (last === "}") {
        const opens = (result.match(/\{/g) || []).length;
        const closes = (result.match(/\}/g) || []).length;
        if (closes > opens) {
          result = result.slice(0, -1);
          continue;
        }
      }
      break;
    }
    return result;
  }

  function renderAnchor(labelHtml, rawUrl, title) {
    const safeUrl = sanitizeUrl(rawUrl, true);
    if (!safeUrl) return null;
    const isExternal = /^https?:\/\//i.test(safeUrl);
    const titleAttr = title ? ` title="${escapeHtml(title)}"` : "";
    const targetAttr = isExternal
      ? ' target="_blank" rel="noopener noreferrer"'
      : "";
    return `<a href="${escapeHtml(safeUrl)}"${titleAttr}${targetAttr}>${labelHtml}</a>`;
  }

  function renderImage(altText, rawUrl, title) {
    const safeUrl = sanitizeUrl(rawUrl, false);
    if (!safeUrl) return null;
    const titleAttr = title ? ` title="${escapeHtml(title)}"` : "";
    return `<img src="${escapeHtml(safeUrl)}" alt="${escapeHtml(altText)}"${titleAttr} loading="lazy">`;
  }

  function parseInline(text, refs, opts) {
    if (!text) return "";
    const insideLink = Boolean(opts && opts.insideLink);
    let out = "";
    let i = 0;

    while (i < text.length) {
      const ch = text[i];

      // 1. Backslash escape
      if (ch === "\\" && i + 1 < text.length && ASCII_PUNCT.has(text[i + 1])) {
        out += escapeHtml(text[i + 1]);
        i += 2;
        continue;
      }

      // 2. Inline code span (single or multi-backtick)
      if (ch === "`") {
        let j = i;
        while (j < text.length && text[j] === "`") j++;
        const tickLen = j - i;
        const closeIdx = findClosingCodeSpan(text, j, tickLen);
        if (closeIdx !== -1) {
          let code = text.slice(j, closeIdx).replace(/\n/g, " ");
          if (
            code.length >= 2 &&
            code.startsWith(" ") &&
            code.endsWith(" ") &&
            /[^ ]/.test(code)
          ) {
            code = code.slice(1, -1);
          }
          out += `<code class="inline-code">${escapeHtml(code)}</code>`;
          i = closeIdx + tickLen;
          continue;
        }
        out += "`".repeat(tickLen);
        i = j;
        continue;
      }

      // 3. Safe <br>, autolinks <https://...> / <email>, or escaped <
      if (ch === "<") {
        const rest = text.slice(i);
        const brMatch = rest.match(/^<br\s*\/?>/i);
        if (brMatch) {
          out += "<br>";
          i += brMatch[0].length;
          continue;
        }
        if (!insideLink) {
          const urlAuto = rest.match(/^<(https?:\/\/[^\s<>]+)>/i);
          if (urlAuto) {
            const anchor = renderAnchor(escapeHtml(urlAuto[1]), urlAuto[1], "");
            if (anchor) {
              out += anchor;
              i += urlAuto[0].length;
              continue;
            }
          }
          const mailAuto = rest.match(
            /^<([a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*)>/
          );
          if (mailAuto) {
            const email = mailAuto[1];
            out += `<a href="mailto:${escapeHtml(email)}">${escapeHtml(email)}</a>`;
            i += mailAuto[0].length;
            continue;
          }
        }
        out += "&lt;";
        i += 1;
        continue;
      }

      // 4. Images: ![alt](url "title") or reference image
      if (ch === "!" && text[i + 1] === "[") {
        const closeBracket = findMatchingBracket(text, i + 1);
        if (closeBracket !== -1) {
          const altText = text.slice(i + 2, closeBracket);
          if (text[closeBracket + 1] === "(") {
            const dest = parseInlineLinkDestination(text, closeBracket + 1);
            if (dest) {
              const imgHtml = renderImage(altText, dest.url, dest.title);
              if (imgHtml) {
                out += imgHtml;
                i = dest.endIdx;
                continue;
              }
            }
          } else if (refs && refs.size > 0) {
            const refRes = resolveReferenceLink(text, closeBracket, altText, refs);
            if (refRes) {
              const imgHtml = renderImage(altText, refRes.url, refRes.title);
              if (imgHtml) {
                out += imgHtml;
                i = refRes.endIdx;
                continue;
              }
            }
          }
        }
        out += "!";
        i += 1;
        continue;
      }

      // 5. Links: [label](url "title") or reference link
      if (ch === "[" && !insideLink) {
        const closeBracket = findMatchingBracket(text, i);
        if (closeBracket !== -1) {
          const label = text.slice(i + 1, closeBracket);
          if (text[closeBracket + 1] === "(") {
            const dest = parseInlineLinkDestination(text, closeBracket + 1);
            if (dest) {
              const labelHtml = parseInline(label, refs, { insideLink: true });
              const anchor = renderAnchor(labelHtml, dest.url, dest.title);
              if (anchor) {
                out += anchor;
                i = dest.endIdx;
                continue;
              }
            }
          } else if (refs && refs.size > 0) {
            const refRes = resolveReferenceLink(text, closeBracket, label, refs);
            if (refRes) {
              const labelHtml = parseInline(label, refs, { insideLink: true });
              const anchor = renderAnchor(labelHtml, refRes.url, refRes.title);
              if (anchor) {
                out += anchor;
                i = refRes.endIdx;
                continue;
              }
            }
          }
        }
        out += "[";
        i += 1;
        continue;
      }

      // 6. Strikethrough: ~~text~~
      if (ch === "~" && text[i + 1] === "~") {
        const afterOpen = text[i + 2] || "";
        if (!isWhitespaceChar(afterOpen) && afterOpen !== "~") {
          const closeIdx = findClosingDelimiter(text, i + 2, "~~");
          if (closeIdx !== -1 && closeIdx > i + 2) {
            const inner = text.slice(i + 2, closeIdx);
            out += `<del>${parseInline(inner, refs, opts)}</del>`;
            i = closeIdx + 2;
            continue;
          }
        }
        out += "~~";
        i += 2;
        continue;
      }

      // 7. Emphasis & Strong: *, **, ***, _, __, ___
      if (ch === "*" || ch === "_") {
        let runEnd = i;
        while (runEnd < text.length && text[runEnd] === ch) runEnd++;
        const runLen = runEnd - i;
        const before = i > 0 ? text[i - 1] : "";
        const after = runEnd < text.length ? text[runEnd] : "";

        const canOpen =
          !isWhitespaceChar(after) &&
          (ch !== "_" || !isWordChar(before)) &&
          (!isPunctChar(after) || isWhitespaceChar(before) || isPunctChar(before));

        if (canOpen) {
          // Handle *** / ___ (exact triple or nested bold+italic)
          if (runLen >= 3) {
            const close3 = findClosingDelimiter(text, runEnd, ch.repeat(3));
            if (close3 !== -1 && close3 > runEnd) {
              const inner = text.slice(i + 3, close3);
              out += `<strong><em>${parseInline(inner, refs, opts)}</em></strong>`;
              i = close3 + 3;
              continue;
            }
            const close2 = findClosingDelimiter(text, runEnd, ch.repeat(2));
            const close1 = findClosingDelimiter(text, runEnd, ch);
            if (close1 !== -1 && (close2 === -1 || close1 > close2)) {
              const inner = text.slice(i + 1, close1);
              out += `<em>${parseInline(inner, refs, opts)}</em>`;
              i = close1 + 1;
              continue;
            }
            if (close2 !== -1) {
              const inner = text.slice(i + 2, close2);
              out += `<strong>${parseInline(inner, refs, opts)}</strong>`;
              i = close2 + 2;
              continue;
            }
          }
          // Try ** / __
          if (runLen === 2) {
            const close2 = findClosingDelimiter(text, i + 2, ch.repeat(2));
            if (close2 !== -1 && close2 > i + 2) {
              const inner = text.slice(i + 2, close2);
              out += `<strong>${parseInline(inner, refs, opts)}</strong>`;
              i = close2 + 2;
              continue;
            }
          }
          // Try * / _
          if (runLen === 1) {
            const close1 = findClosingDelimiter(text, i + 1, ch);
            if (close1 !== -1 && close1 > i + 1) {
              const inner = text.slice(i + 1, close1);
              out += `<em>${parseInline(inner, refs, opts)}</em>`;
              i = close1 + 1;
              continue;
            }
          }
        }

        out += ch.repeat(runLen);
        i = runEnd;
        continue;
      }

      // 8. Bare GFM URLs (https://..., http://..., www....)
      if (
        !insideLink &&
        (ch === "h" || ch === "H" || ch === "w" || ch === "W") &&
        (i === 0 || /[\s([{"'<>]/.test(text[i - 1]))
      ) {
        const rest = text.slice(i);
        const urlMatch = rest.match(
          /^(?:https?:\/\/[^\s<>]+|www\.[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+[^\s<>]*)/i
        );
        if (urlMatch) {
          const cleanUrl = trimTrailingUrlPunctuation(urlMatch[0]);
          if (cleanUrl.length > 0) {
            const href = /^https?:\/\//i.test(cleanUrl)
              ? cleanUrl
              : `https://${cleanUrl}`;
            const anchor = renderAnchor(escapeHtml(cleanUrl), href, "");
            if (anchor) {
              out += anchor;
              i += cleanUrl.length;
              continue;
            }
          }
        }
      }

      // 9. Plain character (HTML-escaped)
      out += escapeHtml(ch);
      i += 1;
    }

    return out;
  }

  function resolveReferenceLink(text, closeBracket, label, refs) {
    if (text[closeBracket + 1] === "[") {
      const refEnd = findMatchingBracket(text, closeBracket + 1);
      if (refEnd !== -1) {
        const rawRef = text.slice(closeBracket + 2, refEnd);
        const key = normalizeRefLabel(rawRef || label);
        const def = refs.get(key);
        if (def) {
          return { url: def.url, title: def.title, endIdx: refEnd + 1 };
        }
      }
      return null;
    }
    const key = normalizeRefLabel(label);
    const def = refs.get(key);
    if (def) {
      return { url: def.url, title: def.title, endIdx: closeBracket + 1 };
    }
    return null;
  }

  /* ---------------- Public API ---------------- */

  function renderMarkdown(text) {
    if (text == null || text === "") return "";
    const normalized = String(text).replace(/\r\n?/g, "\n");
    const rawLines = normalized.split("\n");
    const { lines, refs } = extractLinkDefinitions(rawLines);
    return parseBlocks(lines, refs);
  }

  return {
    renderMarkdown,
    escapeHtml,
  };
});
