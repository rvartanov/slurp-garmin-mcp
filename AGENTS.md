# Slurp garmin-mcp: guide for coding agents and contributors

## Overview

Slurp garmin-mcp is a Model Context Protocol (MCP) server that connects to Garmin Connect and exposes fitness and health data to Claude and other MCP-compatible clients. The tools are organized into functional modules; the current list is generated into [docs/tools.md](docs/tools.md).

It is a fork of [Taxuspt/garmin_mcp](https://github.com/Taxuspt/garmin_mcp) (remote `upstream`). Keep the Python module path `garmin_mcp` and avoid gratuitous reformatting of upstream files, so `git merge upstream/main` stays easy. Keep the MIT copyright notice of Alexandre Domingues in `LICENSE` and the origin in `NOTICE`.

### Fork-specific parts

- `src/garmin_mcp/http_auth.py`: bearer token, URL-secret mode (`GARMIN_MCP_URL_SECRET`), `_FILE` variants, `GARMIN_MCP_REQUIRE_AUTH`, Host/Origin allowlist (`GARMIN_MCP_ALLOWED_HOSTS`). Never print or log a secret.
- `src/garmin_mcp/access/`: OAuth sign-in, invitations and rights per connection (`docs/oauth.md`), off unless `GARMIN_MCP_PUBLIC_URL` is set; admin pages (`admin.py`, `admin_pages.py`, `docs/admin.md`) on their own listener, off unless `GARMIN_MCP_ADMIN_LISTEN` is set. `web/ds/` is vendored from the design system: never edit it; `web/app.css` uses its tokens only. Page text is Dutch and English in `pages.py`.
- `deploy/`: systemd units, `install.sh` / `uninstall.sh`, `env.example`, reverse proxy examples.
- `Dockerfile`, `docker-compose.yml`: non-root HTTP service with required authentication.
- `docs/`: user documentation. `docs/tools.md` is generated: run `uv run python scripts/generate_tools_doc.py` after adding, removing or re-describing a tool (CI checks it), and `uv run python scripts/generate_dxt_tools.py` for `dxt/manifest.json`.
- `brand/`: the approved mark and icons ([brand/README.md](brand/README.md)). Use these; never draw a new logo. CI runs `tools/check_brand.py` (vendored from the design system, do not edit).
- `CHANGELOG.md`: add a line under "Unreleased" for every behaviour change.

### Rules

- The standards that all projects of the family share apply here too. [docs/standards.md](docs/standards.md) says which version was applied, how, and where this fork differs. A stricter rule on this page wins.
- The repository is public. No secrets, tokens, real account data or personal paths in code, fixtures, docs, commit messages or pull requests.
- Names in code, tests, examples and docs are neutral: no people, agents or own machines. Credits, copyright and the repository address stay.
- Update the documentation in the same pull request as the code. Docs describe what the product does now, for any install.
- A push to `main` can be a deployment: a server with `deploy/auto-update.sh` installs every green commit. Test before merging, and keep new behaviour off by default.
- A new environment variable is documented in `docs/configuration.md` and `deploy/env.example`.
- A tool that calls a Garmin endpoint directly (not through a python-garminconnect method) returns a clear error on an unexpected response; the pull request records the endpoint, payload and a sample response.
- Every write tool is classified in `tool_annotations.py`.

## Critical: Garmin API Integration

**The integration with Garmin's API is done via the [python-garminconnect](https://github.com/cyberjunky/python-garminconnect) library.**

### When Debugging or Implementing New Tools

**ALWAYS reference the python-garminconnect repository and these two files:**

1. **[example.py](https://github.com/cyberjunky/python-garminconnect/blob/master/example.py)** - Contains examples for many available API endpoints
2. **[demo.py](https://github.com/cyberjunky/python-garminconnect/blob/master/demo.py)** - Comprehensive demo with 100+ API methods organized by category

These files are your source of truth for:
- **Available API endpoints** - Check if a method actually exists in the library
- **Correct method signatures** - Verify parameter names and types
- **Expected output formats** - See what data structure each endpoint returns
- **Method names** - Confirm the exact name of Garmin client methods

### Library Version

The version is pinned in [pyproject.toml](pyproject.toml).

### Important Note

Read the installed version in `.venv/lib/python*/site-packages/garminconnect/` first: upstream examples can describe another version.

Not all Garmin Connect API endpoints have corresponding methods in python-garminconnect. Before implementing a new tool:
1. Check [example.py](https://github.com/cyberjunky/python-garminconnect/blob/master/example.py)
2. Check [demo.py](https://github.com/cyberjunky/python-garminconnect/blob/master/demo.py)
3. Search the [library source code](https://github.com/cyberjunky/python-garminconnect/blob/master/garminconnect/__init__.py)

If a method doesn't exist in python-garminconnect, you'll need to either:
- Use an alternative method that provides similar data
- Request the feature in the python-garminconnect repository
- Implement a custom API call if absolutely necessary

## Project Structure

```
src/garmin_mcp/
├── __init__.py            # Entry point: login, tool filter, transports
├── auth_cli.py            # garmin-mcp-auth
├── token_utils.py         # Token storage
├── http_auth.py           # Bearer token, URL secret, allowed hosts
├── access/                # OAuth sign-in, invitations, rights, admin pages
├── tool_annotations.py    # Read, additive or destructive, per tool
├── tool_profiles.py       # GARMIN_TOOL_PROFILE
├── write_errors.py        # Structured errors of write tools
├── local_files.py         # Where tools may read and write files
├── local_time.py          # The user's local times (GARMIN_TZ)
├── workout_templates.py   # Workout template resources
└── <area>.py              # The tools, one module per area
```

[docs/tools.md](docs/tools.md) lists every tool module with its tools. The
`_extra` modules and `race_events.py` are this fork's own.

```
tests/
├── unit/                  # Server behaviour; unit/access/ for the sign-in
├── integration/           # Every tool through FastMCP, with a mocked Garmin
├── fixtures/              # Made-up Garmin responses
└── e2e/                   # Against a real account; never runs by default
```

## Architecture

### Module Pattern

Each functional module follows this pattern:

```python
# Global client reference (set by main)
garmin_client = None

def configure(client):
    """Configure the module with the Garmin client instance"""
    global garmin_client
    garmin_client = client

def register_tools(app):
    """Register all tools with the MCP server app"""

    @app.tool()
    async def tool_name(param: str) -> str:
        """Tool description"""
        try:
            result = garmin_client.method_name(param)
            if not result:
                return f"No data found."
            return result
        except Exception as e:
            return f"Error: {str(e)}"

    return app
```

### Main Server ([__init__.py](src/garmin_mcp/__init__.py))

The main server:
1. Initializes the Garmin Connect client
2. Configures all modules with the client instance
3. Registers all tools from each module
4. Handles authentication (including MFA)

## Authentication

Garmin credentials are read from environment variables:
- `GARMIN_EMAIL` or `GARMIN_EMAIL_FILE`
- `GARMIN_PASSWORD` or `GARMIN_PASSWORD_FILE`

For accounts with MFA enabled, use the pre-authentication CLI before starting the MCP server:

```bash
garmin-mcp-auth
```

This saves OAuth tokens to `~/.garminconnect` so the MCP server can start without an interactive terminal. Token utilities are in [token_utils.py](src/garmin_mcp/token_utils.py).

## Development Guidelines

### Adding a New Tool

1. **Check python-garminconnect first**: Verify the method exists in [example.py](https://github.com/cyberjunky/python-garminconnect/blob/master/example.py) or [demo.py](https://github.com/cyberjunky/python-garminconnect/blob/master/demo.py)

2. **Choose the correct module**: Add the tool to the appropriate module based on functionality

3. **Follow the pattern**:
   ```python
   @app.tool()
   async def get_something(param: str) -> str:
       """Clear description of what the tool does

       Args:
           param: Description of parameter
       """
       try:
           result = garmin_client.garminconnect_method(param)
           if not result:
               return f"No data found."
           return result
       except Exception as e:
           return f"Error: {str(e)}"
   ```

4. **Add tests**: Create integration tests in `tests/integration/test_[module]_tools.py`

### Error Handling

All tools should:
- Wrap API calls in try/except blocks
- Return user-friendly error messages
- Handle empty/null responses gracefully

## Testing

The unit and integration tests mock Garmin; CI runs both.

```bash
uv run pytest                       # everything except e2e
uv run pytest tests/integration/ -v

# Run specific module tests
uv run pytest tests/integration/test_health_wellness_tools.py -v
```

The end-to-end tests use a real Garmin account and need its credentials. Some create and delete data in it.

```bash
uv run pytest tests/e2e/ -m e2e -v
```

### Test Structure

Each tool should have at least two tests:
1. **Success case**: Verify the tool works with expected data
2. **Exception case**: Verify error handling when the API fails

Example:
```python
async def test_tool_success(app_with_module, mock_garmin_client):
    """Test tool with valid response"""
    mock_garmin_client.method.return_value = {"data": "value"}
    result = await call_tool(app_with_module, "tool_name", {"param": "value"})
    assert "value" in result

async def test_tool_exception(app_with_module, mock_garmin_client):
    """Test tool when API raises exception"""
    mock_garmin_client.method.side_effect = Exception("API Error")
    result = await call_tool(app_with_module, "tool_name", {"param": "value"})
    assert "Error" in result
```

## Running the Server

### With MCP Inspector (for testing)

```bash
npx @modelcontextprotocol/inspector uv run garmin-mcp
```

### With Claude Desktop

Add to `~/Library/Application Support/Claude/claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "garmin": {
      "command": "uvx",
      "args": [
        "--python", "3.12",
        "--from", "git+https://github.com/rvartanov/slurp-garmin-mcp",
        "garmin-mcp"
      ],
      "env": {
        "GARMIN_EMAIL": "YOUR_GARMIN_EMAIL",
        "GARMIN_PASSWORD": "YOUR_GARMIN_PASSWORD"
      }
    }
  }
}
```

## Common Patterns

### Date Parameters

Many tools accept dates in `YYYY-MM-DD` format:
```python
async def get_data(date: str) -> str:
    """Get data for a specific date

    Args:
        date: Date in YYYY-MM-DD format
    """
```

### Activity IDs

Activity IDs are typically large integers (e.g., `12345678901`):
```python
async def get_activity_detail(activity_id: int) -> str:
```

### Return Types

All tools return `str` (MCP requirement). Complex objects are returned as JSON strings.

## Troubleshooting

### Method doesn't exist in garminconnect

**Always check [example.py](https://github.com/cyberjunky/python-garminconnect/blob/master/example.py) and [demo.py](https://github.com/cyberjunky/python-garminconnect/blob/master/demo.py) first!**

If the method you're trying to use isn't documented there, it likely doesn't exist in the library.

### Unexpected output format

Check the example files to see what the actual API returns. The Garmin API can return different structures than expected.

### Authentication issues

For MFA accounts, run `garmin-mcp-auth` first to pre-authenticate and save tokens.

Check logs at:
- macOS: `~/Library/Logs/Claude/mcp-server-garmin.log`
- Windows: `%APPDATA%\Claude\logs\mcp-server-garmin.log`

## Resources

- [python-garminconnect GitHub](https://github.com/cyberjunky/python-garminconnect)
- [example.py - API examples](https://github.com/cyberjunky/python-garminconnect/blob/master/example.py)
- [demo.py - Comprehensive API demo](https://github.com/cyberjunky/python-garminconnect/blob/master/demo.py)
- [MCP Documentation](https://modelcontextprotocol.io/)
