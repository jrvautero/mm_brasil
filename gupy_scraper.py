"""
Gupy Portal — Scraper v3
=========================
Endpoint correcto descoberto: employability-portal.gupy.io/api/v1/jobs?sortBy=publishedDate
- Lista vagas ordenadas por data DESC
- Para quando chega a vagas de antes de ontem
- Busca detalhe só para vagas de ontem

pip install selenium webdriver-manager pandas requests beautifulsoup4
"""

import time, json, re, requests, pandas as pd
from datetime import datetime, timedelta, timezone
from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from webdriver_manager.chrome import ChromeDriverManager

# ─────────────────────────────────────────────
TZ_BR      = timezone(timedelta(hours=-3))
ONTEM      = (datetime.now(TZ_BR) - timedelta(days=1)).date()
OUTPUT_CSV = f"gupy_vagas_{ONTEM}.csv"
PORTAL_URL = "https://portal.gupy.io/job-search/sortBy=publishedDate"
API_BASE   = "https://employability-portal.gupy.io/api/v1/jobs"
LIMIT      = 100
DELAY      = 0.15
# ─────────────────────────────────────────────

def parse_date(s):
    if not s: return None
    m = re.match(r'(\d{4}-\d{2}-\d{2})', str(s))
    if m:
        try: return datetime.strptime(m.group(1), "%Y-%m-%d").date()
        except: pass
    return None

def build_driver():
    opts = Options()
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--window-size=1400,960")
    opts.add_argument("--disable-blink-features=AutomationControlled")
    opts.add_experimental_option("excludeSwitches", ["enable-automation"])
    opts.add_experimental_option("useAutomationExtension", False)
    opts.set_capability("goog:loggingPrefs", {"performance": "ALL"})
    opts.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
    svc = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=svc, options=opts)
    driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument",
        {"source": "Object.defineProperty(navigator,'webdriver',{get:()=>undefined})"})
    return driver

def dismiss(driver):
    driver.execute_script("""
        ['Aceitar','aceitar','Accept','Consent','OK','ACEITAR','Aceitar tudo','Rejeitar tudo']
        .forEach(t => Array.from(document.querySelectorAll('button,input[type=submit]'))
            .filter(b => (b.innerText||b.value||'').trim() === t)
            .forEach(b => b.click()));
        document.body.style.overflow = 'auto';
    """)
    time.sleep(0.5)

# ── PASSO 1: Captura token ────────────────────
def capture_token(driver):
    print("[1/4] Capturando token do portal Gupy...")
    driver.get(PORTAL_URL)
    WebDriverWait(driver, 25).until(EC.presence_of_element_located((By.TAG_NAME, "body")))
    time.sleep(5)
    dismiss(driver)
    time.sleep(3)

    token   = None
    cookies = {c["name"]: c["value"] for c in driver.get_cookies()}

    for entry in driver.get_log("performance"):
        try:
            msg  = json.loads(entry["message"])["message"]
            if msg.get("method") == "Network.requestWillBeSent":
                hdrs = msg["params"]["request"].get("headers", {})
                for k, v in hdrs.items():
                    if k.lower() == "authorization" and "bearer" in v.lower():
                        token = v
                        break
        except: continue
        if token: break

    print(f"    ✓ Token {'capturado' if token else 'NÃO encontrado — usando só cookies'}")
    return token, cookies

