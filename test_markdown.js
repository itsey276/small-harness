"use strict";

const assert = require("node:assert/strict");
const { describe, it } = require("node:test");
const { renderMarkdown } = require("./static/markdown.js");

describe("MarkdownRenderer", () => {
  it("renders headings h1 through h6 and Setext headings", () => {
    const md = [
      "# H1 Title",
      "## H2 Title ##",
      "### H3 *italic*",
      "#### H4",
      "##### H5",
      "###### H6",
      "",
      "Setext One",
      "==========",
      "",
      "Setext Two",
      "----------",
    ].join("\n");

    const html = renderMarkdown(md);
    assert.match(html, /<h1>H1 Title<\/h1>/);
    assert.match(html, /<h2>H2 Title<\/h2>/);
    assert.match(html, /<h3>H3 <em>italic<\/em><\/h3>/);
    assert.match(html, /<h4>H4<\/h4>/);
    assert.match(html, /<h5>H5<\/h5>/);
    assert.match(html, /<h6>H6<\/h6>/);
    assert.match(html, /<h1>Setext One<\/h1>/);
    assert.match(html, /<h2>Setext Two<\/h2>/);
  });

  it("renders horizontal rules without clashing with setext headings", () => {
    const html = renderMarkdown("Paragraph\n\n---\n\n***\n\n_ _ _");
    const hrs = html.match(/<hr>/g) || [];
    assert.equal(hrs.length, 3);
  });

  it("renders inline formatting including bold, italic, bold+italic, strikethrough, escapes, and intraword underscores", () => {
    const html = renderMarkdown(
      "**bold** and __also bold__ and *italic* and _also italic_ and ***both*** and ~~strike~~"
    );
    assert.match(html, /<strong>bold<\/strong>/);
    assert.match(html, /<strong>also bold<\/strong>/);
    assert.match(html, /<em>italic<\/em>/);
    assert.match(html, /<em>also italic<\/em>/);
    assert.match(html, /<strong><em>both<\/em><\/strong>/);
    assert.match(html, /<del>strike<\/del>/);

    // Nested emphasis
    assert.equal(
      renderMarkdown("**bold with *italic* inside**"),
      "<p><strong>bold with <em>italic</em> inside</strong></p>"
    );
    assert.equal(
      renderMarkdown("***bold** and italic*"),
      "<p><em><strong>bold</strong> and italic</em></p>"
    );
    assert.equal(
      renderMarkdown("***italic* and bold**"),
      "<p><strong><em>italic</em> and bold</strong></p>"
    );
    assert.equal(
      renderMarkdown("**a *b***"),
      "<p><strong>a <em>b</em></strong></p>"
    );

    // Intraword underscores and math multiplication must not trigger emphasis
    assert.equal(
      renderMarkdown("my_variable_name and foo_bar_baz and 2 * 3 * 4"),
      "<p>my_variable_name and foo_bar_baz and 2 * 3 * 4</p>"
    );

    // Escaped punctuation
    assert.equal(
      renderMarkdown("\\*not italic\\* and \\`not code\\`"),
      "<p>*not italic* and `not code`</p>"
    );
  });

  it("renders single and multi-backtick inline code spans", () => {
    assert.equal(
      renderMarkdown("Use `const x = a < b && c > d;` here"),
      '<p>Use <code class="inline-code">const x = a &lt; b &amp;&amp; c &gt; d;</code> here</p>'
    );
    assert.equal(
      renderMarkdown("Double ticks: `` `foo` ``"),
      '<p>Double ticks: <code class="inline-code">`foo`</code></p>'
    );
  });

  it("renders fenced code blocks with backticks, tildes, nested fences, and unclosed fences", () => {
    const md = [
      "```python",
      "def greet(name):",
      '    return f"Hello, {name} <3"',
      "```",
      "",
      "~~~bash",
      "echo 'hi'",
      "~~~",
      "",
      "````markdown",
      "```js",
      "console.log(1);",
      "```",
      "````",
    ].join("\n");

    const html = renderMarkdown(md);
    assert.match(html, /<span class="code-lang">python<\/span>/);
    assert.match(html, /<code class="language-python">def greet\(name\):\n    return f&quot;Hello, \{name\} &lt;3&quot;<\/code>/);
    assert.match(html, /<span class="code-lang">bash<\/span>/);
    assert.match(html, /<code class="language-markdown">```js\nconsole\.log\(1\);\n```<\/code>/);

    // Unclosed fence at EOF
    const unclosed = renderMarkdown("```json\n{\"a\": 1}");
    assert.match(unclosed, /<code class="language-json">\{&quot;a&quot;: 1\}<\/code>/);
  });

  it("renders GFM tables with alignment, escaped pipes, inline code pipes, and <br>", () => {
    const md = [
      "| Feature | Status | Notes |",
      "| :--- | :---: | ---: |",
      "| `a | b` | **Done** | Line 1<br>Line 2 |",
      "| Pipe \\| test | _WIP_ | `x \\|\\| y` |",
    ].join("\n");

    const html = renderMarkdown(md);
    assert.match(html, /<div class="table-wrap"><table>/);
    assert.match(html, /<th style="text-align:left">Feature<\/th>/);
    assert.match(html, /<th style="text-align:center">Status<\/th>/);
    assert.match(html, /<th style="text-align:right">Notes<\/th>/);
    assert.match(html, /<td style="text-align:left"><code class="inline-code">a \| b<\/code><\/td>/);
    assert.match(html, /<td style="text-align:center"><strong>Done<\/strong><\/td>/);
    assert.match(html, /<td style="text-align:right">Line 1<br>Line 2<\/td>/);
    assert.match(html, /<td style="text-align:left">Pipe \| test<\/td>/);
    assert.match(html, /<td style="text-align:right"><code class="inline-code">x \|\| y<\/code><\/td>/);
  });

  it("renders nested lists, ordered lists with custom start, code blocks in list items, and task lists", () => {
    const nested = [
      "- Parent 1",
      "  - Child 1a",
      "  - Child 1b",
      "- Parent 2",
    ].join("\n");
    const nestedHtml = renderMarkdown(nested);
    assert.match(nestedHtml, /<ul>\n<li>Parent 1\n<ul>\n<li>Child 1a<\/li>\n<li>Child 1b<\/li>\n<\/ul><\/li>\n<li>Parent 2<\/li>\n<\/ul>/);

    const orderedWithCode = [
      "3. Run script:",
      "",
      "   ```python",
      "   if True:",
      "       print(42)",
      "   ```",
      "",
      "4. Check output",
    ].join("\n");
    const ordHtml = renderMarkdown(orderedWithCode);
    assert.match(ordHtml, /<ol start="3">/);
    assert.match(ordHtml, /<code class="language-python">if True:\n    print\(42\)<\/code>/);
    assert.match(ordHtml, /<li><p>Check output<\/p><\/li>/);

    const tasks = [
      "- [x] Completed task",
      "- [ ] Pending task",
    ].join("\n");
    const taskHtml = renderMarkdown(tasks);
    assert.match(taskHtml, /<ul class="task-list">/);
    assert.match(taskHtml, /<input type="checkbox" class="task-checkbox" disabled checked> Completed task/);
    assert.match(taskHtml, /<input type="checkbox" class="task-checkbox" disabled> Pending task/);
  });

  it("groups multi-line and nested blockquotes with inner block elements", () => {
    const md = [
      "> Line 1",
      "> Line 2",
      ">",
      "> > Nested quote",
      ">",
      "> - Quoted item",
    ].join("\n");

    const html = renderMarkdown(md);
    assert.equal((html.match(/<blockquote>/g) || []).length, 2);
    assert.match(html, /<p>Line 1<br>Line 2<\/p>/);
    assert.match(html, /<blockquote><p>Nested quote<\/p><\/blockquote>/);
    assert.match(html, /<ul>\n<li>Quoted item<\/li>\n<\/ul>/);
  });

  it("renders inline links, balanced-paren URLs, reference links, autolinks, bare URLs, and images", () => {
    const md = [
      "See [Python](https://en.wikipedia.org/wiki/Python_(programming_language) \"Wiki\")",
      "and [**bold** `code`](https://example.com/a_b_c).",
      "Ref: [Docs][docs-ref] and bare https://example.com/foo_bar.",
      "Auto: <https://openai.com> and <dev@example.com>.",
      "Image: ![Logo](https://example.com/logo.png \"Site Logo\")",
      "",
      "[docs-ref]: https://docs.example.com/guide \"Guide\"",
    ].join("\n");

    const html = renderMarkdown(md);
    assert.match(
      html,
      /<a href="https:\/\/en\.wikipedia\.org\/wiki\/Python_\(programming_language\)" title="Wiki" target="_blank" rel="noopener noreferrer">Python<\/a>/
    );
    assert.match(
      html,
      /<a href="https:\/\/example\.com\/a_b_c" target="_blank" rel="noopener noreferrer"><strong>bold<\/strong> <code class="inline-code">code<\/code><\/a>/
    );
    assert.match(
      html,
      /<a href="https:\/\/docs\.example\.com\/guide" title="Guide" target="_blank" rel="noopener noreferrer">Docs<\/a>/
    );
    assert.match(
      html,
      /<a href="https:\/\/example\.com\/foo_bar" target="_blank" rel="noopener noreferrer">https:\/\/example\.com\/foo_bar<\/a>\./
    );
    assert.match(
      html,
      /<a href="mailto:dev@example\.com">dev@example\.com<\/a>/
    );
    assert.match(
      html,
      /<img src="https:\/\/example\.com\/logo\.png" alt="Logo" title="Site Logo" loading="lazy">/
    );
  });

  it("handles realistic mixed LLM output without blank lines before blocks", () => {
    const md = [
      "Here are the changes for `Map<string, number>`:",
      "- Updated **parser** in `static/markdown.js`",
      "- Added table support (see https://github.github.com/gfm/)",
      "",
      "Example usage:",
      "```js",
      "const html = renderMarkdown('# Hi');",
      "```",
      "Summary:",
      "| Key | Value |",
      "| --- | --- |",
      "| Type | `Map<string, number>` |",
    ].join("\n");

    const html = renderMarkdown(md);
    assert.match(html, /<code class="inline-code">Map&lt;string, number&gt;<\/code>/);
    assert.match(html, /\(see <a href="https:\/\/github\.github\.com\/gfm\/" target="_blank" rel="noopener noreferrer">https:\/\/github\.github\.com\/gfm\/<\/a>\)/);
    assert.match(html, /<p>Example usage:<\/p>\n<div class="code-block-wrap">/);
    assert.match(html, /<p>Summary:<\/p>\n<div class="table-wrap"><table>/);
  });

  it("blocks XSS payloads and unsafe URL schemes", () => {
    const payloads = [
      '<script>alert("xss")</script>',
      '<img src=x onerror="alert(1)">',
      "[click](javascript:alert(1))",
      "[click](  JaVaScRiPt:alert(1))",
      "[click](data:text/html,<script>alert(1)</script>)",
      "![img](javascript:alert(1))",
      '```" onclick="alert(1)\ncode\n```',
    ];

    for (const payload of payloads) {
      const html = renderMarkdown(payload);
      assert.doesNotMatch(html, /<script\b/i, `Unescaped script in: ${html}`);
      assert.doesNotMatch(html, /<img\b/i, `Unescaped img in: ${html}`);
      assert.doesNotMatch(html, /<[^>]+\son(?:error|click)=/i, `Unsafe event handler in: ${html}`);
      assert.doesNotMatch(html, /href="javascript:/i, `Unsafe href in: ${html}`);
      assert.doesNotMatch(html, /src="javascript:/i, `Unsafe src in: ${html}`);
      assert.doesNotMatch(html, /href="data:/i, `Unsafe data href in: ${html}`);
    }
  });
});
