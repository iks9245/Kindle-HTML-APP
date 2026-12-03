# Kindle AI 每日文摘

一個部署在 GitHub Pages 上、專為 Kindle 實驗性瀏覽器設計的 AI 每日文摘網頁。

原理很簡單：GitHub Actions 每天定時抓取你設定的 RSS 來源，用 LLM（Gemini 或
OpenAI／OpenAI 相容端點）把每篇文章摘要成 2-4 句話，排版成純靜態、高對比、無
JavaScript 的 HTML，推送到 `docs/` 目錄由 GitHub Pages 發佈。Kindle 端只需要打開
瀏覽器訪問一個網址，不需要跑任何前端邏輯 — 這是刻意的設計，因為 Kindle 的實驗性
瀏覽器是老舊 WebKit，對現代 JS/CSS 支援很差、螢幕刷新也慢。

抓取全文時擷取到的內文會一併存成**離線全文頁**（`docs/article/`），文摘裡每篇的
「全文」連結指向這些本地頁面，讓你在 Kindle 上直接讀乾淨排版的內文，不必用那顆
慢吞吞的瀏覽器去載入充滿現代 JS 的外部網站；需要時仍可從頁面上的「原文網頁」外連
到原始來源。

離線全文頁預設會**分頁**（`paginate_articles`）：長文會依螢幕高度切成好幾頁，每頁
一個獨立的靜態 HTML 檔，頁面上下都有「← 上一頁 / 下一頁 →」的純連結。這樣在 Kindle
上就能一頁一頁地翻，每翻一頁是一次乾淨的整頁刷新、且從頂端開始顯示，不必忍受墨水屏
慢吞吞地捲動長頁——一樣不需要任何 JavaScript。每頁塞多少行可用 `article_page_lines`
調整，設 `paginate_articles: false` 則回到單一長捲頁。段落不會被從中切斷。

每頁上方有**字級（小／中／大）與字體（襯線／無襯線）**的切換。因為全站沒有 JavaScript，
瀏覽器沒有地方記住你選了什麼——CSS 無法把狀態帶過一次換頁——所以每一種組合各自是一個
獨立的靜態頁（檔名後綴 `-s` / `-l` / `-sans`），而那一頁上的每個連結都指向同組合的頁面。
換句話說，**選一次就一路跟著你**，翻頁、點全文、回首頁都不會跳回預設值。襯線＋中等是預設，
保留原本不帶後綴的檔名，所以舊的書籤和既有存檔頁都照常可用。

字級不只是換 CSS 大小：每個字級**各自重新分頁**（大字→每頁行數少→頁數多），所以每一種
字級下每頁都還是大約一個螢幕。中途切換字級時，連結會用「你現在看到的第一個段落」去對應到
新字級的哪一頁，不會把你丟到錯的位置。

代價是產出的檔案數約為原本的 3.6 倍（60 天保留期下約 3.7 萬個檔、約 84 MB）。為了抵銷，
原本內嵌在每一頁的 CSS 改成共用的 `docs/style.css`——它原先佔掉一般全文頁 53% 的體積、
而且每翻一頁就重新下載一次，現在每頁少了一半的位元組。若嫌檔案太多，把 `digest/render.py`
裡 `SIZES` 表拿掉一個字級即可。

`language` 同時決定**內容**和**頁面本身**的語言：摘要用它寫，導覽列、標題、字級切換等
頁面文字也跟著換。目前 `digest/strings.py` 收了中文和英文兩套；填其他語言（例如 `ja`）
會得到你要的語言的摘要，配上英文導覽——要完整在地化，在那個檔案加一組字串即可，其他檔案
都不用動。

想拿 Kindle 順便練語言的話，設定 `secondary_language`（例如 `en`）就會開啟**雙語對照**：
每篇摘要在主語言之外，再附一段第二語言的同義摘要，上下對照。留空即維持單語。

每週結算日（預設週日）還會出一篇 **本週主題回顧**（`docs/weekly.html`）：把過去 7 天的
文章分主題整理成一篇綜述長文。資料直接來自每天已在存的 `recent.json`，幾乎沒有額外
成本，卻讓週末多一份大份量的閱讀。可用 `weekly_roundup` 關閉、`weekly_roundup_weekday`
（0＝週一 … 6＝週日）調整結算日。每一週的回顧都會另存一份到 `docs/weekly/<日期>.html`，
存檔列表下方可以翻閱過去幾週。