# ── PASSO 2: Lista vagas de ontem ─────────────
def fetch_listing(token, cookies) -> tuple[list[dict], requests.Session]:
    hdrs = {
        "User-Agent":      "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124.0.0.0",
        "Accept":          "application/json, text/plain, */*",
        "Accept-Language": "pt-BR,pt;q=0.9",
        "Referer":         PORTAL_URL,
        "Origin":          "https://portal.gupy.io",
    }
    if token: hdrs["Authorization"] = token

    s = requests.Session()
    s.headers.update(hdrs)
    for k, v in cookies.items():
        s.cookies.set(k, v, domain=".gupy.io")

    # Primeiro: mostra estrutura de 1 item para confirmar campos de data
    print("\n[2/4] Verificando estrutura da API de vagas...")
    r = s.get(API_BASE, params={"limit": 1, "offset": 0, "sortBy": "publishedDate"}, timeout=15)
    print(f"    status={r.status_code}")
    if r.status_code == 200:
        data  = r.json()
        items = data.get("data") or data.get("jobs") or data.get("results") or []
        if items:
            print(f"    Keys do item: {list(items[0].keys())}")
            print(f"    Primeiro item: {json.dumps(items[0], ensure_ascii=False)[:600]}")
            # Mostra campos de data
            date_fields = {k:v for k,v in items[0].items() if "date" in k.lower() or "publish" in k.lower()}
            print(f"    Campos de data: {date_fields}")
    else:
        print(f"    ✗ {r.text[:200]}")
        return [], s

    # Pagina até encontrar vagas anteriores a ontem
    print(f"\n    Extraindo vagas de ontem ({ONTEM})...")
    all_vagas = []
    offset    = 0
    stop      = False

    while not stop:
        r = s.get(API_BASE, params={"limit": LIMIT, "offset": offset,
                                     "sortBy": "publishedDate"}, timeout=15)
        if r.status_code != 200:
            print(f"    ✗ HTTP {r.status_code}"); break

        data  = r.json()
        items = (data.get("data") or data.get("jobs") or
                 data.get("results") or data.get("items") or
                 (data if isinstance(data, list) else []))

        if not items:
            print("    ✓ Sem mais itens."); break

        added = 0
        for item in items:
            # Detecta o campo de data certo (pode ser publishedDate, createdAt, etc.)
            pub = parse_date(
                item.get("publishedDate") or item.get("published_date") or
                item.get("openedAt")      or item.get("opened_at")      or
                item.get("createdAt")     or item.get("created_at")
            )
            if pub is None:
                all_vagas.append(item); added += 1  # sem data — inclui
            elif pub == ONTEM:
                all_vagas.append(item); added += 1
            elif pub < ONTEM:
                stop = True
                break  # para imediatamente ao achar vaga anterior

        pag = data.get("pagination") or {}
        total = pag.get("total") or data.get("total") or "?"
        print(f"    → offset={offset} | +{added} | total: {len(all_vagas)} | API total: {total}")

        if stop:
            print("    ✓ Chegou a vagas anteriores. Parando.")
            break
        if len(items) < LIMIT:
            print("    ✓ Última página."); break

        offset += LIMIT
        time.sleep(DELAY)

    print(f"    ✓ {len(all_vagas)} vagas de ontem")
    return all_vagas, s

# ── PASSO 3: Detalhe de cada vaga ─────────────
def fetch_detail(item: dict, session: requests.Session) -> dict:
    empty = {"descricao":"—","beneficios":"—","requisitos":"—",
             "responsabilidades":"—","complemento":"—"}

    job_id       = item.get("id") or item.get("jobId") or ""
    company_slug = ""
    career_url   = item.get("careerPageUrl") or item.get("career_page_url") or ""
    if career_url:
        m = re.match(r'https://([^.]+)\.gupy\.io', career_url)
        if m: company_slug = m.group(1)

    # API de detalhe da empresa
    for url in [
        f"https://{company_slug}.gupy.io/api/2.0/jobs/{job_id}" if company_slug else "",
        f"https://{company_slug}.gupy.io/api/v1/jobs/{job_id}"  if company_slug else "",
        f"https://employability-portal.gupy.io/api/v1/jobs/{job_id}",
        f"https://api.gupy.io/api/v1/jobs/{job_id}",
    ]:
        if not url: continue
        try:
            r = session.get(url, timeout=12)
            if r.status_code == 200 and "json" in r.headers.get("content-type",""):
                return parse_detail_json(r.json())
        except: continue

    # Fallback: HTML público
    public_url = item.get("jobUrl") or item.get("job_url") or ""
    if not public_url and company_slug and job_id:
        public_url = f"https://{company_slug}.gupy.io/job/{job_id}"
    if public_url:
        try:
            r = session.get(public_url, timeout=12,
                            headers={"Accept":"text/html,*/*"})
            if r.status_code == 200:
                return parse_detail_html(r.text)
        except: pass

    return empty

def clean_html(s):
    return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', str(s or "—"))).strip()

