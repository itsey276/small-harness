"""Extended tools and tool schemas for the minimalist agent harness."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    from bs4 import BeautifulSoup
except ImportError:  # pragma: no cover - handled cleanly at runtime
    BeautifulSoup = None

try:
    import PyPDF2
except ImportError:  # pragma: no cover - handled cleanly at runtime
    PyPDF2 = None

from tools import Tool, ToolRegistry

TAVILY_API_URL = "https://api.tavily.com/search"
TAVILY_API_KEY_ENV = "TAVILY_API_KEY"
DEFAULT_USER_AGENT = "Mozilla/5.0 (compatible; MinimalistAgent/1.0)"
MAX_FETCH_BYTES = 2 * 1024 * 1024
DEFAULT_FETCH_MAX_CHARS = 15_000
MAX_FETCH_CHARS = 20_000

_NON_CONTENT_TAGS = ("script", "style", "noscript", "svg", "template", "head")
_BLOCK_TAGS = (
    "p",
    "div",
    "li",
    "tr",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "section",
    "article",
    "header",
    "footer",
    "nav",
    "aside",
    "main",
    "blockquote",
    "pre",
    "dt",
    "dd",
    "hr",
    "table",
    "ul",
    "ol",
)
_SUPPORTED_NON_TEXT_TYPES = {
    "application/xhtml+xml",
    "application/xml",
    "application/json",
}

TAVILY_SEARCH_SCHEMA: dict[str, Any] = {
    "type": "function",
    "name": "web_search",
    "description": (
        "Search the web using Tavily and return relevant results with titles, "
        "URLs, snippets, and an optional summary answer."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Search query to look up on the web.",
            },
            "max_results": {
                "type": "integer",
                "description": "Maximum number of results to return (1-10, default 5).",
            },
            "search_depth": {
                "type": "string",
                "enum": ["basic", "advanced"],
                "description": "Search depth: 'basic' (default) or 'advanced'.",
            },
            "topic": {
                "type": "string",
                "enum": ["general", "news", "finance"],
                "description": "Search topic category (default 'general').",
            },
            "include_answer": {
                "type": "boolean",
                "description": "Include a short synthesized answer from Tavily (default true).",
            },
        },
        "required": ["query"],
        "additionalProperties": False,
    },
}

FETCH_URL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "name": "fetch_url",
    "description": (
        "Fetch a web page from a given HTTP/HTTPS URL and return its plain text "
        "content with HTML formatting stripped using BeautifulSoup."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "The HTTP or HTTPS URL of the web page to fetch.",
            },
            "max_chars": {
                "type": "integer",
                "description": (
                    "Maximum number of characters of extracted text to return "
                    "(100-20000, default 15000)."
                ),
            },
        },
        "required": ["url"],
        "additionalProperties": False,
    },
}

PDF_TO_TXT_SCHEMA: dict[str, Any] = {
    "type": "function",
    "name": "pdf_to_txt",
    "description": (
        "Extract text from a PDF file using PyPDF2 and write the extracted text "
        "to a UTF-8 .txt file."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "pdf_path": {
                "type": "string",
                "description": "Path to the input PDF file to convert.",
            },
            "output_path": {
                "type": "string",
                "description": (
                    "Optional path for the output .txt file. Defaults to the same "
                    "location and base name as pdf_path with a .txt extension."
                ),
            },
            "start_page": {
                "type": "integer",
                "description": "Optional 1-based first page to extract (inclusive).",
            },
            "end_page": {
                "type": "integer",
                "description": "Optional 1-based last page to extract (inclusive).",
            },
            "include_page_headers": {
                "type": "boolean",
                "description": (
                    "Include '--- Page N ---' headers before each extracted page "
                    "(default false)."
                ),
            },
            "password": {
                "type": "string",
                "description": "Optional password to decrypt a password-protected PDF.",
            },
            "overwrite": {
                "type": "boolean",
                "description": (
                    "Overwrite output_path if it already exists (default true)."
                ),
            },
        },
        "required": ["pdf_path"],
        "additionalProperties": False,
    },
}


@dataclass
class Extension:
    """A named bundle of extended tools and their Responses API schemas."""

    name: str
    description: str
    tools: list[Tool] = field(default_factory=list)

    def schemas(self) -> list[dict[str, Any]]:
        """Return Responses API tool schemas for all tools in this extension."""
        return [tool.to_schema() for tool in self.tools]

    def register(self, registry: ToolRegistry) -> None:
        """Add all tools in this extension to the given ToolRegistry."""
        for tool in self.tools:
            registry.add(tool)


def tavily_search(
    query: str,
    max_results: int = 5,
    search_depth: str = "basic",
    topic: str = "general",
    include_answer: bool = True,
    api_key: str | None = None,
    timeout: int = 20,
) -> str:
    """Perform a web search via the Tavily Search API."""
    key = api_key or os.environ.get(TAVILY_API_KEY_ENV)
    if not key:
        return (
            f"Error: {TAVILY_API_KEY_ENV} environment variable is not set. "
            "Set TAVILY_API_KEY to enable Tavily web search."
        )

    if not query or not query.strip():
        return "Error: 'query' must not be empty."

    clamped_results = max(1, min(int(max_results), 10))
    payload = {
        "query": query,
        "max_results": clamped_results,
        "search_depth": search_depth,
        "topic": topic,
        "include_answer": include_answer,
    }

    req = urllib.request.Request(
        TAVILY_API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        return f"Error: Tavily API returned HTTP {exc.code}: {body}"
    except urllib.error.URLError as exc:
        return f"Error: failed to reach Tavily API: {exc.reason}"

    lines: list[str] = []
    answer = data.get("answer")
    if answer:
        lines.append(f"Answer: {answer}\n")

    results = data.get("results", [])
    if not results:
        lines.append("No search results found.")
        return "\n".join(lines).strip()

    for idx, item in enumerate(results, start=1):
        title = item.get("title") or "(untitled)"
        url = item.get("url") or ""
        content = (item.get("content") or "").strip()
        lines.append(f"[{idx}] {title}")
        if url:
            lines.append(f"    URL: {url}")
        if content:
            lines.append(f"    {content}")

    return "\n".join(lines).strip()


def _make_tavily_extension() -> Extension:
    tool = Tool(
        name=TAVILY_SEARCH_SCHEMA["name"],
        description=TAVILY_SEARCH_SCHEMA["description"],
        parameters=TAVILY_SEARCH_SCHEMA["parameters"],
        handler=tavily_search,
    )
    return Extension(
        name="tavily_search",
        description="Web search powered by the Tavily Search API ($TAVILY_API_KEY).",
        tools=[tool],
    )


def _extract_text_from_html(html: str) -> tuple[str | None, str]:
    """Parse HTML with BeautifulSoup and return (title, plain_text)."""
    soup = BeautifulSoup(html, "html.parser")

    title: str | None = None
    if soup.title:
        cleaned_title = " ".join(soup.title.get_text().split())
        if cleaned_title:
            title = cleaned_title

    for tag in soup.find_all(_NON_CONTENT_TAGS):
        tag.decompose()

    for br in soup.find_all("br"):
        br.replace_with("\n")

    for cell in soup.find_all(("td", "th")):
        if cell.parent is not None:
            cell.insert_after(" ")

    for block in soup.find_all(_BLOCK_TAGS):
        if block.parent is not None:
            block.insert_before("\n")
            block.insert_after("\n")

    raw_text = soup.get_text()
    lines = [" ".join(line.split()) for line in raw_text.splitlines()]
    plain_text = "\n".join(line for line in lines if line)
    return title, plain_text


def fetch_url(
    url: str,
    max_chars: int = DEFAULT_FETCH_MAX_CHARS,
    timeout: int = 20,
) -> str:
    """Fetch a URL and extract its plain text content using BeautifulSoup."""
    if BeautifulSoup is None:
        return (
            "Error: beautifulsoup4 is not installed. "
            "Install it with 'pip install beautifulsoup4' to enable fetch_url."
        )

    if not url or not url.strip():
        return "Error: 'url' must not be empty."

    cleaned_url = url.strip()
    parsed = urllib.parse.urlparse(cleaned_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return "Error: 'url' must be a valid http or https URL."

    try:
        clamped_max_chars = max(100, min(int(max_chars), MAX_FETCH_CHARS))
    except (TypeError, ValueError):
        return "Error: 'max_chars' must be an integer."

    req = urllib.request.Request(
        cleaned_url,
        headers={
            "User-Agent": DEFAULT_USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.8",
        },
        method="GET",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            content_type = (resp.headers.get_content_type() or "").lower()
            if (
                content_type
                and not content_type.startswith("text/")
                and content_type not in _SUPPORTED_NON_TEXT_TYPES
            ):
                return f"Error: unsupported content type '{content_type}'."

            raw_bytes = resp.read(MAX_FETCH_BYTES + 1)
            body_truncated = len(raw_bytes) > MAX_FETCH_BYTES
            if body_truncated:
                raw_bytes = raw_bytes[:MAX_FETCH_BYTES]

            charset = resp.headers.get_content_charset() or "utf-8"
            decoded = raw_bytes.decode(charset, errors="replace")
            final_url = resp.geturl()
    except urllib.error.HTTPError as exc:
        return f"Error: HTTP {exc.code} while fetching '{cleaned_url}': {exc.reason}"
    except urllib.error.URLError as exc:
        return f"Error: failed to fetch '{cleaned_url}': {exc.reason}"
    except TimeoutError:
        return f"Error: request to '{cleaned_url}' timed out after {timeout}s."
    except OSError as exc:
        return f"Error: network error while fetching '{cleaned_url}': {exc}"

    if content_type == "text/plain":
        title = None
        lines = [" ".join(line.split()) for line in decoded.splitlines()]
        text = "\n".join(line for line in lines if line)
    else:
        title, text = _extract_text_from_html(decoded)

    truncated = body_truncated
    if len(text) > clamped_max_chars:
        text = text[:clamped_max_chars].rstrip()
        truncated = True

    header_lines = [f"URL: {final_url}"]
    if title:
        header_lines.append(f"Title: {title}")

    if not text:
        header_lines.append("\n(no text content found)")
    else:
        suffix = "\n... [truncated]" if truncated else ""
        header_lines.append(f"\n{text}{suffix}")

    return "\n".join(header_lines)


def _make_web_fetch_extension() -> Extension:
    tool = Tool(
        name=FETCH_URL_SCHEMA["name"],
        description=FETCH_URL_SCHEMA["description"],
        parameters=FETCH_URL_SCHEMA["parameters"],
        handler=fetch_url,
    )
    return Extension(
        name="web_fetch",
        description="Fetch a URL and extract plain text with HTML stripped using BeautifulSoup.",
        tools=[tool],
    )


def _parse_positive_int(value: Any, field_name: str) -> tuple[int | None, str | None]:
    if value is None:
        return None, None
    if isinstance(value, bool) or isinstance(value, float):
        return None, f"Error: '{field_name}' must be a positive integer."
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None, f"Error: '{field_name}' must be a positive integer."
    if parsed < 1:
        return None, f"Error: '{field_name}' must be a positive integer."
    return parsed, None


def pdf_to_txt(
    pdf_path: str,
    output_path: str | None = None,
    start_page: int | None = None,
    end_page: int | None = None,
    include_page_headers: bool = False,
    password: str | None = None,
    overwrite: bool = True,
) -> str:
    """Convert a PDF file into a UTF-8 .txt file by extracting text with PyPDF2."""
    if PyPDF2 is None:
        return (
            "Error: PyPDF2 is not installed. "
            "Install it with 'pip install PyPDF2' to enable pdf_to_txt."
        )

    if not pdf_path or not str(pdf_path).strip():
        return "Error: 'pdf_path' must not be empty."

    source = Path(str(pdf_path).strip())
    if not source.exists():
        return f"Error: file '{source}' does not exist."
    if not source.is_file():
        return f"Error: '{source}' is not a file."

    if output_path is None or not str(output_path).strip():
        if source.suffix.lower() == ".txt":
            target = source.parent / f"{source.name}.txt"
        else:
            target = source.with_suffix(".txt")
    else:
        target = Path(str(output_path).strip())

    if target.exists() and target.is_dir():
        return f"Error: output path '{target}' is a directory."

    try:
        if target.resolve() == source.resolve():
            return "Error: 'output_path' must be different from 'pdf_path'."
    except OSError:
        pass

    if target.exists() and not overwrite:
        return (
            f"Error: output file '{target}' already exists and overwrite is false."
        )

    parsed_start, err = _parse_positive_int(start_page, "start_page")
    if err:
        return err
    parsed_end, err = _parse_positive_int(end_page, "end_page")
    if err:
        return err

    if parsed_start is not None and parsed_end is not None and parsed_end < parsed_start:
        return (
            f"Error: 'end_page' ({parsed_end}) cannot be less than "
            f"'start_page' ({parsed_start})."
        )

    pypdf_error = getattr(getattr(PyPDF2, "errors", None), "PyPdfError", Exception)
    has_extracted_text = False

    try:
        with source.open("rb") as pdf_file:
            reader = PyPDF2.PdfReader(pdf_file)

            if reader.is_encrypted:
                try:
                    decrypt_status = reader.decrypt(password or "")
                except NotImplementedError as exc:
                    return (
                        f"Error: cannot decrypt '{source}': unsupported encryption "
                        f"({exc})."
                    )
                if not decrypt_status:
                    if password:
                        return f"Error: incorrect password for encrypted PDF '{source}'."
                    return (
                        f"Error: PDF '{source}' is encrypted. "
                        "Provide the 'password' parameter to decrypt it."
                    )

            total_pages = len(reader.pages)
            if total_pages == 0:
                if parsed_start is not None or parsed_end is not None:
                    return f"Error: PDF '{source}' has 0 pages."
                extracted_text = ""
                first_page = 0
                last_page = 0
                extracted_count = 0
            else:
                first_page = parsed_start or 1
                last_page = parsed_end or total_pages

                if first_page > total_pages:
                    return (
                        f"Error: 'start_page' ({first_page}) exceeds total page "
                        f"count ({total_pages})."
                    )
                if last_page > total_pages:
                    return (
                        f"Error: 'end_page' ({last_page}) exceeds total page "
                        f"count ({total_pages})."
                    )

                chunks: list[str] = []
                for page_num in range(first_page, last_page + 1):
                    raw_page_text = reader.pages[page_num - 1].extract_text() or ""
                    page_text = raw_page_text.strip()
                    if page_text:
                        has_extracted_text = True
                    if include_page_headers:
                        if page_text:
                            chunks.append(f"--- Page {page_num} ---\n{page_text}")
                        else:
                            chunks.append(f"--- Page {page_num} ---")
                    elif page_text:
                        chunks.append(page_text)

                extracted_text = "\n\n".join(chunks)
                if extracted_text:
                    extracted_text += "\n"
                extracted_count = last_page - first_page + 1
    except pypdf_error as exc:
        return f"Error: failed to read PDF '{source}': {exc}"
    except OSError as exc:
        return f"Error: failed to read PDF '{source}': {exc}"
    except Exception as exc:
        return (
            f"Error: unexpected failure while reading PDF '{source}': "
            f"{type(exc).__name__}: {exc}"
        )

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(extracted_text, encoding="utf-8")
    except OSError as exc:
        return f"Error: failed to write output file '{target}': {exc}"

    if extracted_count == 0:
        page_summary = "0 pages"
    elif first_page == last_page:
        page_summary = f"page {first_page} (1 of {total_pages} pages)"
    else:
        page_summary = (
            f"pages {first_page}-{last_page} "
            f"({extracted_count} of {total_pages} pages)"
        )

    lines = [
        f"Converted '{source}' to '{target}'.",
        f"Extracted {page_summary}, {len(extracted_text)} characters.",
    ]
    if not has_extracted_text:
        lines.append(
            "Note: no extractable text was found "
            "(the PDF may be empty or contain only scanned images)."
        )
    return "\n".join(lines)


def _make_pdf_to_text_extension() -> Extension:
    tool = Tool(
        name=PDF_TO_TXT_SCHEMA["name"],
        description=PDF_TO_TXT_SCHEMA["description"],
        parameters=PDF_TO_TXT_SCHEMA["parameters"],
        handler=pdf_to_txt,
    )
    return Extension(
        name="pdf_to_text",
        description="Convert PDF files to plain text (.txt) files using PyPDF2.",
        tools=[tool],
    )


EXTENSIONS: dict[str, Extension] = {}


def register_extension(extension: Extension) -> Extension:
    """Register an Extension in the global catalog."""
    EXTENSIONS[extension.name] = extension
    return extension


def list_extensions() -> list[str]:
    """Return names of all available extensions."""
    return sorted(EXTENSIONS.keys())


def get_extension(name: str) -> Extension:
    """Retrieve a registered extension by name."""
    if name not in EXTENSIONS:
        available = ", ".join(list_extensions()) or "(none)"
        raise KeyError(f"Unknown extension '{name}'. Available: {available}")
    return EXTENSIONS[name]


def get_extension_schemas(names: list[str] | None = None) -> list[dict[str, Any]]:
    """Return Responses API tool schemas for the selected (or all) extensions."""
    selected = list_extensions() if names is None else names
    schemas: list[dict[str, Any]] = []
    for name in selected:
        schemas.extend(get_extension(name).schemas())
    return schemas


def load_extensions(
    registry: ToolRegistry,
    names: list[str] | None = None,
) -> list[str]:
    """Load the selected (or all) extensions into a ToolRegistry."""
    selected = list_extensions() if names is None else names
    for name in selected:
        get_extension(name).register(registry)
    return list(selected)


# Register built-in extensions.
register_extension(_make_tavily_extension())
register_extension(_make_web_fetch_extension())
register_extension(_make_pdf_to_text_extension())
