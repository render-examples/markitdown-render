# MarkItDown on Render

Deploy [MarkItDown](https://github.com/microsoft/markitdown), Microsoft's tool for converting PDFs, Office documents, HTML, and more to Markdown, to Render as an authenticated REST API and remote MCP server.

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/render-examples/markitdown-render)

## What gets deployed

| Service | Type | Plan | Purpose |
| --- | --- | --- | --- |
| `markitdown` | Web service (Docker) | Standard | `/convert` REST endpoint and `/mcp` MCP endpoint |

The service is stateless: no database or disk.

## Deploy

1. Click **Deploy to Render**, then **Deploy Blueprint**. There's nothing to fill in.
2. When the service is live, copy the generated `API_KEY` from its **Environment** tab. Every request needs it as `Authorization: Bearer <API_KEY>`.

## Use the REST API

Upload a file:

```sh
curl -X POST https://<your-service>.onrender.com/convert \
  -H "Authorization: Bearer $MARKITDOWN_API_KEY" \
  -F "file=@report.pdf"
```

Or convert a URL:

```sh
curl -X POST https://<your-service>.onrender.com/convert \
  -H "Authorization: Bearer $MARKITDOWN_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"url": "https://example.com"}'
```

Both return JSON with a `markdown` field.

Supported formats: PDF, Word (`.docx`), PowerPoint (`.pptx`), Excel (`.xlsx`, `.xls`), Outlook (`.msg`), HTML, CSV, JSON, XML, RSS, Jupyter notebooks, ZIP, EPUB, images (metadata only), and YouTube URLs (transcripts).

## Use it from an MCP client

The MCP endpoint is `https://<your-service>.onrender.com/mcp` (Streamable HTTP). It has one tool, `convert_to_markdown(uri)`, which accepts `http:`, `https:`, and `data:` URIs.

For example, in Claude Code:

```sh
claude mcp add --transport http markitdown https://<your-service>.onrender.com/mcp \
  --header "Authorization: Bearer $MARKITDOWN_API_KEY"
```

Other clients that support remote MCP servers with custom headers work the same way.

## Customize

Set these in the service's **Environment** tab:

- `MAX_UPLOAD_MB` (default `50`): the largest file `/convert` accepts.
- `FETCH_TIMEOUT_SECONDS` (default `30`): how long to wait when fetching a URL.

## How it works

[`server.py`](server.py) wraps the `markitdown` library and the MCP Python SDK in one small Starlette app. Upstream's `markitdown-mcp` server is meant for local use only: it has no authentication, reads local files through `file:` URIs, and fetches any URL. Running it on a public URL as is would expose the server's files and private network. This template adds:

- **Authentication:** every route except `/healthz` requires the bearer token.
- **No local files:** `file:` URIs are refused.
- **Public addresses only:** URL fetches can't reach private, loopback, or link-local addresses, such as other services on your Render private network. The check runs on every outbound connection, so it also covers redirects and hostnames that resolve to private addresses.
- **Limits:** uploads are capped at `MAX_UPLOAD_MB`, and fetches time out after `FETCH_TIMEOUT_SECONDS`.

The [`Dockerfile`](Dockerfile) installs the pinned versions in [`requirements.txt`](requirements.txt). To upgrade, change the pins, commit, and redeploy.

## Notes

- Audio transcription is left out, because MarkItDown sends audio to Google's web speech API for it. The Azure Document Intelligence extras are also left out, because they need Azure credentials. Add the matching extras in `requirements.txt` if you want them.
- MarkItDown plugins are off.
- MCP requests are limited to 4 MB by the MCP SDK, which also limits the size of `data:` URIs. Use `/convert` for larger files.

## License

This template is MIT licensed. MarkItDown is [MIT licensed](https://github.com/microsoft/markitdown/blob/main/LICENSE).