每天還會挑出當天**最有份量的一篇**做成 **每日深讀**（`docs/deepread.html`）：LLM 產出
一篇延伸導讀，含脈絡、重點、影響與延伸、還有一個小辭典，適合坐下來慢讀。文摘與全文頁
也會標出**預估閱讀時間**，方便你挑長短。搭配 `config.yaml` 裡新增的「長文 Long Reads」
來源（Quanta、Aeon 等長篇文章），每天可讀的內容明顯變多。深讀可用 `deep_read: false`
關閉。

每天的深讀都會另存一份到 `docs/deepread/<日期>.html`，不會被隔天的蓋掉；存檔列表上每
一天旁邊都有「深讀」連結，該天的文摘存檔頁也連得回去。跟文摘存檔一樣受
`archive_retention_days` 控制保留天數。

每天的文摘最上方還有一段 **AI 主編導讀**：把當天所有摘要餵給 LLM，寫成一段跨文章的
「今日大局」，讓文摘從「一堆摘要」變成有編輯視角的一份報紙。導讀會一併烤進當天的
存檔頁，過去每天都保有自己的導讀。可在 `config.yaml` 把 `editor_brief` 設成 `false`
關閉。

首頁還有一個**昨日回顧小考**（`docs/quiz.html`）：每天用 LLM 依前一天讀過的文章
出幾道題，點開題目才顯示答案（純 CSS `<details>`，一樣不需要 JS）。這是刻意的間隔
複習設計，把「早上滑一下新聞」變成順手回想昨天讀了什麼。題數可在 `config.yaml` 的
`quiz_questions` 調整，設成 `0` 即關閉。

首頁的**昨日詞彙卡**（`docs/vocab.html`）從同一批文章摘要選出值得記住的詞彙。點開卡片
就能查看主語言的解釋，並在有資料時看到文中用法與出處。各種字體與字級都支援，無需
JavaScript。`vocab_cards` 預設最多 8 張，設成 `0` 即關閉。

## 目錄結構

```
config.yaml                 # 訂閱來源、語言、時區、模型設定
digest/                     # 產生文摘的 Python 程式
  fetch.py                    # 抓 RSS + 擷取全文
  summarize.py                # 呼叫 Gemini / OpenAI 相容 API 摘要
  render.py                   # 用 Jinja2 產生靜態 HTML
  strings.py                  # 頁面文字的各語言對照表
  main.py                     # 串起以上流程的入口
templates/                  # Kindle 友善的 HTML 模板（大字體、高對比、無 JS）
tests/                      # pytest 測試（全離線，不需要 API 金鑰）
docs/                       # 產生出來的靜態網站（GitHub Pages 發佈來源）
  style.css                   # 全站共用樣式（不再內嵌在每一頁）
  index.html                  # 今日文摘
  deepread.html               # 每日深讀（挑當天最有份量的一篇延伸導讀）
  weekly.html                 # 本週主題回顧（每週把 7 天文章分主題綜述）
  quiz.html                   # 昨日回顧小考（純 CSS，無 JS）
  vocab.html                  # 昨日詞彙卡（純 CSS，無 JS）
  archive/                    # 過去每日文摘存檔
  article/                    # 每篇文章的離線全文頁
  deepread/                   # 過去每天的深讀存檔
  weekly/                     # 過去每週的主題回顧存檔
.github/workflows/          # 每日排程的 GitHub Actions
```

## 設定步驟

1. **選擇 LLM 供應商**：編輯 `config.yaml` 的 `provider`：
   - `gemini`：使用 Google Gemini API，`model` 填 `gemini-2.5-flash` 之類。
   - `openai`：使用 OpenAI 或任何 OpenAI 相容端點（OpenRouter、自架 vLLM／
     gateway 等），`model` 填對應的模型名稱；如果不是打 api.openai.com，
     把 `openai_base_url` 取消註解並填上端點網址。
2. **新增 API 金鑰**：Repo 的 `Settings → Secrets and variables → Actions →
   New repository secret`，依你選的 provider 新增：
   - 用 Gemini：新增 `GEMINI_API_KEY`
   - 用 OpenAI／相容端點：新增 `OPENAI_API_KEY`
   （兩個都加也沒關係，workflow 會把兩個都傳進去，只有實際用到的那個會被讀取。）
