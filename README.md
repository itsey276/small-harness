# Minimalist Agent

A lightweight tool-using agent harness built on the **OpenAI Responses API** (`client.responses.create`).

By default, it connects to `https://api.ai.it.ufl.edu/v1` using the `gpt-oss-120b` model and authenticates with `$UF_API_KEY`.

## Project Structure

- `agent_config.py` — LLM endpoint, default model (`gpt-oss-120b`), instructions, and client factory (`AgentConfig`).
- `tools.py` — `Tool` and `ToolRegistry` classes plus built-in file and shell tools.
- `extensions.py` — Extended tools, Responses API tool schemas, and the extension catalog (includes `tavily_search`, `web_fetch`, and `pdf_to_text`).
- `agent.py` — Core agentic loop (`Agent`) managing multi-step tool calls and multi-turn conversation history.
- `main.py` — CLI entry point for one-shot prompts and interactive sessions.
- `app.py` — Flask web server and REST/SSE API for the browser-based chat interface.
- `templates/index.html`, `static/styles.css`, `static/app.js` — Minimalist web chat UI with live tool-call traces, session switching, settings, and context compaction controls.
- `requirements.txt` — Python dependencies (`openai`, `beautifulsoup4`, `flask`, `PyPDF2`).

## Setup

```bash
pip install -r requirements.txt
export UF_API_KEY="your-uf-api-key"
export TAVILY_API_KEY="your-tavily-api-key"  # required for the tavily_search extension
```

## Usage

### CLI

```bash
# Single prompt (loads all registered extensions by default)
python main.py "List the files in this directory and summarize agent_config.py."

# Interactive REPL
python main.py

# Choose specific extensions or disable them
python main.py --extensions tavily_search "Search the web for OpenAI Responses API."
python main.py --extensions none "Read README.md and summarize it."

# Override model, max tool-calling steps, or context compaction settings
python main.py --model gpt-oss-120b --max-steps 15 -q "Inspect tools.py"
python main.py --context-window 64000 --compact-threshold 0.75 "Summarize this repo"
python main.py --no-auto-compact "Run without automatic compaction"
```

### Web UI (Flask)

```bash
# Start the local chat interface on http://127.0.0.1:5000
python app.py

# Customize host, port, model, max steps, or extensions
python app.py --host 0.0.0.0 --port 8080 --model gpt-oss-120b --extensions all

# Or run via the Flask CLI
flask --app app run
```

The web UI supports multiple chat sessions, live streaming of tool calls and outputs via Server-Sent Events (SSE), per-session model/extension/instruction settings, a live context-window usage meter, and manual/automatic context compaction (`/compact` and `/reset`).

### Python API

```python
from agent import Agent
from agent_config import AgentConfig

agent = Agent(
    config=AgentConfig(),
    extensions=["tavily_search"],
)
print(agent.run("What is the latest news on HiPerGator?"))
```

## Built-in Tools & Extensions

**Core tools (`tools.py`):**
- `list_files(path=".")` — List directory contents.
- `read_file(path)` — Read a UTF-8 text file.
- `write_file(path, content)` — Create or overwrite a UTF-8 text file.
- `edit_file(path, old_text, new_text, replace_all=False)` — Targeted search-and-replace edit without rewriting the entire file.
- `run_shell(command, timeout=30)` — Run a shell command and return exit code, stdout, and stderr.

**Built-in extensions (`extensions.py`):**
- `tavily_search` — Registers `web_search` using the Tavily Search API (`$TAVILY_API_KEY`).
- `web_fetch` — Registers `fetch_url` to retrieve plain text (stripping HTML formatting) from a URL using BeautifulSoup.
- `pdf_to_text` — Registers `pdf_to_txt` to convert PDF files into UTF-8 `.txt` files by extracting text with PyPDF2.

## Automatic Context Compaction

`Agent` automatically compacts older conversation history into a concise summary whenever the context nears or exceeds the model's context window:

