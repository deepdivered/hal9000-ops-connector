# File reader (`pdf-pages`)

A small look-only service that lets Claude read files on your server through the ops connector, without an approval tap.

| Tool | What it does |
|---|---|
| `pdf_find`, `doc_find` | Find PDFs, or any supported file, by words in the file or folder name |
| `pdf_search` | Which pages of a PDF hold some words; with no words, the page count and contents list |
| `pdf_page` | The text of up to 20 pages, or one page as a picture |
| `doc_read` | Word, PowerPoint, Excel, LibreOffice, EPUB, HTML, CSV, XML, JSON and plain text, as text |
| `doc_page` | One page of a document, or an image file, as a picture |
| `archive_list` | What is inside a zip, 7z, rar or tar; then read one file with `member` |

## Choose the folders
It can read only the folders listed in `compose.yml`: your library (`READER_LIBRARY` in `.env`), the connector's downloads folder, and `tmp` and `keep` in `hal9000-ops`. To add another, change **both** places in `compose.yml`:
1. add the path to `x-reader-roots`, after a `:`
2. add `- /your/folder:/your/folder:ro` under `pdf-pages` > `volumes` (same path on both sides)

Then `sudo docker compose up -d pdf-pages ops-connector`.

**Whatever is in those folders can be sent to Claude without a tap.** Do not share a folder that holds passwords, keys or `.env` files.

## If it cannot read your files
It runs as user 1000, group 100. If your files belong to someone else, find the numbers with `stat -c '%u:%g' /your/folder/file` and set `READER_UID` and `READER_GID` in `.env`, then `sudo docker compose up -d pdf-pages`.

## Safety
Folders are mounted read-only, the container's own disk is read-only, and it has no internet, no published port and no extra privileges. Only the connector shares its network. Converted copies live in memory and vanish on restart. It has no password of its own, so do not publish its port or put it on another network.

## Optional settings
`SKIP_DIRS` (under `pdf-pages` > `environment`): folder names that finding files leaves out, comma separated. Default `node_modules,__pycache__`. Hidden folders are always left out.

## Test
`test_server.py` makes sample files and reads them back:
```
sudo docker run --rm -v "$PWD/test_server.py:/srv/test_server.py:ro" <SERVER_NAME>-pdf-pages:local python /srv/test_server.py
```
