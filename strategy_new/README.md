# Strategy New

A local-first workspace for discovering, tracking, and assessing public
consultations from Strategy.bg. The first version uses Python's standard
library and SQLite; it needs no package installation.

## Start

From this directory:

```sh
PYTHONPATH=src python -m strategy_new.server
```

Then open <http://127.0.0.1:8765>. The database is created at
`data/strategy_new.sqlite3`. Set `STRATEGY_DB_PATH` to use another location.

The server binds to localhost by default. It contacts Strategy.bg only when you
start a date-range scan or an explicit refresh for selected consultation IDs.

## First-version scope

- Search Strategy.bg consultations by opening date range and follow pagination,
  or refresh only selected consultations by ID or public URL (up to 50 at once).
- Fetch each result page and store its title, dates, status, policy area,
  responsible institution, comment count, full page text, and structured
  comments found on the page.
- Keep each original document under `data/consultations/<id>/files/` with a
  `manifest.json`; store extracted text, checksums, versions, and source links
  in SQLite. Text extraction supports PDF (PDFKit on macOS or `pdftotext`),
  DOCX, PPTX, XLSX, ODT, CSV, and common text formats.
- On refresh, keep existing files and comments and add only document URLs and
  comment fingerprints not already stored. A newly published document version
  is retained as another file in that consultation's folder.
- Keep first/last-seen dates and a change history when a consultation changes.
- Draft a structured impact assessment for selected consultations.
- Mark consultations for assessment in chat; read only marked local source packages and save reviewed results to the consultation.
- Show a consultation dashboard with source coverage, KPIs, strengths and weaknesses.
- Keep the legacy archive and `strategy_py/` source tree separate.

The collector uses the public consultation search page's opening-date filters
and pagination. The RSS endpoint is not used as the range source: an
`openFrom`/`openTo` request returned no entries during the initial live review,
while the list page returned matching records for the same interval.

Impact assessment fields are a working template, not an official legal
assessment or an automated legal conclusion. The local consultation folder is
an ordinary filesystem store, not a separate Git repository.

The model-gating behavior, analysis structure, and deformation approach are
described in [`docs/analysis-workflow.md`](docs/analysis-workflow.md). The first
AI version proposes tags, stance weights, actor positions, evidence links, and
framing-shift measures. Treat those as reviewable drafts, not measured policy
effects or representative public opinion.

For chat analysis, mark a consultation in the impact tab and ask the assistant to analyze the marked consultations. The local API provides `/api/analysis-queue`, `/api/analysis-input/<id>` and `/api/consultations/<id>/manual-analysis`; results use the returned source hash and include `kpis`, `strengths`, and `weaknesses`.

## Бърз индекс на значимост

Работен ориентир от 0 до 100 за подреждане на темите за преглед. Това не е CVE/CVSS стандарт, оценка на риска или оценка на качеството на проекта. Оценката от ИИ в чата използва само записаните заглавие и описание: приблизителен обхват на засегнатите хора, потенциална тежест на темата, обществен и институционален мащаб. Стойностите 0–39, 40–69 и 70–100 обозначават съответно по-нисък, среден и висок приоритет за предварителен преглед, а не установени последици. При липсващо или кратко описание увереността е ниска; числото е експертна преценка, а не точна прогноза. Обосновката, увереността и произходът се виждат и редактират в консултацията. При промяна на заглавието или описанието индексът се маркира за преглед. Новите консултации остават без индекс, докато не бъде заявена оценка в чата или не бъде въведена ръчно.

Сортирането по „Граждански индекс“ използва само общата записана стойност на този отделен индекс; липсващите стойности са последни. Броят коментари е обявеният брой, а не мярка за представителност. Маркерът „Добави за оценка“ включва консултацията в съществуващата опашка за пълен анализ; не стартира модел автоматично.
