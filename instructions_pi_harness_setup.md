# Configuring `models.json` for the Pi Agent Harness with UF Navigator Models

This guide shows you how to create a **`models.json`** file that tells the Pi coding‑agent harness to use the four UF Navigator models that are available via the endpoint `https://api.ai.it.ufl.edu/v1`.

---

## 1️⃣ Prerequisites

| What you need | Why it matters |
|---------------|----------------|
| **Pi agent harness installed** (e.g., `npm i -g @earendil-works/pi-coding-agent` or the `pi` binary) | The harness reads `models.json` from `~/.pi/agent/`. |
| **UF Navigator API key** stored in the environment variable `UF_API_KEY` | Pi will include this key when it calls the UF endpoint. |
| **The four model IDs** (already retrieved) | `gpt-oss-120b`, `nemotron-3-super-120b-a12b`, `gemma-4-31b-it`, `llama-3.3-70b-instruct`. |

If you have not yet pulled the API key, set it now:
```bash
export UF_API_KEY="<your‑uf‑api‑key>"
```

---

## 2️⃣ Directory where Pi expects the config

| OS | Path |
|----|------|
| macOS / Linux | `~/.pi/agent/` |
| Windows | `%USERPROFILE%\.pi\agent\` |

Create the directory if it does not exist:
```bash
mkdir -p ~/.pi/agent   # macOS / Linux
# Windows PowerShell example:
# New-Item -Path $HOME\.pi\agent -ItemType Directory -Force
```

---

## 3️⃣ The JSON structure

Pi expects a JSON object with a top‑level **`providers`** key. Each provider contains:
- `baseUrl` – the OpenAI‑compatible endpoint.
- `api` – the driver name (for Ollama it is `openai-completions`; for UF we also use the same driver).
- `apiKey` – a placeholder; the real key is taken from the environment variable.
- `models` – an array of model objects. The only required field per model is `id`. You can also provide `contextWindow` and `maxOutputTokens` to let Pi know the limits of each model.

### Example for the UF Navigator models
```json
{
  "providers": {
    "ufai": {
      "baseUrl": "https://api.ai.it.ufl.edu/v1",
      "api": "openai-completions",
      "apiKey": "uf",               // placeholder – Pi will send the real key from $UF_API_KEY
      "models": [
        {
          "id": "gpt-oss-120b",
          "contextWindow": 128000,
          "maxOutputTokens": 128000
        },
        {
          "id": "nemotron-3-super-120b-a12b",
          "contextWindow": 262144,
          "maxOutputTokens": 262144
        },
        {
          "id": "gemma-4-31b-it",
          "contextWindow": 128000,
          "maxOutputTokens": 128000
        },
        {
          "id": "llama-3.3-70b-instruct",
          "contextWindow": 128000,
          "maxOutputTokens": 128000
        }
      ]
    }
  }
}
```

**Important:** The file must be valid JSON – no trailing commas, matching braces, and UTF‑8 encoding.

---

## 4️⃣ Write the file

Save the JSON above to **`models.json`** inside the directory from step 2.
```bash
cat > ~/.pi/agent/models.json <<'EOF'
{
  "providers": {
    "ufai": {
      "baseUrl": "https://api.ai.it.ufl.edu/v1",
      "api": "openai-completions",
      "apiKey": "uf",
      "models": [
        {"id": "gpt-oss-120b", "contextWindow": 128000, "maxOutputTokens": 128000},
        {"id": "nemotron-3-super-120b-a12b", "contextWindow": 262144, "maxOutputTokens": 262144},
        {"id": "gemma-4-31b-it", "contextWindow": 128000, "maxOutputTokens": 128000},
        {"id": "llama-3.3-70b-instruct", "contextWindow": 128000, "maxOutputTokens": 128000}
      ]
    }
  }
}
EOF
```

For Windows PowerShell:
```powershell
$json = @'
{
  "providers": {
    "ufai": {
      "baseUrl": "https://api.ai.it.ufl.edu/v1",
      "api": "openai-completions",
      "apiKey": "uf",
      "models": [
        {"id": "gpt-oss-120b", "contextWindow": 128000, "maxOutputTokens": 128000},
        {"id": "nemotron-3-super-120b-a12b", "contextWindow": 262144, "maxOutputTokens": 262144},
        {"id": "gemma-4-31b-it", "contextWindow": 128000, "maxOutputTokens": 128000},
        {"id": "llama-3.3-70b-instruct", "contextWindow": 128000, "maxOutputTokens": 128000}
      ]
    }
  }
}
'@
Set-Content -Path "$HOME\.pi\agent\models.json" -Value $json -Encoding utf8
```

---

## 5️⃣ (Optional) Set a default provider/model

You can create a companion **`settings.json`** in the same folder to pick a default automatically when a new Pi session starts:
```json
{
  "defaultProvider": "ufai",
  "defaultModel": "gpt-oss-120b"
}
```
Save it as `~/.pi/agent/settings.json`.

---

## 6️⃣ Verify the configuration

1. **Start Pi** (or restart an existing session):
   ```bash
   pi
   ```
2. Inside the Pi REPL, type the special command **`/model`**. Pi will read `models.json` and display the four UF models.
3. Choose a model (e.g., `gpt-oss-120b`) and ask a question to confirm that the request goes through the UF endpoint.

If you see an error like *“No models found”* or a JSON‑parse error, double‑check:
- The file is at the exact path (`~/.pi/agent/models.json`).
- The JSON is valid (you can run `jq . ~/.pi/agent/models.json` to test). 
- The environment variable `UF_API_KEY` is defined.

---

## 7️⃣ Recap of the whole workflow

1. Pull the UF model list (you already did – it gave the four IDs).  
2. Create `~/.pi/agent/models.json` with the JSON shown in step 4.  
3. (Optional) Add `settings.json` to set a default provider/model.  
4. Restart Pi and run `/model` to see the models.  
5. Use the selected model in any Pi session.

That’s it – Pi is now wired to the UF Navigator AI service and can call any of the four configured models just like it would call an Ollama or OpenAI model.

---

*If you later add more UF models, simply append additional objects to the `models` array, preserving the same structure.*
