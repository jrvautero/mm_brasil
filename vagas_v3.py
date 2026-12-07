"""
vagas.com.br — Scraper Final (v9) — COMPLETO
=============================================
1. Login + JWT via Selenium
2. Lista vagas de ONTEM via API (opening_date) — rápido, sem detalhe
3. Para cada vaga de ontem, faz scrape do HTML público da página
   → extrai do JSON-LD: título, empresa, nível, local, regime, salário,
     data publicação, descrição completa, benefícios
4. Exporta vagas_YYYY-MM-DD.csv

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
from selenium.common.exceptions import TimeoutException, NoSuchElementException
from webdriver_manager.chrome import ChromeDriverManager

# ─────────────────────────────────────────────
EMAIL      = "jaissorv@yahoo.com.br"
PASSWORD   = "Jrv263120"
LOGIN_URL  = "https://www.vagas.com.br/login-candidatos"
VAGAS_URL  = "https://www.vagas.com.br/meu-perfil/vagas-recomendadas"
PER_PAGE   = 50
HEADLESS   = False
DELAY      = 0.3   # segundos entre scrapes HTML

TZ_BR      = timezone(timedelta(hours=-1))
ONTEM      = (datetime.now(TZ_BR) - timedelta(days=3)).date()
OUTPUT_CSV = f"vagas_{ONTEM}.csv"
# ─────────────────────────────────────────────

def parse_date(s):
    if not s: return None
    s = str(s).strip()
    for fmt in ["%d/%m/%Y", "%Y-%m-%d"]:
        try: return datetime.strptime(s[:10], fmt).date()
        except: pass
    return None

def build_driver():
    opts = Options()
    if HEADLESS: opts.add_argument("--headless=new")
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
        ['Aceitar','aceitar','Accept','Consent','OK','ACEITAR','Do not consent']
        .forEach(t => Array.from(document.querySelectorAll('button,input[type=submit]'))
            .filter(b => (b.innerText||b.value||'').trim() === t)
            .forEach(b => b.click()));
        document.body.style.overflow = 'auto';
    """)
    time.sleep(0.5)

# ── PASSO 1: Login + JWT ──────────────────────
def login_and_get_token(driver):
    print("[1/4] Login...")
    driver.get(LOGIN_URL)
    WebDriverWait(driver, 25).until(EC.presence_of_element_located((By.TAG_NAME, "body")))
    time.sleep(2.5)
    dismiss(driver)

    for fid, val in [("login_candidatos_form_usuario", EMAIL),
                     ("login_candidatos_form_senha", PASSWORD)]:
        driver.execute_script("""
            var el = document.getElementById(arguments[0]);
            Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value')
                  .set.call(el, arguments[1]);
            el.dispatchEvent(new Event('input',  {bubbles:true}));
            el.dispatchEvent(new Event('change', {bubbles:true}));
        """, fid, val)

    time.sleep(1)
    try:
        btn = driver.find_element(By.ID, "submitLogin")
        driver.execute_script("arguments[0].removeAttribute('disabled');"
                              "arguments[0].classList.remove('disabled');"
                              "arguments[0].click();", btn)
    except NoSuchElementException:
        driver.execute_script("document.getElementById('new_login_candidatos_form').submit();")

    try:
        WebDriverWait(driver, 25).until(lambda d: "login" not in d.current_url)
        print("    ✓ Login OK")
    except TimeoutException:
        print(f"    ⚠ URL: {driver.current_url}")

    print("    → Capturando JWT...")
    driver.get(VAGAS_URL)
    time.sleep(6)
    dismiss(driver)
    time.sleep(2)

    token = None
    cookies = {c["name"]: c["value"] for c in driver.get_cookies()}
    for entry in driver.get_log("performance"):
        try:
            msg = json.loads(entry["message"])["message"]
            if msg.get("method") == "Network.requestWillBeSent":
                for k, v in msg["params"]["request"].get("headers", {}).items():
                    if k.lower() == "authorization" and "bearer" in v.lower():
                        token = v; break
        except: continue
        if token: break

    print(f"    ✓ JWT {'OK' if token else 'não encontrado'}")
    return token, cookies

# ── PASSO 2: Lista vagas de ontem via API ─────
def fetch_vagas_ontem(session) -> list[dict]:
    base  = "https://api-candidato.vagas.com.br/v1/vagas/recomendacao_ia/pt-BR"
    found = []
    page  = 1
    stop  = False

    print(f"\n[2/4] Listando vagas de ontem ({ONTEM})...")

    while not stop:
        r = session.get(f"{base}?page={page}&per_page={PER_PAGE}", timeout=20)
        if r.status_code != 200:
            print(f"    ✗ HTTP {r.status_code}"); break

        data        = r.json()
        items       = data.get("candidato_versus_vaga", [])
        meta        = data.get("meta", {})
        total_pages = meta.get("total_pages", 1)
        new_found   = 0

        for item in items:
            d = parse_date(item.get("opening_date"))
            if d is None: continue
            if d == ONTEM:
                found.append(item)
                new_found += 1
            elif d < ONTEM:
                stop = True

        print(f"    → Pág {page}/{total_pages} | +{new_found} | total: {len(found)}")

        if stop or page >= total_pages:
            break
        page += 1
        time.sleep(0.1)

    print(f"    ✓ {len(found)} vagas de ontem encontradas")
    return found