def parse_detail_json(d: dict) -> dict:
    benef = d.get("jobBenefits") or d.get("benefits") or "—"
    if isinstance(benef, list):
        benef = ", ".join(b.get("name","") if isinstance(b,dict) else str(b) for b in benef)
    return {
        "descricao":         clean_html(d.get("description") or d.get("jobDescription","—"))[:3000],
        "beneficios":        clean_html(benef),
        "requisitos":        clean_html(d.get("prerequisites") or d.get("requirements","—"))[:1000],
        "responsabilidades": clean_html(d.get("responsibilities","—"))[:1000],
        "complemento":       clean_html(d.get("complement","—"))[:500],
    }

def parse_detail_html(html: str) -> dict:
    empty = {"descricao":"—","beneficios":"—","requisitos":"—",
             "responsabilidades":"—","complemento":"—"}
    try:
        soup = BeautifulSoup(html, "html.parser")
        for s in soup.find_all("script", type="application/ld+json"):
            try:
                d = json.loads(s.string or "")
                if d.get("@type") == "JobPosting":
                    desc = clean_html(d.get("description","—"))[:3000]
                    return {**empty, "descricao": desc,
                            "beneficios": d.get("jobBenefits","—")}
            except: continue
    except: pass
    return empty

def build_row(item: dict, detail: dict) -> dict:
    sal_min = item.get("salaryFrom") or "—"
    sal_max = item.get("salaryTo")   or "—"
    salario = f"R$ {sal_min} - {sal_max}" if sal_min != "—" and sal_max != "—" else \
              f"R$ {sal_min}+" if sal_min != "—" else "A combinar"

    pub_raw = (item.get("publishedDate") or item.get("published_date") or
               item.get("openedAt")      or item.get("created_at") or "—")

    return {
        "titulo":            item.get("name") or item.get("title","—"),
        "empresa":           item.get("careerPageName") or item.get("companyName","—"),
        "nivel":             item.get("type") or item.get("jobType","—"),
        "local_cidade":      item.get("city","—"),
        "local_estado":      item.get("state","—"),
        "local_pais":        item.get("country","BR"),
        "modalidade":        item.get("workplaceType") or item.get("workplace_type","—"),
        "regime":            item.get("contractType") or item.get("contract_type","—"),
        "salario":           salario,
        "pcd":               "Sim" if item.get("isAffirmativeAction") else "Não",
        "remoto":            "Sim" if item.get("isRemoteWork") else "Não",
        "data_publicacao":   str(pub_raw)[:10],
        "beneficios":        detail.get("beneficios","—"),
        "descricao":         detail.get("descricao","—"),
        "requisitos":        detail.get("requisitos","—"),
        "responsabilidades": detail.get("responsabilidades","—"),
        "link":              item.get("jobUrl") or item.get("job_url","—"),
    }

# ── MAIN ──────────────────────────────────────
def main():
    print(f"{'='*55}")
    print(f"  Gupy Portal — vagas publicadas em {ONTEM}")
    print(f"{'='*55}\n")

    driver = build_driver()
    try:
        token, cookies = capture_token(driver)
    finally:
        driver.quit()

    vagas, session = fetch_listing(token, cookies)

    if not vagas:
        print("\n✗ Sem vagas."); return

    print(f"\n[3/4] Buscando detalhes de {len(vagas)} vagas...")
    rows = []
    for i, item in enumerate(vagas, 1):
        detail = fetch_detail(item, session)
        rows.append(build_row(item, detail))
        if i % 25 == 0 or i == len(vagas):
            print(f"    [{i}/{len(vagas)}] ✓")
        time.sleep(DELAY)

    print(f"\n[4/4] Exportando...")
    cols = ["titulo","empresa","nivel","local_cidade","local_estado","local_pais",
            "modalidade","regime","salario","pcd","remoto","data_publicacao",
            "beneficios","descricao","requisitos","responsabilidades","link"]
    df = pd.DataFrame(rows, columns=cols)
    df.index += 1
    df.to_csv(OUTPUT_CSV, index_label="nº", encoding="utf-8-sig")

    print(f"\n{'='*55}")
    print(f"  TOTAL: {len(df)} vagas de {ONTEM}")
    print(f"  FICHEIRO: {OUTPUT_CSV}")
    print(f"{'='*55}")
    print(df[["titulo","empresa","nivel","local_cidade","local_estado","data_publicacao"]].head(10).to_string())

if __name__ == "__main__":
    main()