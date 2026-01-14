# Fetch to Markdown

Universal website crawler that exports pages under a base URL into structured Markdown.

## Quick start

```bash
python3 -m pip install -r requirements.txt
python3 fetch.py https://example.com/docs
```

Output is written under `output/<domain>/` by default with a generated `output/<domain>/README.md` index.

## Virtual environment

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python fetch.py https://example.com/docs
deactivate
```

## Automatic JavaScript rendering

The crawler will automatically render pages that look JS-only when Playwright is installed:

```bash
python3 -m pip install -r requirements-render.txt
python3 -m playwright install
python3 fetch.py https://example.com/docs
```

## Usage

```bash
python3 fetch.py <base-url> [options]
```

Key options:

- `--out` Output directory (default: `output`)
- `--max-pages` Maximum pages to crawl (`0` = unlimited)
- `--max-depth` Maximum depth to crawl (`0` = unlimited)
- `--concurrency` Concurrent fetch workers
- `--include` / `--exclude` Regex filters for URLs
- `--keep-query` Keep query strings in URLs
- `--ignore-robots` Ignore `robots.txt`
- `--save-html` Save raw HTML into `data/raw`
- `--front-matter` Include YAML front matter
- `--no-index` Skip generating `output/README.md`

## Examples

```bash
# Crawl everything under /docs with defaults
python3 fetch.py https://example.com/docs

# Full crawl with no limits
python3 fetch.py https://example.com/docs --max-pages 0 --max-depth 0

# JS-heavy site (auto-rendered when Playwright is installed)
python3 fetch.py https://example.com/docs

# Scope to only paths matching /api/ and exclude /changelog/
python3 fetch.py https://example.com --include "/api/" --exclude "/changelog/"
```

## Output structure

URLs are mapped to a folder structure that mirrors the site path:

```
output/
└── example.com/
    ├── README.md
    ├── index.md
    ├── docs/
    │   ├── index.md
    │   └── getting-started.md
    └── api/
        └── reference/
            └── index.md
```

YAML front matter is disabled by default. Enable it with `--front-matter`.

## Notes

- The crawler only follows links on the same domain and under the base path.
- Non-HTML responses are skipped.
- Errors are recorded to `data/errors.json` when present.