# ── PASSO 3: Detalhe via HTML + JSON-LD ──────
def scrape_detail(url: str, session_html: requests.Session) -> dict:
    """
    Faz scrape da página pública da vaga.
    Extrai do JSON-LD schema.org/JobPosting — a fonte mais fiável.
    """
    empty = {"descricao": "—", "beneficios": "—", "salario": "—",
             "regime": "—", "local_detalhe": "—", "validade": "—"}
    try:
        r = session_html.get(url, timeout=15)
        if r.status_code != 200:
            return empty
        soup = BeautifulSoup(r.text, "html.parser")

        # JSON-LD JobPosting
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(script.string or "")
                if data.get("@type") == "JobPosting":
                    # Descrição — limpa HTML residual
                    desc = data.get("description", "—")
                    desc = re.sub(r'<[^>]+>', ' ', desc)
                    desc = re.sub(r'\s+', ' ', desc).strip()

                    # Benefícios
                    beneficios = data.get("jobBenefits", "—")

                    # Salário
                    sal = data.get("baseSalary", {})
                    if isinstance(sal, dict):
                        val = sal.get("value", {})
                        if isinstance(val, dict):
                            mn = val.get("minValue", "")
                            mx = val.get("maxValue", "")
                            salario = f"{mn} - {mx}" if mn and mx else str(mn or mx or "A combinar")
                        else:
                            salario = str(val) if val else "A combinar"
                    else:
                        salario = str(sal) if sal else "A combinar"

                    # Regime
                    regime = data.get("employmentType", "—")

                    # Local completo
                    loc = data.get("jobLocation", {})
                    if isinstance(loc, dict):
                        addr = loc.get("address", {})
                        cidade = addr.get("addressLocality", "")
                        estado = addr.get("addressRegion", "")
                        pais   = addr.get("addressCountry", "")
                        local_detalhe = ", ".join(filter(None, [cidade, estado, pais]))
                    else:
                        local_detalhe = "—"

                    # Validade
                    validade = data.get("validThrough", "—")

                    return {
                        "descricao":     desc,
                        "beneficios":    beneficios,
                        "salario":       salario,
                        "regime":        regime,
                        "local_detalhe": local_detalhe,
                        "validade":      validade,
                    }
            except Exception:
                continue

        return empty
    except Exception as e:
        return empty

# ── PASSO 4: Montar linha final ───────────────
def build_row(item: dict, detail: dict) -> dict:
    return {
        "titulo":        item.get("vacancy_title", "—"),
        "empresa":       item.get("company_name", "—"),
        "nivel":         item.get("level", "—"),
        "num_vagas":     item.get("positions_number", "—"),
        "local":         item.get("location", "—"),
        "local_detalhe": detail.get("local_detalhe", "—"),
        "regime":        item.get("contractual_model") or detail.get("regime", "—"),
        "salario":       detail.get("salario", "A combinar"),
        "modalidade":    item.get("type_of_workplace", "—"),
        "remoto":        "Sim" if item.get("remote") else "Não",
        "pcd":           "Sim" if item.get("pcd") else "Não",
        "data_publicacao": item.get("opening_date", "—"),
        "validade":      detail.get("validade", "—"),
        "beneficios":    detail.get("beneficios", "—"),
        "descricao":     detail.get("descricao", "—"),
        "link":          item.get("url", "—"),
    }

# ── MAIN ──────────────────────────────────────
def main():
    print(f"{'='*55}")
    print(f"  vagas.com.br — publicadas em {ONTEM}")
    print(f"{'='*55}\n")

    # 1. Login
    driver = build_driver()
    try:
        token, cookies = login_and_get_token(driver)
    finally:
        driver.quit()

    # Sessão API (com JWT)
    api_session = requests.Session()
    api_session.headers.update({
        "User-Agent":      "Mozilla/5.0 Chrome/124.0.0.0",
        "Accept":          "application/json",
        "Accept-Language": "pt-BR,pt;q=0.9",
        "Referer":         VAGAS_URL,
        "Origin":          "https://www.vagas.com.br",
        "Authorization":   token or "",
    })
    for k, v in cookies.items():
        api_session.cookies.set(k, v, domain=".vagas.com.br")

    # Sessão HTML (pública, sem JWT)
    html_session = requests.Session()
    html_session.headers.update({
        "User-Agent":      "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124.0.0.0",
        "Accept-Language": "pt-BR,pt;q=0.9",
        "Accept":          "text/html,application/xhtml+xml,*/*",
    })

    # 2. Lista vagas de ontem
    vagas_ontem = fetch_vagas_ontem(api_session)

    if not vagas_ontem:
        print(f"\n✗ Nenhuma vaga encontrada para {ONTEM}.")
        return

    # 3. Detalhe HTML para cada vaga de ontem
    print(f"\n[3/4] Scraping detalhes de {len(vagas_ontem)} vagas...")
    rows = []
    for i, item in enumerate(vagas_ontem, 1):
        url = item.get("url", "")
        detail = scrape_detail(url, html_session) if url else {}
        rows.append(build_row(item, detail))
        if i % 10 == 0 or i == len(vagas_ontem):
            print(f"    [{i}/{len(vagas_ontem)}] ✓")
        time.sleep(DELAY)

    # 4. Exportar
    print(f"\n[4/4] Exportando...")
    cols = ["titulo","empresa","nivel","num_vagas","local","local_detalhe",
            "regime","salario","modalidade","remoto","pcd",
            "data_publicacao","validade","beneficios","descricao","link"]
    df = pd.DataFrame(rows, columns=cols)
    df.index += 1
    df.to_csv(OUTPUT_CSV, index_label="nº", encoding="utf-8-sig")

    print(f"\n{'='*55}")
    print(f"  TOTAL: {len(df)} vagas de {ONTEM}")
    print(f"  FICHEIRO: {OUTPUT_CSV}")
    print(f"{'='*55}")
    print(df[["titulo","empresa","nivel","local","regime","data_publicacao"]].head(10).to_string())
    print("\nFim.")

if __name__ == "__main__":
    main()