- **Proactive trigger:** Tracks token usage from API responses (plus estimated deltas for newly added messages/tool outputs) and compacts before sending a request once usage reaches `context_window * compaction_threshold` (defaults: `128_000` tokens, `0.8` threshold).
- **Reactive trigger:** If the API returns a context-length-exceeded error, `Agent` automatically compacts the history and retries the request (falling back to full compaction if needed).
- **Tool-call safety:** History is grouped into atomic units so `function_call` items are never separated from their matching `function_call_output` items.
- **Manual compaction:** Call `agent.compact(force=True)` in Python or type `/compact` in the interactive REPL.

---

## Agent Instructions: Creating and Registering New Extensions

When asked to add a new capability or integration, add it as an extension in `extensions.py` rather than modifying the core tool set in `tools.py`.

Follow these steps:

### 1. Define the Responses API Tool Schema
Declare a module-level `<NAME>_SCHEMA` dict in **OpenAI Responses API** function tool format (flat top-level `type`, `name`, `description`, `parameters`—do not nest under a `"function"` key):

```python
MY_TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "name": "my_tool",
    "description": "Clear description of what the tool does and when to use it.",
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Input parameter description.",
            },
            "limit": {
                "type": "integer",
                "description": "Optional integer parameter (default 5).",
            },
        },
        "required": ["query"],
        "additionalProperties": False,
    },
}
```

### 2. Implement the Tool Handler
Write a Python function whose parameter names match `parameters["properties"]` in the schema:

- **Secrets:** Read API keys from environment variables (e.g., `os.environ.get("MY_API_KEY")`). Never hardcode credentials.
- **Return value:** Return a concise, readable `str` (or JSON-serializable object). Avoid returning massive raw payloads; summarize or format key fields.
- **Error handling:** For missing API keys, invalid arguments, or network/HTTP failures, return a clear string starting with `"Error: ..."` so the agent can observe the failure and recover cleanly.
- **Dependencies:** Prefer Python's standard library (e.g., `urllib.request`, `json`) when practical. If a third-party package is required, add it to `requirements.txt`.

```python
def my_tool(query: str, limit: int = 5) -> str:
    api_key = os.environ.get("MY_API_KEY")
    if not api_key:
        return "Error: MY_API_KEY environment variable is not set."
    if not query.strip():
        return "Error: 'query' must not be empty."
    # ... perform work and format output ...
    return f"Result for {query} (limit={limit})"
```

### 3. Bundle into an `Extension` and Register It
Create a factory function returning an `Extension` (which can bundle one or more `Tool` instances) and register it at the bottom of `extensions.py` using `register_extension(...)`:

```python
def _make_my_extension() -> Extension:
    tool = Tool(
        name=MY_TOOL_SCHEMA["name"],
        description=MY_TOOL_SCHEMA["description"],
        parameters=MY_TOOL_SCHEMA["parameters"],
        handler=my_tool,
    )
    return Extension(
        name="my_extension",
        description="Short summary of what this extension provides.",
        tools=[tool],
    )


register_extension(_make_my_extension())
```

### 4. Verify the New Extension
After adding and registering the extension in `extensions.py`, verify it before finishing:

1. **Confirm registration and schema export:**
   ```bash
   python3 -c '
   import extensions, tools
   assert "my_extension" in extensions.list_extensions()
   reg = tools.create_default_registry()
   extensions.load_extensions(reg, ["my_extension"])
   assert "my_tool" in [s["name"] for s in reg.schemas()]
   print("Registration OK")
   '
   ```
2. **Test error handling and execution** (missing env var, invalid inputs, and a real call if credentials are available).
3. **Run via CLI** to confirm end-to-end tool calling:
   ```bash
   python3 main.py --extensions my_extension "Use my_tool to ..."
   ```

Once registered via `register_extension(...)`, the extension is automatically discoverable by `list_extensions()`, `get_extension_schemas()`, `load_extensions()`, `Agent(extensions=[...])`, and `main.py --extensions all` (or `--extensions <name>`).