3. **編輯 `config.yaml`**：調整 RSS 來源清單（`feeds`）、摘要語言（`language`）、
   時區（`timezone`）。
4. **開啟 GitHub Pages**：`Settings → Pages → Source` 選擇 `Deploy from a branch`，
   Branch 選 `main`（本專案的預設分支；每天的 GitHub Actions 會把新產生的 `docs/`
   推回這個分支，Pages 也是從它發佈，所以請確認 repo 的預設分支就是 `main`），
   資料夾選 `/docs`。
5. **確認排程**：`.github/workflows/daily-digest.yml` 的 cron 設在每天 UTC 22:00。
   但 GitHub 的排程觸發是 best-effort、常有延遲，整點（`0 22`）又是最擁擠的時段，
   所以**實際不會準時**：本專案 2026-09 期間量到的 13 次排程，最快慢 1 小時 27 分、
   通常慢 1 小時 40 分到 1 小時 55 分，實際落在 UTC 23:30 前後——也就是**台北早上
   七點半左右，不是六點**。想早一點的話，把 cron 往前挪並避開整點（例如
   `37 21 * * *`）通常會比較準。等不及的話，到 Actions 分頁手動觸發
   `Daily AI Digest` 就會立刻產生一份。

## 在 Kindle 上使用

1. 打開 Kindle 的實驗性瀏覽器（工具 → 實驗性瀏覽器，或依機型從主選單進入）。
2. 輸入你的 GitHub Pages 網址：`https://<你的帳號>.github.io/<repo 名稱>/`
3. 把它加入書籤 / 設成首頁，之後每天打開就能看到最新文摘，左上角也有「存檔列表」
   可以回顧過去幾天的內容。

## 本機測試

```bash
pip install -r requirements.txt

# 依 config.yaml 裡的 provider 擇一設定：
export GEMINI_API_KEY=...
# 或
export OPENAI_API_KEY=...

python -m digest.main
```

執行完成後 `docs/` 目錄會更新，可以直接用瀏覽器打開 `docs/index.html` 預覽。

## 測試

```bash
pip install -r requirements-dev.txt
python -m pytest
```

測試完全離線：RSS 用臨時檔案、LLM 呼叫全部 stub 掉，整個網站產生到 pytest 的暫存目錄，
不會碰到 repo 裡的 `docs/`，也不需要任何 API 金鑰。幾秒鐘跑完。

涵蓋的東西大致分三層：

- **純函式**：去重、興趣排序、設定預設值、狀態保留期，以及 `summarize` 裡那些處理 LLM
  不聽話輸出的地方（JSON 被包在 markdown code fence 裡、前後夾雜寒暄、長文截斷要保留頭尾）
- **語言**：各語言字串表的鍵值完全一致、`{佔位符}` 沒有在翻譯中掉失、模板沒有引用不存在
  的鍵（Jinja 遇到未定義會靜靜印成空字串）；以及把內容全部換成 ASCII 之後，整站不應該
  再出現任何中文——有的話就是漏掉的硬編字串
- **描繪**：分頁邊界（段落不被切斷、頁面連續無缺漏）、變體檔名、跨字級的段落對應、
  各種修剪規則
- **整條管線**：`build_digest()` 端對端——重跑同一天會併入當天既有的文章而不是取代、
  LLM 失敗時舊頁面要留著、
  來源掛掉要進報表、深讀與週回顧要進存檔；以及**爬站測試**：從任一變體出發走訪每一個
  內部連結，斷言變體不會在途中被換掉、且沒有任何連結指向不存在的檔案
- **細節**：commit 訊息的日期跟著 `timezone` 而不是 UTC（22:00 UTC 排程在台北已是隔天）、
  跨執行的去重確實只比對 URL、輸出上限只給 OpenAI、全文擷取拋例外時退回 feed 摘要而不是
  讓整份文摘失敗

`.github/workflows/tests.yml` 會在每個 PR 和 push 到 `main` 時跑（每日文摘那種只動 `docs/`
的 commit 會跳過）。

## 之後可以擴充的方向

- 用 Kindle 的 *Send to Kindle* email 或 Readwise 匯入每日高亮，讓 AI 做主題整理。
- 加入生詞卡片頁面，把摘要中出現的生字自動做成單字卡。
- 依使用者興趣關鍵字做個人化排序，而不是固定的 RSS 清單。
